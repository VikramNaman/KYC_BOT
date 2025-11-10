#!/usr/bin/env python3

import json
import re
from pathlib import Path
from typing import Dict, List, Any

import fitz  # PyMuPDF


KAN_SCRIPTS = re.compile(r"[\u0C80-\u0CFF]")  # Kannada Unicode block
PAN_REGEX = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")

# Heuristic keyword sets
KPI_TERMS = [
    "kpi", "key person", "key personnel", "authoriz", "appointment", "intimation", "nomination", "kyc",
]
CHEQUE_TERMS = [
    "cheque", "check", "a/c", "account payee", "payee", "pay", "rupees", "ifsc", "micr", "cts-2010",
    "branch", "bank", "bearer", "crossed", "draft",
]
NAUKAR_TERMS = [
    "naukarnama", "naukar nama", "naukar",  # transliterated possibilities
]
LICENSEE_OWNER_TERMS = ["licensee", "owner", "gst", "trade name", "license"]
PAN_TERMS = ["pan", "permanent account number", "income tax department"]


def page_text(document: fitz.Document, page_index: int) -> str:
    page = document.load_page(page_index)
    return page.get_text("text") or ""


def has_kannada(text: str) -> bool:
    return bool(KAN_SCRIPTS.search(text))


def contains_any(text: str, keywords: List[str]) -> bool:
    t = text.lower()
    return any(k in t for k in keywords)


def detect_pan_numbers(text: str) -> List[str]:
    # PAN usually uppercase; ensure we match after upcasing alphabetics
    t = re.sub(r"[^A-Za-z0-9]", " ", text.upper())
    return list(dict.fromkeys(PAN_REGEX.findall(t)))  # unique preserve order


def classify_page(text: str) -> Dict[str, Any]:
    flags = {
        "is_kannada": has_kannada(text),
        "has_pan": False,
        "has_kpi_terms": False,
        "has_cheque_terms": False,
        "has_naukar_terms": False,
        "has_licensee_owner_terms": False,
        "has_pan_terms": False,
        "pan_numbers": [],
    }
    flags["has_kpi_terms"] = contains_any(text, KPI_TERMS)
    flags["has_cheque_terms"] = contains_any(text, CHEQUE_TERMS)
    flags["has_naukar_terms"] = contains_any(text, NAUKAR_TERMS)
    flags["has_licensee_owner_terms"] = contains_any(text, LICENSEE_OWNER_TERMS)
    flags["has_pan_terms"] = contains_any(text, PAN_TERMS)

    pans = detect_pan_numbers(text)
    if pans:
        flags["has_pan"] = True
        flags["pan_numbers"] = pans
    return flags


def map_image_path(output_root: Path, pdf_stem: str, page_number_1based: int) -> Path:
    return output_root / pdf_stem / f"page_{page_number_1based:03d}.png"


def main() -> int:
    workspace = Path(__file__).resolve().parent
    pdf_dir = workspace
    output_root = workspace / "output"

    results: Dict[str, Any] = {"pdfs": [], "candidates": {
        "naukar_nama": [],
        "kpi_letter": [],
        "pan_of_kpi": [],
        "cheque": [],
    }}

    pdf_paths = sorted(pdf_dir.glob("*.pdf"))
    if not pdf_paths:
        print("No PDFs found to scan.")
        print("Expected PDFs in", pdf_dir)
        return 1

    for pdf_path in pdf_paths:
        try:
            doc = fitz.open(pdf_path)
        except Exception as exc:
            print(f"[WARN] Cannot open {pdf_path.name}: {exc}")
            continue

        pdf_entry = {"pdf": pdf_path.name, "pages": []}
        stem = pdf_path.stem

        for i in range(doc.page_count):
            text = page_text(doc, i)
            flags = classify_page(text)
            page_info = {
                "index": i + 1,
                "image": map_image_path(output_root, stem, i + 1).as_posix(),
                "flags": flags,
            }
            pdf_entry["pages"].append(page_info)

            # Collect candidates per task heuristics
            if flags["is_kannada"] or flags["has_naukar_terms"]:
                # Likely Naukar Nama
                results["candidates"]["naukar_nama"].append(page_info["image"])

            if flags["has_kpi_terms"] and not flags["has_cheque_terms"]:
                # Likely KPI Letter (avoid cheque noise)
                results["candidates"]["kpi_letter"].append(page_info["image"])

            if flags["has_pan"] or flags["has_pan_terms"]:
                # Likely PAN page
                results["candidates"]["pan_of_kpi"].append(page_info["image"])

            if flags["has_cheque_terms"]:
                results["candidates"]["cheque"].append(page_info["image"])

        results["pdfs"].append(pdf_entry)
        doc.close()

    # De-duplicate candidates while preserving order
    for key in list(results["candidates"].keys()):
        seen = set()
        unique_list = []
        for p in results["candidates"][key]:
            if p not in seen:
                unique_list.append(p)
                seen.add(p)
        results["candidates"][key] = unique_list

    out_path = workspace / "scan_results.json"
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2))
    print(f"[OK] Wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
