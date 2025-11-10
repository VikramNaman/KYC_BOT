#!/usr/bin/env python3

import argparse
import sys
from pathlib import Path
import fitz  # PyMuPDF

# Optional OCR/classifier for renaming and translation
try:
    from services.ocr_vision import GoogleVisionClient
    from services.classify import classify_document
    from services.translate import Translator
    from services.extract import (
        extract_kpi_name_from_letter,
        extract_bank_details,
        extract_licensee_name,
        extract_naukar_employees_en,
        extract_naukar_name,
    )
except Exception:  # noqa: BLE001 - keep conversion working without OCR module
    GoogleVisionClient = None  # type: ignore
    classify_document = None  # type: ignore
    Translator = None  # type: ignore

import re
from typing import Optional
from PIL import Image, ImageDraw, ImageFont
import textwrap


def _map_doc_type(doc_type: str) -> str:
    mapping = {
        "naukar_nama": "NAUKAR_NAMA",
        "cancelled_cheque": "CHEQUE",
        "pan_card": "PAN_CARD",
        "kpi_letter": "KPI_LETTER",
        "excise_licence": "EXCISE_LICENCE",
        "unknown": "UNKNOWN",
    }
    return mapping.get(doc_type or "unknown", "UNKNOWN")


def _label_for_doc_type(doc_type: str) -> str:
    mapping = {
        "naukar_nama": "naukar",
        "cancelled_cheque": "cheque",
        "pan_card": "pan",
        "kpi_letter": "kpi",
        "excise_licence": "licensee",
        "gst_certificate": "gst",
        "form_2": "form2",
    }
    return mapping.get(doc_type or "unknown", "unknown")


KAN_SCRIPTS = re.compile(r"[\u0C80-\u0CFF]")  # Kannada block


def _contains_kannada(text: str) -> bool:
    return bool(KAN_SCRIPTS.search(text or ""))


def _render_text_to_image(text: str, width: int, margin: int = 24) -> Image.Image:
    # Create a white canvas and draw translated text with wrapping
    font = ImageFont.load_default()
    draw_dummy = ImageDraw.Draw(Image.new("RGB", (width, 10), color="white"))
    # Wrap text to fit width
    max_line_chars = max(20, int(width / 10))
    wrapped_lines = []
    for paragraph in (text or "").splitlines():
        if not paragraph.strip():
            wrapped_lines.append("")
            continue
        wrapped_lines.extend(textwrap.wrap(paragraph, width=max_line_chars))
    # Compute height
    line_height = draw_dummy.textbbox((0, 0), "Ag", font=font)[3] + 6
    height = margin * 2 + line_height * max(1, len(wrapped_lines))
    img = Image.new("RGB", (width, height), color="white")
    draw = ImageDraw.Draw(img)
    y = margin
    for line in wrapped_lines:
        draw.text((margin, y), line, fill="black", font=font)
        y += line_height
    return img


def _sanitize_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z .]", " ", name or "").strip()
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    if not cleaned:
        return "unknown"
    # Title case and convert spaces to underscores
    return re.sub(r"\s+", "_", cleaned.title())


def _generic_name_from_text(text: str) -> Optional[str]:
    # Try inline Name: pattern
    m = re.search(r"\bName\b\s*[:\-]\s*([A-Za-z .]{2,60})", text, re.IGNORECASE)
    if m:
        val = re.split(r"\b(PAN|A/C|IFSC|Branch)\b", m.group(1), 1)[0].strip()
        if val:
            return val
    # Try linewise neighbor
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    for i, ln in enumerate(lines):
        if re.fullmatch(r"(?i)name", ln):
            if i + 1 < len(lines):
                cand = re.sub(r"[^A-Za-z .]", " ", lines[i + 1]).strip()
                if 2 <= len(cand) <= 60:
                    return cand
            if i > 0:
                cand = re.sub(r"[^A-Za-z .]", " ", lines[i - 1]).strip()
                if 2 <= len(cand) <= 60:
                    return cand
    return None


