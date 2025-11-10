#!/usr/bin/env python3

import json
import re
from pathlib import Path
from typing import Dict, List, Any

from services.ocr_vision import GoogleVisionClient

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
    "naukarnama", "naukar nama", "naukar",
]
LICENSEE_OWNER_TERMS = ["licensee", "owner", "gst", "trade name", "license"]
PAN_TERMS = ["pan", "permanent account number", "income tax department"]


def has_kannada(text: str) -> bool:
    return bool(KAN_SCRIPTS.search(text))


def contains_any(text: str, keywords: List[str]) -> bool:
    t = text.lower()
    return any(k in t for k in keywords)


def detect_pan_numbers(text: str) -> List[str]:
    t = re.sub(r"[^A-Za-z0-9]", " ", text.upper())
    return list(dict.fromkeys(PAN_REGEX.findall(t)))


def classify_text(text: str) -> Dict[str, Any]:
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


def main() -> int:
    workspace = Path(__file__).resolve().parent
    output_root = workspace / "output"
    text_root = workspace / "output_text"
    text_root.mkdir(parents=True, exist_ok=True)

    # Initialize Google Vision OCR
    vision = GoogleVisionClient(default_languages="en")

    results: Dict[str, Any] = {"images": [], "candidates": {
        "naukar_nama": [],
        "kpi_letter": [],
        "pan_of_kpi": [],
        "cheque": [],
    }}

    image_paths: List[Path] = []
    for pdf_dir in sorted(output_root.glob('*')):
        if not pdf_dir.is_dir():
            continue
        for img in sorted(pdf_dir.glob('page_*.png')):
            image_paths.append(img)

    if not image_paths:
        print("No images found under output/ to OCR.")
        return 1

    for img_path in image_paths:
        # OCR via Google Vision
        ocr_res = vision.extract_text_from_path(img_path.as_posix(), language_codes="en")
        text = (ocr_res.get("text") or "").strip()

        # Save raw text next to outputs for debugging
        rel_dir = img_path.parent.name
        txt_dir = text_root / rel_dir
        txt_dir.mkdir(parents=True, exist_ok=True)
        txt_file = txt_dir / (img_path.stem + ".txt")
        txt_file.write_text(text)

        flags = classify_text(text)

        rec = {
            "image": img_path.as_posix(),
            "flags": flags,
        }
        results["images"].append(rec)

        # Candidates
        if flags["is_kannada"] or flags["has_naukar_terms"]:
            results["candidates"]["naukar_nama"].append(rec["image"])
        if flags["has_kpi_terms"] and not flags["has_cheque_terms"]:
            results["candidates"]["kpi_letter"].append(rec["image"])
        if flags["has_pan"] or flags["has_pan_terms"]:
            results["candidates"]["pan_of_kpi"].append(rec["image"])
        if flags["has_cheque_terms"]:
            results["candidates"]["cheque"].append(rec["image"])

    # De-duplicate
    for key in list(results["candidates"].keys()):
        seen = set()
        unique_list = []
        for p in results["candidates"][key]:
            if p not in seen:
                unique_list.append(p)
                seen.add(p)
        results["candidates"][key] = unique_list

    out_path = workspace / "scan_results_ocr.json"
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2))
    print(f"[OK] Wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
