import os
import re
from typing import Dict, Any, List, Optional

from services.ocr_space import OCRSpaceClient
from services.translate import Translator
from services.classify import classify_document
from services.extract import (
    extract_pan,
    extract_bank_details,
    extract_kpi_name_from_letter,
    extract_licensee_name,
    extract_date_candidates,
    extract_naukar_name,
)
from services.validate import is_in_current_financial_year, names_match
from utils.io_utils import write_json, write_text, ensure_dir


OUTPUT_DIR = os.path.join(os.getcwd(), "output", "processed")
LOGS_DIR = os.path.join(os.getcwd(), "output", "logs")


def process_document_bytes(
    filename: str,
    data: bytes,
    ocr_client: OCRSpaceClient,
    translator: Translator,
) -> Dict[str, Any]:
    ocr_res = ocr_client.extract_text_from_bytes(data, filename, retry=1)
    text = ocr_res.get("text", "")

    # Translate to English (best-effort)
    tr_res = translator.translate_to_english(text)
    translated = tr_res.get("translated", text)

    # Classify
    cls_en = classify_document(translated)
    cls_orig = classify_document(text)
    doc_type = cls_en.get("type") if cls_en.get("type") != "unknown" else cls_orig.get("type")

    # Extract fields per type
    extracted: Dict[str, Any] = {}
    if doc_type == "pan_card":
        extracted["pan"] = extract_pan(translated) or extract_pan(text)
    elif doc_type == "cancelled_cheque":
        extracted["bank_details"] = extract_bank_details(translated + "\n" + text)
    elif doc_type == "kpi_letter":
        extracted["kpi_name"] = extract_kpi_name_from_letter(translated) or extract_kpi_name_from_letter(text)
    elif doc_type == "excise_licence":
        extracted["licensee_name"] = extract_licensee_name(translated) or extract_licensee_name(text)
    elif doc_type == "naukar_nama":
        date_cands = extract_date_candidates(translated) or extract_date_candidates(text)
        extracted["date_candidates"] = date_cands
        naukar_name = extract_naukar_name(translated) or extract_naukar_name(text)
        if naukar_name:
            extracted["naukar_name"] = naukar_name

    # Persist per-document JSON and logs
    base = os.path.splitext(os.path.basename(filename))[0]
    ensure_dir(OUTPUT_DIR)
    ensure_dir(LOGS_DIR)
    json_out_path = os.path.join(OUTPUT_DIR, f"{base}.json")
    log_text_path = os.path.join(LOGS_DIR, f"{base}.txt")
    log_text_en_path = os.path.join(LOGS_DIR, f"{base}.en.txt")
    write_json(
        json_out_path,
        {
            "file": filename,
            "doc_type": doc_type,
            "classification": {"en": cls_en, "orig": cls_orig},
            "ocr": {"success": ocr_res.get("success"), "logs": ocr_res.get("logs"), "error": ocr_res.get("error")},
            "translation": {"provider": tr_res.get("provider"), "error": tr_res.get("error")},
            "extracted": extracted,
        },
    )
    write_text(log_text_path, text)
    write_text(log_text_en_path, translated)

    return {
        "file": filename,
        "doc_type": doc_type,
        "text": text,
        "text_en": translated,
        "extracted": extracted,
        "ocr_success": ocr_res.get("success"),
        "ocr_error": ocr_res.get("error"),
        "json_path": json_out_path,
        "log_text_path": log_text_path,
        "log_text_en_path": log_text_en_path,
    }