def _extract_form2_deponents_en(text_en: str) -> list[str]:
    lines = [ln.strip() for ln in (text_en or "").splitlines() if ln.strip()]
    names: list[str] = []
    # Look for lines containing 'Deponent' and take the previous non-empty line as the name
    for i, ln in enumerate(lines):
        if re.search(r"\bDeponent\b", ln, re.IGNORECASE):
            j = i - 1
            while j >= 0 and not lines[j].strip():
                j -= 1
            if j >= 0:
                prev = re.sub(r"^(Shri\.?|Mr\.?|Ms\.?)\s*", "", lines[j], flags=re.IGNORECASE)
                prev = re.split(r",|;|\(|\bage\b|\baddress\b|\bson\b|\bdaughter\b|\bwife\b", prev, 1, flags=re.IGNORECASE)[0]
                prev = re.sub(r"[^A-Za-z .]", " ", prev).strip()
                if 2 <= len(prev) <= 60:
                    names.append(prev)
    # Fallback: enumerated head lines '1. Name …' / '2. Name …'
    if not names:
        for ln in lines:
            m = re.match(r"^\s*\d+\s*[\).:-]?\s*(.+)$", ln)
            if not m:
                continue
            rest = re.sub(r"^(Shri\.?|Mr\.?|Ms\.?)\s*", "", m.group(1), flags=re.IGNORECASE)
            rest = re.split(r",|;|\(|\bage\b|\baddress\b", rest, 1, flags=re.IGNORECASE)[0]
            rest = re.sub(r"[^A-Za-z .]", " ", rest).strip()
            if 2 <= len(rest) <= 60:
                names.append(rest)
    # Unique preserve order, return up to two
    uniq: list[str] = []
    seen = set()
    for n in names:
        k = n.lower()
        if k in seen:
            continue
        seen.add(k)
        uniq.append(n)
    return uniq[:2]


