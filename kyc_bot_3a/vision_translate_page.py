#!/usr/bin/env python3

import os
import sys
import json
import base64
from pathlib import Path
from typing import Tuple

import requests


def read_bytes(path: Path) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def call_vision_rest(img_b64: str, api_key: str) -> dict:
    endpoint = f"https://vision.googleapis.com/v1/images:annotate?key={api_key}"
    body = {
        "requests": [
            {
                "image": {"content": img_b64},
                "features": [{"type": "TEXT_DETECTION"}],
            }
        ]
    }
    resp = requests.post(endpoint, json=body, timeout=120)
    resp.raise_for_status()
    return resp.json()


def extract_text_from_vision(result: dict) -> str:
    responses = result.get("responses") or []
    if not responses:
        return ""
    r0 = responses[0]
    if "fullTextAnnotation" in r0 and r0["fullTextAnnotation"].get("text"):
        return r0["fullTextAnnotation"]["text"]
    if r0.get("textAnnotations"):
        return (r0["textAnnotations"][0] or {}).get("description", "")
    return ""


def call_translate_http(text: str, api_key: str) -> dict:
    endpoint = f"https://translation.googleapis.com/language/translate/v2?key={api_key}"
    body = {"q": text, "source": "kn", "target": "en", "format": "text"}
    resp = requests.post(endpoint, json=body, timeout=120)
    resp.raise_for_status()
    return resp.json()


def extract_translated_text(result: dict) -> str:
    data = result.get("data") or {}
    translations = data.get("translations") or []
    if translations:
        return translations[0].get("translatedText", "")
    return ""


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("Usage: vision_translate_page.py --image <path> [--out-tag <tag>]")
        return 2
    image_path = None
    out_tag = None
    i = 1
    while i < len(argv):
        if argv[i] == "--image" and i + 1 < len(argv):
            image_path = Path(argv[i + 1])
            i += 2
            continue
        if argv[i] == "--out-tag" and i + 1 < len(argv):
            out_tag = argv[i + 1]
            i += 2
            continue
        i += 1
    if not image_path:
        print("--image is required")
        return 2

    vision_key = (
        os.getenv("GOOGLE_VISION_API_KEY")
        or os.getenv("GOOGLE_API_KEY")
        or ""
    )
    translate_key = (
        os.getenv("GOOGLE_TRANSLATE_API_KEY")
        or os.getenv("GOOGLE_API_KEY")
        or ""
    )
    if not vision_key:
        print("ERROR: GOOGLE_VISION_API_KEY not set")
        return 3
    if not translate_key:
        print("WARN: GOOGLE_TRANSLATE_API_KEY not set; translation will be skipped")

    img_b64 = base64.b64encode(read_bytes(image_path)).decode("utf-8")
    vis_json = call_vision_rest(img_b64, vision_key)
    detected = extract_text_from_vision(vis_json)
    translated = ""
    tr_json = {}
    if detected.strip() and translate_key:
        tr_json = call_translate_http(detected, translate_key)
        translated = extract_translated_text(tr_json)

    # Save under output/manual_vision[/<tag>]/
    base_out = Path.cwd() / "output" / "manual_vision"
    if out_tag:
        base_out = base_out / out_tag
    base_out.mkdir(parents=True, exist_ok=True)
    stem = image_path.stem
    (base_out / f"{stem}.kn.txt").write_text(detected, encoding="utf-8")
    (base_out / f"{stem}.en.txt").write_text(translated, encoding="utf-8")
    (base_out / f"{stem}.vision.json").write_text(json.dumps(vis_json, ensure_ascii=False, indent=2))
    if tr_json:
        (base_out / f"{stem}.translate.json").write_text(json.dumps(tr_json, ensure_ascii=False, indent=2))
    print(f"Saved: {base_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))