def aggregate_results(docs: List[Dict[str, Any]]) -> Dict[str, Any]:
    # Build a map by doc type
    by_type: Dict[str, Dict[str, Any]] = {}
    for d in docs:
        t = d.get("doc_type") or "unknown"
        if t not in by_type:
            by_type[t] = d

    naukar = by_type.get("naukar_nama")
    kpi_letter = by_type.get("kpi_letter")
    pan_doc = by_type.get("pan_card")
    cheque = by_type.get("cancelled_cheque")
    licence = by_type.get("excise_licence")

    # KPI name (prefer explicit table header across all docs)
    def find_kpi_name_in_text_block(text_block: str) -> Optional[str]:
        lines = [ln.strip() for ln in (text_block or "").splitlines() if ln.strip()]
        for idx, ln in enumerate(lines):
            if re.search(r"\bNAME\s+OF\s+KPI\b", ln, re.IGNORECASE):
                for j in range(idx + 1, min(idx + 5, len(lines))):
                    cand = lines[j]
                    if re.search(r"\b(PAN|A/C|AC\s*NO|IFSC|IFS\s*CODE|CODE)\b", cand, re.IGNORECASE):
                        continue
                    cand_clean = re.sub(r"[^A-Za-z .]", " ", cand).strip()
                    toks = [t for t in cand_clean.split() if t]
                    if 1 <= len(toks) <= 4 and any(t[0].isupper() for t in toks):
                        return cand_clean.title()
        return None

    kpi_name: Optional[str] = None
    for d in docs:
        name = find_kpi_name_in_text_block((d.get("text_en") or "")) or find_kpi_name_in_text_block((d.get("text") or ""))
        if name:
            kpi_name = name
            break
    if not kpi_name and kpi_letter:
        kpi_name = (kpi_letter.get("extracted") or {}).get("kpi_name")
    if not kpi_name:
        for d in docs:
            t_en = d.get("text_en") or ""
            t = d.get("text") or ""
            kpi_name = extract_kpi_name_from_letter(t_en) or extract_kpi_name_from_letter(t)
            if kpi_name:
                break

    # KPI PAN (prefer classified PAN, else scan all docs)
    kpi_pan = None
    if pan_doc:
        kpi_pan = (pan_doc.get("extracted") or {}).get("pan")
    if not kpi_pan:
        for d in docs:
            t_combo = (d.get("text_en") or "") + "\n" + (d.get("text") or "")
            pan = extract_pan(t_combo)
            if pan:
                kpi_pan = pan
                break

    # Bank details (prefer cheque, else best candidate across docs)
    bank_details = None
    if cheque:
        bank_details = (cheque.get("extracted") or {}).get("bank_details")
    if not bank_details:
        best = None
        best_score = -1
        for d in docs:
            t_combo = (d.get("text_en") or "") + "\n" + (d.get("text") or "")
            bd = extract_bank_details(t_combo)
            if not any(bd.values()):
                continue
            score = int(bool(bd.get("ifsc"))) + int(bool(bd.get("account_number"))) + int(bool(bd.get("account_name"))) + int(bool(bd.get("branch")))
            if score > best_score:
                best, best_score = bd, score
        if best:
            bank_details = best

    # If KPI name still missing but cheque has account_name, use it as proxy
    if not kpi_name and bank_details and bank_details.get("account_name"):
        kpi_name = bank_details.get("account_name")

    # Licensee name (prefer licence page, else scan all docs)
    licensee_name = None
    if licence:
        licensee_name = (licence.get("extracted") or {}).get("licensee_name")
    if not licensee_name:
        for d in docs:
            t_combo = (d.get("text_en") or "") + "\n" + (d.get("text") or "")
            name = extract_licensee_name(t_combo)
            if name:
                licensee_name = name
                break

    # Naukar Nama validations
    naukar_nama_valid = False
    kpi_in_naukar_nama = False
    licensee_name_match = False
    kpi_name_match_with_naukar = False
    naukar_name_value = None

    if naukar:
        date_cands = (naukar.get("extracted") or {}).get("date_candidates") or []
        picked_date = date_cands[-1] if date_cands else None
        naukar_nama_valid = is_in_current_financial_year(picked_date)
        naukar_name_value = (naukar.get("extracted") or {}).get("naukar_name")
        if not naukar_name_value:
            # Fallback: try Tesseract translated text if present
            base = os.path.splitext(os.path.basename(naukar.get("file") or ""))[0]
            tess_en_path = os.path.join(LOGS_DIR, f"{base}.tess.en.txt")
            try:
                with open(tess_en_path, "r", encoding="utf-8") as fh:
                    tess_text = fh.read()
                    naukar_name_value = extract_naukar_name(tess_text)
            except Exception:
                # Search under output/* directories for a matching tess.en file
                try:
                    search_root = os.path.join(os.getcwd(), "output")
                    for root, _, files in os.walk(search_root):
                        target = f"{base}.tess.en.txt"
                        if target in files:
                            p = os.path.join(root, target)
                            with open(p, "r", encoding="utf-8") as fh2:
                                tess_text = fh2.read()
                                naukar_name_value = extract_naukar_name(tess_text)
                            break
                except Exception:
                    pass

        if kpi_name:
            naukar_text_combo = (naukar.get("text_en") or "") + "\n" + (naukar.get("text") or "")
            kpi_in_naukar_nama = names_match(kpi_name, naukar_text_combo, threshold=70)
            if naukar_name_value:
                kpi_name_match_with_naukar = names_match(kpi_name, naukar_name_value, threshold=85)

        if licensee_name:
            naukar_text_combo = (naukar.get("text_en") or "") + "\n" + (naukar.get("text") or "")
            licensee_name_match = names_match(licensee_name, naukar_text_combo, threshold=70)
            if naukar_name_value:
                licensee_name_match = licensee_name_match or names_match(licensee_name, naukar_name_value, threshold=85)
    else:
        # If we couldn't identify Naukar Nama, best-effort KPI presence check in all texts
        if kpi_name:
            all_text = "\n".join([(d.get("text_en") or "") + "\n" + (d.get("text") or "") for d in docs])
            kpi_in_naukar_nama = names_match(kpi_name, all_text, threshold=70)

    return {
        "naukar_nama_valid": naukar_nama_valid,
        "licensee_name_match": licensee_name_match,
        "kpi_name": kpi_name,
        "kpi_in_naukar_nama": kpi_in_naukar_nama,
        "kpi_pan": kpi_pan,
        "bank_details": bank_details,
        "naukar_name": naukar_name_value,
        "kpi_name_match_with_naukar": kpi_name_match_with_naukar,
    }


