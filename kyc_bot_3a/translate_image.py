#!/usr/bin/env python3

import argparse
import os
from pathlib import Path
from typing import Tuple

from services.ocr_vision import GoogleVisionClient
from services.translate import Translator

from PIL import Image, ImageDraw, ImageFont
import textwrap


def render_text_to_image(text: str, base_width: int) -> Image.Image:
    font = ImageFont.load_default()
    max_line_chars = max(20, int(base_width / 10))
    lines = []
    for para in (text or "").splitlines():
        if not para.strip():
            lines.append("")
            continue
        lines.extend(textwrap.wrap(para, width=max_line_chars))

    dummy = Image.new("RGB", (base_width, 10), color="white")
    draw_dummy = ImageDraw.Draw(dummy)
    line_h = draw_dummy.textbbox((0, 0), "Ag", font=font)[3] + 6
    margin = 24
    height = margin * 2 + line_h * max(1, len(lines))
    img = Image.new("RGB", (base_width, height), color="white")
    draw = ImageDraw.Draw(img)
    y = margin
    for ln in lines:
        draw.text((margin, y), ln, fill="black", font=font)
        y += line_h
    return img


def _get_font(size: int) -> ImageFont.ImageFont:
    # Try common macOS fonts; fall back to default bitmap font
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


def draw_translation_overlay(orig: Image.Image, text: str) -> Image.Image:
    font = _get_font(24)
    width = orig.width
    max_line_chars = max(20, int(width / 10))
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
    # Draw header bar
    bar_top = orig.height
    draw.rectangle([(0, bar_top), (width, bar_top + header_h)], fill=(0, 82, 204))
    header_font = _get_font(26)
    draw.text((margin, bar_top + 12), "English Translation", fill="white", font=header_font)
    # Draw translated text area
    draw.rectangle([(0, bar_top + header_h), (width, bar_top + overlay_h)], fill=(245, 245, 245))
    y = bar_top + header_h + margin
    for ln in lines:
        draw.text((margin, y), ln, fill="black", font=font)
        y += line_h
    return out


def draw_full_translation_page(base_width: int, base_height: int, text: str) -> Image.Image:
    font = _get_font(28)
    max_line_chars = max(25, int(base_width / 9))
    lines = []
    for para in (text or "").splitlines():
        if not para.strip():
            lines.append("")
            continue
        lines.extend(textwrap.wrap(para, width=max_line_chars))
    dummy = Image.new("RGB", (base_width, 10), color="white")
    draw_dummy = ImageDraw.Draw(dummy)
    line_h = draw_dummy.textbbox((0, 0), "Ag", font=font)[3] + 12
    margin = 36
    title_h = 60
    height = max(base_height, title_h + margin * 2 + line_h * max(1, len(lines)))
    img = Image.new("RGB", (base_width, height), color="white")
    draw = ImageDraw.Draw(img)
    title_font = _get_font(32)
    draw.text((margin, margin), "English Translation", fill=(0, 82, 204), font=title_font)
    y = margin + title_h
    for ln in lines:
        draw.text((margin, y), ln, fill="black", font=font)
        y += line_h
    return img


def translate_image(image_path: Path) -> Tuple[Path, str]:
    # Ensure googletrans is used
    os.environ["TRANSLATOR_PROVIDER"] = "googletrans"

    ocr = GoogleVisionClient(default_languages="en")
    tr = Translator()

    content = image_path.read_bytes()
    ocr_res = ocr.extract_text_from_bytes(content, image_path.name, language_codes="eng", retry=1)
    if not ocr_res.get("success"):
        raise RuntimeError(f"OCR failed: {ocr_res.get('error')}")

    text = ocr_res.get("text") or ""
    tr_res = tr.translate_to_english(text)
    if not tr_res.get("success"):
        raise RuntimeError(f"Translation failed: {tr_res.get('error')}")
    translated = tr_res.get("translated") or ""

    # Overlay translation onto the original image (extend canvas)
    with Image.open(image_path) as im:
        out_img = draw_translation_overlay(im, translated)
        out_path = image_path.with_name(image_path.stem + "_EN_OVERLAY.png")
        out_img.save(out_path.as_posix())
        # Also produce a clean English-only page for readability
        full_img = draw_full_translation_page(im.width, im.height, translated)
        full_out = image_path.with_name(image_path.stem + "_TRANSLATED.png")
        full_img.save(full_out.as_posix())
    return out_path, translated


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="OCR + Translate an image and save _EN.png")
    p.add_argument("--image", required=True, help="Path to the image file")
    return p.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    img_path = Path(args.image).resolve()
    if not img_path.exists():
        print(f"[ERROR] Not found: {img_path}")
        return 1
    try:
        out_path, _ = translate_image(img_path)
        print(f"[OK] Wrote {out_path}")
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"[ERROR] {exc}")
        return 2


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv[1:]))