def convert_pdf_to_images(pdf_path: Path, output_root: Path, image_format: str, dpi: int, overwrite: bool, rename_by_doc: bool, ocr_lang: str, translate_kannada: bool, best_quality: bool) -> None:
    if not pdf_path.exists():
        print(f"[WARN] Skipping missing file: {pdf_path}")
        return

    try:
        document = fitz.open(pdf_path)
    except Exception as exc:
        print(f"[ERROR] Failed to open {pdf_path}: {exc}")
        return

    # Use very high DPI when best_quality is requested; PNG is recommended for lossless output
    eff_dpi = 600 if best_quality else dpi
    scale = eff_dpi / 72.0
    transform_matrix = fitz.Matrix(scale, scale)

    pdf_name = pdf_path.stem
    pdf_output_dir = output_root / pdf_name
    pdf_output_dir.mkdir(parents=True, exist_ok=True)

    print(f"[INFO] Converting '{pdf_path.name}' -> '{pdf_output_dir}' at {eff_dpi} DPI ({image_format.upper()})")

    try:
        # Initialize OCR client once if renaming is enabled
        ocr_client = None
        translator = None
        if (rename_by_doc or translate_kannada) and GoogleVisionClient is not None:
            ocr_client = GoogleVisionClient(default_languages="en")
        if translate_kannada and Translator is not None:
            translator = Translator()

        for page_index in range(document.page_count):
            page = document.load_page(page_index)
            # Render with high-quality RGB output
            pixmap = page.get_pixmap(matrix=transform_matrix, alpha=False)

            output_filename = f"page_{page_index + 1:03d}.{image_format}"
            output_path = pdf_output_dir / output_filename

            if output_path.exists() and not overwrite:
                print(f"[SKIP] {output_path} exists (use --overwrite to replace)")
                continue

            pixmap.save(output_path.as_posix())

            # Optional classify+rename
            if ocr_client is not None:
                try:
                    img_bytes = output_path.read_bytes()
                    ocr_res = ocr_client.extract_text_from_bytes(img_bytes, output_path.name, language_codes=ocr_lang, retry=0)
                    text = (ocr_res or {}).get("text", "")
                    if rename_by_doc and classify_document is not None:
                        cls = classify_document(text or "")
                        doc_type = (cls or {}).get("type", "unknown")
                        nice = _map_doc_type(doc_type)
                        # Try to extract a person name for the file prefix
                        name_val: Optional[str] = None
                        label = _label_for_doc_type(doc_type)
                        # For Kannada-heavy pages, try translating to English for name heuristics
                        translated_text = None
                        if translator is not None and _contains_kannada(text):
                            tr = translator.translate_to_english(text)
                            translated_text = tr.get("translated") or ""
                        t_en = translated_text or text
                        # Fallback heuristics when classifier returns unknown
                        if doc_type == "unknown":
                            bank_keywords = r"(BANK|IFSC|MICR|CHEQUE|A/C|ACCOUNT\s*PAYEE|CTS|ICICI|HDFC|SBI|CANARA|KOTAK|AXIS|BANK\s+OF|STATE\s+BANK)"
                            if re.search(bank_keywords, t_en, re.IGNORECASE):
                                doc_type = "cancelled_cheque"
                            else:
                                # Employee-list style indicates Naukar Nama
                                emps_probe = []
                                try:
                                    emps_probe = extract_naukar_employees_en(t_en)
                                except Exception:
                                    emps_probe = []
                                if emps_probe:
                                    doc_type = "naukar_nama"
                        if doc_type == "kpi_letter":
                            name_val = extract_kpi_name_from_letter(t_en) or extract_kpi_name_from_letter(text)
                        elif doc_type == "cancelled_cheque":
                            bank = extract_bank_details(t_en + "\n" + text)
                            name_val = bank.get("account_name")
                        elif doc_type == "excise_licence":
                            name_val = extract_licensee_name(t_en) or extract_licensee_name(text)
                        elif doc_type == "naukar_nama":
                            # Prefer first employee; else a single naukar_name value
                            emps = extract_naukar_employees_en(t_en)
                            if emps:
                                name_val = emps[0]
                            if not name_val:
                                name_val = extract_naukar_name(t_en) or extract_naukar_name(text)
                        elif doc_type == "gst_certificate":
                            # Use trade name/licensee name
                            name_val = extract_licensee_name(t_en) or extract_licensee_name(text)
                        elif doc_type == "form_2":
                            deps = _extract_form2_deponents_en(t_en)
                            if deps:
                                name_val = "_".join([_sanitize_name(d) for d in deps])
                        elif doc_type == "pan_card":
                            name_val = _generic_name_from_text(t_en) or _generic_name_from_text(text)
                        elif doc_type == "unknown":
                            # Last resort: generic Name: pattern
                            name_val = _generic_name_from_text(t_en) or _generic_name_from_text(text)
                        elif doc_type == "pan_card":
                            name_val = _generic_name_from_text(text) or _generic_name_from_text(t_en)

                        # Build new name: <name>_<label>.ext (fallback to type_page_N)
                        new_name = None
                        if name_val:
                            # If form_2 assembled name_val already contains underscores, keep it
                            prefix = name_val if doc_type == "form_2" else _sanitize_name(name_val)
                            new_name = f"{prefix}_{label}.{image_format}"
                        else:
                            new_name = f"{label}_page_{page_index + 1:03d}.{image_format}"
                        new_path = pdf_output_dir / new_name
                        # Avoid collision
                        if new_path.exists() and new_path != output_path:
                            suffix = 1
                            while True:
                                base_no_ext = new_name.rsplit(".", 1)[0]
                                alt = pdf_output_dir / f"{base_no_ext}_{suffix}.{image_format}"
                                if not alt.exists():
                                    new_path = alt
                                    break
                                suffix += 1
                        # Rename if different
                        if new_path.name != output_path.name:
                            output_path.rename(new_path)
                            output_path = new_path
                            print(f"[RENAMED] -> {output_path.name} ({doc_type})")

                    # Optional translate Kannada pages to English image
                    if translate_kannada and translator is not None:
                        if _contains_kannada(text):
                            tr = translator.translate_to_english(text)
                            translated = tr.get("translated") or ""
                            if translated.strip():
                                # Render into a new image roughly matching original width
                                width = max(800, pixmap.width)
                                out_img = _render_text_to_image(translated, width=width)
                                en_name = f"{output_path.stem}_EN.{image_format}"
                                en_path = pdf_output_dir / en_name
                                out_img.save(en_path.as_posix())
                                print(f"[TRANSLATED] {en_path}")
                except Exception as exc:  # noqa: BLE001
                    print(f"[WARN] Rename skipped on page {page_index + 1}: {exc}")

            print(f"[OK] {output_path}")
    finally:
        document.close()


