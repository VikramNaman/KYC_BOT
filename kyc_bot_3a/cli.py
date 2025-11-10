import argparse
import os
import sys
import json
from typing import List, Dict, Any
from dotenv import load_dotenv

from services.ocr_vision import GoogleVisionClient
from services.translate import Translator
from exporter.export import export_to_excel, export_to_pdf
from services.extract import (
    extract_date_candidates,
    extract_validity_range_en,
    extract_naukar_name,
    extract_naukar_employees_en,
    extract_licensee_from_naukar_en,
    extract_licensee_name,
    extract_licensee_name_from_licence,
)
from services.signature import compute_signature_similarity


def collect_files(input_path: str) -> List[str]:
    if os.path.isdir(input_path):
        paths = []
        for name in os.listdir(input_path):
            if name.lower().endswith((".png", ".jpg", ".jpeg", ".pdf")):
                paths.append(os.path.join(input_path, name))
        return sorted(paths)
    if os.path.isfile(input_path):
        return [input_path]
    return []


def main() -> int:
    # Load environment from .env if present before reading any env-based defaults
    load_dotenv()
    parser = argparse.ArgumentParser(description="Document Verification CLI")
    parser.add_argument("--input", required=True, help="Folder or file path to process")
    parser.add_argument("--translator", default=os.getenv("TRANSLATOR_PROVIDER", "google_cloud"), choices=["googletrans", "google_cloud", "google_http", "deepl"], help="Translator provider")
    parser.add_argument("--output-tag", default=None, help="Tag to suffix processed/logs directories (e.g., 'vision' -> processed_vision, logs_vision)")
    parser.add_argument("--ocr-provider", default=os.getenv("OCR_PROVIDER", "google_vision"), choices=["google_vision"], help="OCR provider to use")
    parser.add_argument("--export", action="store_true", help="Export under output/exports/")
    parser.add_argument("--export-detailed", action="store_true", help="Also export a clearer multi-sheet Excel with validations and document details")
    parser.add_argument("--excel-only", action="store_true", help="When exporting, write only the Excel file (no PDF)")
    parser.add_argument("--licensee-name", default=None, help="Known licensee/trade name to search for (overrides extraction)")
    parser.add_argument("--licensee-en-text", default=None, help="Path to a manual English Licensee page .txt to extract licensee name from")
    parser.add_argument("--signatures", action="store_true", help="Compute signature similarity between PAN and KPI letter using default AOIs")
    parser.add_argument("--kpi-name", default=None, help="Known KPI name to search for (overrides extraction)")
    parser.add_argument("--match-threshold", type=int, default=70, help="Fuzzy match threshold (0-100) for name presence checks")
    parser.add_argument("--naukar-en-text", default=None, help="Path to a manual English Naukar Nama .txt file to use instead of OCR output for that document")
    args = parser.parse_args()
    # Ensure Vision API key is present; default to provided key if not set
    if not os.getenv("GOOGLE_VISION_API_KEY") and not os.getenv("GOOGLE_API_KEY"):
        os.environ["GOOGLE_VISION_API_KEY"] = "AIzaSyDJ6FqZ5hjUIKihRQRArT0tZiXRwGaHibI"
        os.environ["GOOGLE_API_KEY"] = os.environ["GOOGLE_VISION_API_KEY"]


    # Ensure output env is set BEFORE importing pipeline (so it picks correct dirs)
    if args.output_tag:
        base_out = os.path.join(os.getcwd(), "output")
        os.environ["OUTPUT_PROCESSED_DIR"] = os.path.join(base_out, f"processed_{args.output_tag}")
        os.environ["OUTPUT_LOGS_DIR"] = os.path.join(base_out, f"logs_{args.output_tag}")

    # Lazy import after env setup
    from services.pipeline import process_document_bytes, aggregate_results  # noqa: WPS433

    files = collect_files(args.input)
    if not files:
        print("No input files found.")
        return 1

    os.environ["TRANSLATOR_PROVIDER"] = args.translator
    # (dirs already set above before pipeline import)
    # OCR provider: Google Vision only
    ocr_client = GoogleVisionClient(default_languages="en")
    translator = Translator()

    docs: List[Dict[str, Any]] = []
    for path in files:
        with open(path, "rb") as fh:
            res = process_document_bytes(os.path.basename(path), fh.read(), ocr_client, translator)
            docs.append(res)

    # Optional: inject/replace Naukar Nama from a provided manual English text
    if args.naukar_en_text and os.path.isfile(args.naukar_en_text):
        try:
            with open(args.naukar_en_text, "r", encoding="utf-8") as fh:
                naukar_text_en = fh.read()
        except Exception:
            naukar_text_en = None
        if naukar_text_en:
            extracted = {}
            extracted["date_candidates"] = extract_date_candidates(naukar_text_en) or []
            vr = extract_validity_range_en(naukar_text_en)
            if vr:
                extracted["validity_range"] = vr
            nname = extract_naukar_name(naukar_text_en)
            if nname:
                extracted["naukar_name"] = nname
            emps = extract_naukar_employees_en(naukar_text_en)
            if emps:
                extracted["employees"] = emps
            lic = extract_licensee_from_naukar_en(naukar_text_en)
            if lic:
                extracted["licensee_name"] = lic

            manual_doc: Dict[str, Any] = {
                "file": os.path.basename(args.naukar_en_text),
                "doc_type": "naukar_nama",
                "text": "",
                "text_en": naukar_text_en,
                "extracted": extracted,
                "ocr_success": True,
                "ocr_error": None,
                "json_path": None,
                "log_text_path": args.naukar_en_text,
                "log_text_en_path": args.naukar_en_text,
            }

            replaced = False
            for i, d in enumerate(docs):
                if (d.get("doc_type") or "").lower() == "naukar_nama":
                    docs[i] = manual_doc
                    replaced = True
                    break
            if not replaced:
                docs.append(manual_doc)

    # If manual licensee text is provided, try extracting licensee name from it
    if args.licensee_en_text and os.path.isfile(args.licensee_en_text) and not args.licensee_name:
        try:
            with open(args.licensee_en_text, "r", encoding="utf-8") as fh:
                lic_text_en = fh.read()
            extracted_licensee = extract_licensee_name_from_licence(lic_text_en) or extract_licensee_name(lic_text_en)
            if extracted_licensee:
                args.licensee_name = extracted_licensee
        except Exception:
            pass
    if args.licensee_name:
        print(f"Using licensee name: {args.licensee_name}")

    summary = aggregate_results(
        docs,
        provided_kpi_name=args.kpi_name,
        provided_licensee_name=args.licensee_name,
        match_threshold=args.match_threshold,
    )
    # Signature comparison (optional, uses default file names under the input folder)
    if args.signatures:
        pan_path = os.path.join(args.input, "pan_page_002.png")
        kpi_path = os.path.join(args.input, "Kpi_A_C_No_kpi.png")
        if os.path.exists(pan_path) and os.path.exists(kpi_path):
            # Use updated AOIs from user's instruction
            score, status = compute_signature_similarity(
                pan_path,
                kpi_path,
                pan_sig_aoi=(100, 480, 250, 100),
                kpi_sig_aoi=(650, 430, 300, 100),
            )
            summary["signature_similarity"] = score
            summary["signature_status"] = status
            summary["signature_pan_path"] = pan_path
            summary["signature_kpi_path"] = kpi_path
            summary["signature_pan_aoi"] = (100, 480, 250, 100)
            summary["signature_kpi_aoi"] = (650, 430, 300, 100)
        else:
            summary["signature_similarity"] = None
            summary["signature_status"] = "Signature images not found"
    print(json.dumps(summary, indent=2, ensure_ascii=False))

    if args.export:
        export_dir = os.path.join(os.getcwd(), "output", "exports")
        os.makedirs(export_dir, exist_ok=True)
        rows = [{**summary, "file": "SUMMARY", "doc_type": "summary"}] + docs
        export_to_excel(rows, os.path.join(export_dir, "verification_results.xlsx"))
        if not args.excel_only:
            export_to_pdf(rows, os.path.join(export_dir, "verification_results.pdf"))
        print(f"Exports saved under: {export_dir}")

    if getattr(args, "export_detailed", False):
        # Write a more readable multi-sheet workbook
        export_dir = os.path.join(os.getcwd(), "output", "exports")
        os.makedirs(export_dir, exist_ok=True)
        rows = [{**summary, "file": "SUMMARY", "doc_type": "summary"}] + docs
        # File name can carry the tag if present
        base_name = "verification_results_detailed.xlsx"
        if args.output_tag:
            base_name = f"verification_results_{args.output_tag}_detailed.xlsx"
        from exporter.export import export_to_excel_detailed  # lazy import

        export_to_excel_detailed(rows, docs, os.path.join(export_dir, base_name))
        print(f"Detailed export saved under: {export_dir}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())


