import argparse
import json
import os
from typing import List, Optional, Dict, Any
from dataclasses import asdict

from .ocr_space_client import OCRSpaceClient
from .extractors.pan import extract_pan, PANData
from .extractors.gst import extract_gst, GSTData
from .extractors.cheque import extract_cheque, ChequeData
from .extractors.excise_license import extract_excise_license, ExciseLicenseData
from .extractors.agreement import extract_agreement, AgreementData
from .validators import KYCExtraction, assemble_report
try:
    from .signatures import run_default_comparisons, SignatureComparison  # type: ignore
except Exception:
    run_default_comparisons = None  # type: ignore
    SignatureComparison = None  # type: ignore
try:
    from openpyxl import Workbook  # type: ignore
except Exception:
    Workbook = None  # type: ignore


def guess_doc_type(path: str) -> str:
    name = os.path.basename(path).upper()
    if "PAN" in name:
        return "pan"
    if "GST" in name:
        return "gst"
    if "CHEQUE" in name or "CHQ" in name:
        return "cheque"
    if "EXCISE" in name or "LICENSE" in name or "LICENCE" in name:
        return "excise"
    if "AGREEMENT" in name or "ESTAMP" in name or "DOCUMENTSHEET" in name:
        return "agreement"
    return "unknown"


def autodetect_images(cwd: str) -> List[str]:
    candidates: List[str] = []
    for fname in os.listdir(cwd):
        if not fname.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
            continue
        candidates.append(os.path.join(cwd, fname))
    return candidates


def merge_excise(base: Optional[ExciseLicenseData], add: ExciseLicenseData) -> ExciseLicenseData:
    if base is None:
        return add
    lic = base.license_number or add.license_number
    name = base.licensee_name or add.licensee_name
    pans = list(dict.fromkeys((base.pan_in_document or []) + (add.pan_in_document or [])))
    validity = base.validity_text or add.validity_text
    return ExciseLicenseData(
        license_number=lic, licensee_name=name, pan_in_document=pans, validity_text=validity
    )


def merge_agreement(base: Optional[AgreementData], add: AgreementData) -> AgreementData:
    if base is None:
        return add
    def pick(a: Optional[str], b: Optional[str]) -> Optional[str]:
        return a or b
    return AgreementData(
        licensee_name=pick(base.licensee_name, add.licensee_name),
        license_number=pick(base.license_number, add.license_number),
        agreement_date=pick(base.agreement_date, add.agreement_date),
        validity_text=pick(base.validity_text, add.validity_text),
        first_party=pick(base.first_party, add.first_party),
        second_party=pick(base.second_party, add.second_party),
    )


def write_text_summary(path: str, report: Dict[str, Any]) -> None:
    lines: List[str] = []
    v = report["validations"]
    def _line(k: str, label: str) -> None:
        status = "OK" if v[k]["success"] else "FAIL"
        reason = v[k]["reason"]
        lines.append(f"- {label}: {status} - {reason}")

    _line("pan_vs_excise", "Excise vs PAN match")
    _line("owner_pan_present", "Owner PAN captured")
    _line("cheque_name_match", "Cheque name matches PAN/GST")
    _line("agreement_link", "Agreement links to Excise")
    _line("gst_capture", "GST names captured")
    _line("other_state_licenses", "Other state licenses")

    with open(path, "w", encoding="utf-8") as f:
        f.write("KYC Validation Summary\n")
        f.write("\n".join(lines) + "\n")


def write_xlsx_report(path: str, report: Dict[str, Any]) -> None:
    if Workbook is None:
        raise RuntimeError("openpyxl is not installed. Run: pip install -r requirements.txt")
    wb = Workbook()
    # Sheet 1: Validations
    ws = wb.active
    ws.title = "Validations"
    ws.append(["Key", "Status", "Reason"])
    for key, v in report["validations"].items():
        ws.append([key, "OK" if v["success"] else "FAIL", v["reason"]])

    # Helper to write key-value dicts
    def write_kv(sheet_name: str, data: Optional[Dict[str, Any]]) -> None:
        ws2 = wb.create_sheet(sheet_name)
        if not data:
            ws2.append(["Empty"])
            return
        for k, val in data.items():
            ws2.append([k, json.dumps(val) if isinstance(val, (dict, list)) else val])

    # Sheet 2: Owner PANs
    ws_op = wb.create_sheet("OwnerPANs")
    ws_op.append(["name", "pan"])
    for p in report["extracted"].get("owner_pans") or []:
        ws_op.append([p.get("name"), p.get("pan")])

    # Sheets for each extracted entity
    write_kv("Excise", report["extracted"].get("excise"))
    write_kv("GST", report["extracted"].get("gst"))
    write_kv("Cheque", report["extracted"].get("cheque"))
    write_kv("Agreement", report["extracted"].get("agreement"))

    # Sheet: Signatures (if present)
    sigs = report.get("signature_verification")
    if isinstance(sigs, list):
        ws_sig = wb.create_sheet("Signatures")
        ws_sig.append(["Comparison", "Similarity_Score", "Status", "Error"])
        for item in sigs:
            # item may be a dict already
            comp = item.get("comparison")
            score = item.get("similarity_score")
            status = item.get("status")
            error = item.get("error")
            ws_sig.append([comp, score, status, error])

    wb.save(path)