def find_pdfs(input_dir: Path, pattern: str) -> list[Path]:
    # Case-insensitive search by checking both .pdf and .PDF patterns
    candidates = list(input_dir.glob(pattern))
    if pattern.lower().endswith(".pdf") and pattern != pattern.lower():
        # If user provided .PDF, also add .pdf
        candidates += list(input_dir.glob(pattern.lower()))
    elif pattern.lower().endswith(".pdf") and pattern == pattern.lower():
        # If user provided .pdf, also add .PDF
        candidates += list(input_dir.glob(pattern.upper()))

    # Deduplicate while preserving order
    seen = set()
    unique = []
    for p in candidates:
        if p.suffix.lower() == ".pdf" and p not in seen:
            unique.append(p)
            seen.add(p)
    return unique


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Convert each page of PDFs into images.")
    parser.add_argument(
        "--input-dir",
        type=str,
        default=".",
        help="Directory to search for PDFs (default: current directory)",
    )
    parser.add_argument(
        "--pattern",
        type=str,
        default="*.pdf",
        help="Glob pattern for PDFs to convert (default: *.pdf)",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default="output",
        help="Root directory to save images (default: output)",
    )
    parser.add_argument(
        "--format",
        type=str,
        choices=["png", "jpg", "jpeg"],
        default="png",
        help="Output image format (default: png)",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=200,
        help="DPI for image rendering (default: 200)",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing images if present",
    )
    parser.add_argument(
        "--rename-by-doc-type",
        action="store_true",
        help="After saving each page image, OCR and classify it, then rename file to include document type",
    )
    parser.add_argument(
        "--ocr-lang",
        type=str,
        default="eng",
        help="OCR language for renaming classification (default: eng)",
    )
    parser.add_argument(
        "--translate-kannada",
        action="store_true",
        help="If a page OCR text contains Kannada, translate to English and save a *_EN image",
    )
    parser.add_argument(
        "--best-quality",
        action="store_true",
        help="Render at very high resolution (600 DPI) for near-lossless page images",
    )
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)

    input_dir = Path(args.input_dir).resolve()
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    pdf_paths = find_pdfs(input_dir=input_dir, pattern=args.pattern)

    if not pdf_paths:
        print(f"[INFO] No PDFs found in {input_dir} matching pattern '{args.pattern}'.")
        return 0

    for pdf_path in pdf_paths:
        convert_pdf_to_images(
            pdf_path=pdf_path,
            output_root=output_dir,
            image_format=args.format,
            dpi=args.dpi,
            overwrite=args.overwrite,
            rename_by_doc=args.rename_by_doc_type,
            ocr_lang=args.ocr_lang,
            translate_kannada=args.translate_kannada,
            best_quality=args.best_quality,
        )

    print(f"[DONE] Conversion complete. Images saved under: {output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
