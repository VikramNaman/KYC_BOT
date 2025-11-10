#!/usr/bin/env python3

import argparse
import os
from pathlib import Path
from typing import Tuple

import pytesseract
from PIL import Image, ImageOps, ImageFilter, ImageDraw, ImageFont

from services.translate import Translator


def _get_font(size: int) -> ImageFont.ImageFont:
    for path in [
        "/Library/Fonts/Arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/System/Library/Fonts/SFNS.ttf",
        "/System/Library/Fonts/SFNSDisplay.ttf",
    ]:
        try:
            if os.path.exists(path):
                return ImageFont.truetype(path, size=size)
        except Exception:
            continue
    return ImageFont.load_default()


essential_psm = "--oem 1 --psm 6"  # LSTM engine; assume a uniform block of text

def preprocess_variants(img: Image.Image) -> list[Image.Image]:
    # Base grayscale and autocontrast
    base = ImageOps.grayscale(img)
    base = ImageOps.autocontrast(base)
    if base.width < 1600:
        scale = 1600 / float(base.width)
        base = base.resize((int(base.width * scale), int(base.height * scale)))

    variants: list[Image.Image] = []
    # 1) Median filter + threshold 150
    v1 = base.filter(ImageFilter.MedianFilter(size=3)).point(lambda p: 255 if p > 150 else 0)
    variants.append(v1)
    # 2) Median filter + threshold 180
    v2 = base.filter(ImageFilter.MedianFilter(size=3)).point(lambda p: 255 if p > 180 else 0)
    variants.append(v2)
    # 3) Plain autocontrast grayscale (no threshold)
    variants.append(base)
    # 4) Sharpen slight
    v4 = base.filter(ImageFilter.UnsharpMask(radius=2, percent=125, threshold=3))
    variants.append(v4)
    return variants


def configure_tesseract() -> None:
    # Allow overriding tesseract binary path via env
    cmd = os.getenv("TESSERACT_CMD")
    if not cmd:
        # Try common Homebrew paths
        for p in ["/opt/homebrew/bin/tesseract", "/usr/local/bin/tesseract"]:
            if os.path.exists(p):
                cmd = p
                break
    if cmd:
        pytesseract.pytesseract.tesseract_cmd = cmd

    # If project tessdata exists, default TESSDATA_PREFIX
    proj_tessdata = "/Users/namanvikram/Downloads/kyc_bot_3/tessdata"
    if os.path.isdir(proj_tessdata) and not os.getenv("TESSDATA_PREFIX"):
        os.environ["TESSDATA_PREFIX"] = proj_tessdata


def ocr_with_tesseract(image_path: Path, lang: str = "kan+eng") -> str:
    configure_tesseract()
    with Image.open(image_path) as im:
        variant_images = preprocess_variants(im)
        psm_list = [6, 4, 3, 11, 12]

        best_text = ""
        for v in variant_images:
            for psm in psm_list:
                cfg = f"--oem 1 --psm {psm}"
                try:
                    txt = pytesseract.image_to_string(v, lang=lang, config=cfg)
                except Exception:
                    continue
                txt = (txt or "").strip()
                if len(txt) > len(best_text):
                    best_text = txt
        return best_text.strip()


def draw_overlay(orig: Image.Image, text: str) -> Image.Image:
    font = _get_font(24)
    width = orig.width
    # Wrap text
    import textwrap

    max_line_chars = max(22, int(width / 10))
    lines = []
    for para in (text or "").splitlines():
        if not para.strip():
            lines.append("")
            continue
        lines.extend(textwrap.wrap(para, width=max_line_chars))

    dummy = Image.new("RGB", (width, 10), color="white")
    draw_dummy = ImageDraw.Draw(dummy)
    line_h = draw_dummy.textbbox((0, 0), "Ag", font=font)[3] + 10
    margin = 24
    header_h = 48
    overlay_h = header_h + margin * 2 + line_h * max(1, len(lines))

    out = Image.new("RGB", (width, orig.height + overlay_h), color="white")
    out.paste(orig, (0, 0))
    draw = ImageDraw.Draw(out)
    # Header
    bar_top = orig.height
    draw.rectangle([(0, bar_top), (width, bar_top + header_h)], fill=(0, 82, 204))
    header_font = _get_font(26)
    draw.text((margin, bar_top + 12), "English Translation (Tesseract)", fill="white", font=header_font)
    # Body
    draw.rectangle([(0, bar_top + header_h), (width, bar_top + overlay_h)], fill=(245, 245, 245))
    y = bar_top + header_h + margin
    for ln in lines:
        draw.text((margin, y), ln, fill="black", font=font)
        y += line_h
    return out


def draw_full_page(width: int, height: int, text: str) -> Image.Image:
    font = _get_font(28)
    import textwrap

    max_line_chars = max(25, int(width / 9))
    lines = []
    for para in (text or "").splitlines():
        if not para.strip():
            lines.append("")
            continue
        lines.extend(textwrap.wrap(para, width=max_line_chars))

    dummy = Image.new("RGB", (width, 10), color="white")
    draw_dummy = ImageDraw.Draw(dummy)
    line_h = draw_dummy.textbbox((0, 0), "Ag", font=font)[3] + 12
    margin = 36
    title_h = 60
    page_h = max(height, title_h + margin * 2 + line_h * max(1, len(lines)))

    img = Image.new("RGB", (width, page_h), color="white")
    draw = ImageDraw.Draw(img)
    title_font = _get_font(32)
    draw.text((margin, margin), "English Translation (Tesseract)", fill=(0, 82, 204), font=title_font)
    y = margin + title_h
    for ln in lines:
        draw.text((margin, y), ln, fill="black", font=font)
        y += line_h
    return img


def translate_text(text: str) -> str:
    os.environ["TRANSLATOR_PROVIDER"] = "googletrans"
    tr = Translator()
    res = tr.translate_to_english(text)
    if not res.get("success"):
        return text
    return res.get("translated") or text


def run(image_path: Path) -> None:
    out_dir = image_path.parent
    # OCR with Tesseract (Kannada + English)
    try:
        raw_text = ocr_with_tesseract(image_path, lang="kan+eng")
    except pytesseract.pytesseract.TesseractNotFoundError as exc:
        print("[ERROR] Tesseract binary not found. Install with: brew install tesseract")
        raise SystemExit(2)

    # Save raw
    (out_dir / (image_path.stem + ".tess.txt")).write_text(raw_text)

    # Translate
    translated = translate_text(raw_text)
    (out_dir / (image_path.stem + ".tess.en.txt")).write_text(translated)

    # Render overlay and full translation page
    with Image.open(image_path) as im:
        overlay = draw_overlay(im, translated)
        overlay.save((out_dir / (image_path.stem + "_TESS_EN_OVERLAY.png")).as_posix())
        full = draw_full_page(im.width, im.height, translated)
        full.save((out_dir / (image_path.stem + "_TESS_TRANSLATED.png")).as_posix())
    print("[OK] Tesseract OCR & translation saved.")


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Run Tesseract OCR on a page image and translate to English")
    p.add_argument("--image", required=False, help="Path to the image file")
    return p.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    if args.image:
        img = Path(args.image).resolve()
    else:
        # Default to page 1 in the KPI folder
        img = Path("/Users/namanvikram/Downloads/kyc_bot_3/output/3a.KPI - 2049/page_001.png").resolve()
    if not img.exists():
        print(f"[ERROR] Not found: {img}")
        return 1
    run(img)
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv[1:]))