def generate_report(
    images: List[str],
    gst_name_characters: Optional[str] = None,
    cwd: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Run the KYC pipeline for the provided image paths and return the report dict.
    This mirrors the logic used in main(), without writing files.
    """
    workdir = cwd or os.getcwd()

    client = None  # Lazy init only if OCR is needed

    owner_pans: List[PANData] = []
    excise: Optional[ExciseLicenseData] = None
    gst: Optional[GSTData] = None
    cheque: Optional[ChequeData] = None
    agreement: Optional[AgreementData] = None

    # Ensure OCR text dump folder exists
    ocr_text_dir = os.path.join(workdir, "ocr_texts")
    try:
        os.makedirs(ocr_text_dir, exist_ok=True)
    except Exception:
        pass

    for img in images:
        doc_type = guess_doc_type(img)
        if doc_type == "unknown":
            continue
        # Try to load cached OCR text first
        base = os.path.splitext(os.path.basename(img))[0]
        out_txt = os.path.join(ocr_text_dir, f"{base}.txt")
        text: Optional[str] = None
        try:
            if os.path.exists(out_txt):
                with open(out_txt, "r", encoding="utf-8") as tf:
                    text = tf.read()
        except Exception:
            text = None

        # If no cached text, try OCR (lazy init client)
        if not text:
            try:
                if client is None:
                    client = OCRSpaceClient()
                text = client.ocr_file(img)
                # Save raw OCR text next to reports, in per-image file
                try:
                    with open(out_txt, "w", encoding="utf-8") as tf:
                        tf.write(text)
                except Exception:
                    pass
            except Exception as e:  # noqa: BLE001
                print(f"OCR failed or unavailable for {img}: {e}")
                continue

        if doc_type == "pan":
            owner_pans.append(extract_pan(text))
        elif doc_type == "gst":
            gst = extract_gst(text)
        elif doc_type == "cheque":
            cheque = extract_cheque(text)
        elif doc_type == "excise":
            parsed = extract_excise_license(text)
            excise = merge_excise(excise, parsed)
        elif doc_type == "agreement":
            parsed = extract_agreement(text)
            agreement = merge_agreement(agreement, parsed)

    extraction = KYCExtraction(
        owner_pans=owner_pans,
        excise=excise,
        gst=gst,
        cheque=cheque,
        agreement=agreement,
    )

    # Treat empty string as None to avoid over-filtering during name matching
    allowed_chars = gst_name_characters if (gst_name_characters and gst_name_characters.strip()) else None
    report = assemble_report(extraction, allowed_chars)

    # Signature verification (best-effort, optional heavy deps)
    try:
        if run_default_comparisons is not None:
            sig_results = run_default_comparisons(workdir)  # type: ignore[misc]
            try:
                report["signature_verification"] = [asdict(r) for r in sig_results]  # type: ignore[arg-type]
            except Exception:
                # Fallback: manual mapping
                report["signature_verification"] = [
                    {
                        "comparison": getattr(r, "comparison", ""),
                        "similarity_score": getattr(r, "similarity_score", 0.0),
                        "status": getattr(r, "status", ""),
                        "error": getattr(r, "error", None),
                    }
                    for r in sig_results
                ]
    except Exception as e:  # noqa: BLE001
        report["signature_verification"] = [
            {
                "comparison": "Signature verification",
                "similarity_score": 0.0,
                "status": "Skipped",
                "error": str(e),
            }
        ]

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="KYC OCR and validation using Google Vision API")
    parser.add_argument(
        "--images",
        nargs="*",
        help="List of image paths. If not provided, scans current directory.",
    )
    parser.add_argument(
        "--gst-name-characters",
        default=None,
        help="Optional set of characters to allow when matching names (GST scenario)",
    )
    parser.add_argument(
        "--output-json", default="kyc_report.json", help="Output JSON path"
    )
    parser.add_argument(
        "--output-txt", default="kyc_report.txt", help="Output text summary path"
    )
    parser.add_argument(
        "--output-xlsx", default="kyc_report.xlsx", help="Output Excel path"
    )
    args = parser.parse_args()

    images: List[str] = args.images if args.images else autodetect_images(os.getcwd())
    if not images:
        raise SystemExit("No images found. Provide --images or place images in the current folder.")

    report = generate_report(images=images, gst_name_characters=args.gst_name_characters, cwd=os.getcwd())

    with open(args.output_json, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    write_text_summary(args.output_txt, report)
    try:
        write_xlsx_report(args.output_xlsx, report)
        print(f"Wrote {args.output_json}, {args.output_txt} and {args.output_xlsx}")
    except Exception as e:  # noqa: BLE001
        print(f"Excel write skipped: {e}")


if __name__ == "__main__":
    main()


