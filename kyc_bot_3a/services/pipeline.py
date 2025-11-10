import os
import re
from typing import Dict, Any, List, Optional

from services.translate import Translator
from services.classify import classify_document
from services.extract import (
    extract_pan,
    extract_bank_details,
    extract_kpi_name_from_letter,
    extract_licensee_name,
    extract_date_candidates,
    extract_naukar_name,
    extract_naukar_employees_en,
    extract_licensee_from_naukar_en,
    extract_validity_range_en,
    extract_pan_holder_name,
)
from services.validate import (
    is_in_current_financial_year,
    names_match,
    is_today_within_range,
    person_names_equivalent,
)
from utils.io_utils import write_json, write_text, ensure_dir


_OUTPUT_BASE = os.path.join(os.getcwd(), "output")
OUTPUT_DIR = os.getenv("OUTPUT_PROCESSED_DIR") or os.path.join(_OUTPUT_BASE, "processed")
LOGS_DIR = os.getenv("OUTPUT_LOGS_DIR") or os.path.join(_OUTPUT_BASE, "logs")


def process_document_bytes(
    filename: str,
    data: bytes,
    ocr_client: Any,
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
        holder = extract_pan_holder_name(text) or extract_pan_holder_name(translated)
        if holder:
            extracted["pan_holder_name"] = holder
    elif doc_type == "cancelled_cheque":
        extracted["bank_details"] = extract_bank_details(translated + "\n" + text)
    elif doc_type == "kpi_letter":
        # Prefer original text for structured table heuristics; fall back to translated
        extracted["kpi_name"] = extract_kpi_name_from_letter(text) or extract_kpi_name_from_letter(translated)
    elif doc_type == "excise_licence":
        extracted["licensee_name"] = extract_licensee_name(translated) or extract_licensee_name(text)
    elif doc_type == "naukar_nama":
        date_cands = extract_date_candidates(translated) or extract_date_candidates(text)
        extracted["date_candidates"] = date_cands
        # Validity range from translated English text
        validity = extract_validity_range_en(translated)
        if validity:
            extracted["validity_range"] = validity
        naukar_name = extract_naukar_name(translated) or extract_naukar_name(text)
        if naukar_name:
            extracted["naukar_name"] = naukar_name
        # Extract list of employees from English translation
        employees = extract_naukar_employees_en(translated)
        if employees:
            extracted["employees"] = employees
        # Try licensee name from header area
        lic = extract_licensee_from_naukar_en(translated)
        if lic:
            extracted["licensee_name"] = lic
    else:
        # Opportunistic extraction: try to detect naukar name/date on unknown docs as fallback
        maybe_naukar = extract_naukar_name(translated) or extract_naukar_name(text)
        if maybe_naukar:
            extracted["naukar_name"] = maybe_naukar
            extracted["date_candidates"] = extract_date_candidates(translated) or extract_date_candidates(text)
            # Upgrade type if unknown
            if doc_type == "unknown":
                doc_type = "naukar_nama"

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


def aggregate_results(
    docs: List[Dict[str, Any]],
    provided_kpi_name: Optional[str] = None,
    provided_licensee_name: Optional[str] = None,
    match_threshold: int = 70,
) -> Dict[str, Any]:
    # Build a map by doc type
    by_type: Dict[str, Dict[str, Any]] = {}
    for d in docs:
        t = d.get("doc_type") or "unknown"
        if t not in by_type:
            by_type[t] = d

    naukar = by_type.get("naukar_nama")
    kpi_letter = by_type.get("kpi_letter")
    # Collect all PAN docs to choose KPI PAN by matching holder name to KPI name
    pan_docs = [d for d in docs if (d.get("doc_type") or "") == "pan_card"]
    cheque = by_type.get("cancelled_cheque")
    licence = by_type.get("excise_licence")

    # KPI name (prefer explicit table header across all docs)
    def find_kpi_name_in_text_block(text_block: str) -> Optional[str]:
        lines = [ln.strip() for ln in (text_block or "").splitlines() if ln.strip()]
        for idx, ln in enumerate(lines):
            if re.search(r"\bNAME\s+OF\s+KPI\b", ln, re.IGNORECASE):
                # Try a combined window to catch PAN split across lines
                window = " ".join(lines[idx + 1 : min(idx + 12, len(lines))])
                mwin = re.search(r"\b([A-Z]{5})\s*([0-9]{4})\s*([A-Z])\b", window)
                if mwin:
                    left = window[: mwin.start()]
                    left = re.sub(r"[^A-Za-z .]", " ", left).strip()
                    toks = [t for t in left.split() if t]
                    if toks:
                        banned = {"S","NO","NAME","OF","KPI","PAN","A","C","IFS","CODE","BANK"}
                        name_tokens = [t for t in toks if re.fullmatch(r"[A-Za-z.]+", t) and t.upper() not in banned]
                        if name_tokens:
                            pick = " ".join(name_tokens[-4:])
                            return re.sub(r"\s{2,}", " ", pick).title()
                # Fallback: 5-letter token followed by 4digits+letter token later
                toks = [t for t in re.findall(r"[A-Za-z0-9]+", window)]
                for i, tok in enumerate(toks):
                    if re.fullmatch(r"[A-Z]{5}", tok):
                        for j in range(i + 1, min(i + 8, len(toks))):
                            if re.fullmatch(r"\d{4}[A-Z]", toks[j]):
                                ipos = window.find(tok)
                                left = window[:ipos]
                                left = re.sub(r"[^A-Za-z .]", " ", left).strip()
                                banned = {"S","NO","NAME","OF","KPI","PAN","A","C","IFS","CODE","BANK"}
                                ntoks = [t for t in left.split() if re.fullmatch(r"[A-Za-z.]+", t) and t.upper() not in banned]
                                if ntoks:
                                    pick = " ".join(ntoks[-4:])
                                    return re.sub(r"\s{2,}", " ", pick).title()
                for j in range(idx + 1, min(idx + 12, len(lines))):
                    cand = lines[j]
                    # If line contains PAN, take the left-side as KPI name (support loose PAN too)
                    m_pan = re.search(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b", cand) or re.search(r"\b([A-Z]{5})\s*([0-9]{4})\s*([A-Z])\b", cand)
                    if m_pan:
                        left = cand[: m_pan.start()]
                        left = re.sub(r"[^A-Za-z .]", " ", left).strip()
                        toks = [t for t in left.split() if t]
                        if toks:
                            name_tokens = [t for t in toks if re.fullmatch(r"[A-Za-z.]+", t)]
                            if name_tokens:
                                pick = " ".join(name_tokens[-4:])
                                return re.sub(r"\s{2,}", " ", pick).title()
                    if re.search(r"\b(PAN|A/C|AC\s*NO|IFSC|IFS\s*CODE|CODE|BANK\s*NAME|BANK)\b", cand, re.IGNORECASE):
                        continue
                    cand_clean = re.sub(r"[^A-Za-z .]", " ", cand).strip()
                    toks = [t for t in cand_clean.split() if t]
                    if 1 <= len(toks) <= 4 and any(t[0].isupper() for t in toks):
                        return cand_clean.title()
        return None

    kpi_name: Optional[str] = provided_kpi_name or None
    # Prefer extracted KPI name from classified KPI letter first
    if not kpi_name and kpi_letter:
        kpi_name = (kpi_letter.get("extracted") or {}).get("kpi_name")
    # Fallback: scan all docs for NAME OF KPI window
    if not kpi_name:
        for d in docs:
            name = find_kpi_name_in_text_block((d.get("text_en") or "")) or find_kpi_name_in_text_block((d.get("text") or ""))
            if name and not re.search(r"\b(KPI\s*A\s*/?\s*C\s*NO|KPI\s*PAN\s*NO|IFS\s*CODE|BANK\s*NAME?)\b", name, re.IGNORECASE):
                kpi_name = name
                break
    if not kpi_name:
        for d in docs:
            t_en = d.get("text_en") or ""
            t = d.get("text") or ""
            kpi_name = extract_kpi_name_from_letter(t_en) or extract_kpi_name_from_letter(t)
            if kpi_name:
                break

    # KPI PAN (prefer classified PAN, else scan all docs)
    kpi_pan = None
    kpi_pan_name = None
    if kpi_name and pan_docs:
        for pd in pan_docs:
            extp = (pd.get("extracted") or {})
            holder = (extp.get("pan_holder_name") or "").strip()
            if holder and (names_match(kpi_name, holder, threshold=70) or person_names_equivalent(kpi_name, holder)):
                kpi_pan = extp.get("pan")
                kpi_pan_name = holder
                break
    if not kpi_pan:
        # fallback to first available explicit PAN from any PAN doc
        for pd in pan_docs:
            pan = (pd.get("extracted") or {}).get("pan")
            if pan:
                kpi_pan = pan
                kpi_pan_name = (pd.get("extracted") or {}).get("pan_holder_name")
                break
    if not kpi_pan:
        # last resort: scan all text blocks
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
    licensee_name = provided_licensee_name or None
    if licence:
        licensee_name = licensee_name or (licence.get("extracted") or {}).get("licensee_name")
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
        extracted_naukar = (naukar.get("extracted") or {})
        date_cands = extracted_naukar.get("date_candidates") or []
        picked_date = date_cands[-1] if date_cands else None
        # Prefer end date from validity range when present
        validity = extracted_naukar.get("validity_range") or {}
        start_date = validity.get("start")
        end_date = validity.get("end") or picked_date
        # If we have both start and end, prefer explicit range check; else fallback to FY check
        if start_date and end_date:
            naukar_nama_valid = is_today_within_range(start_date, end_date)
        else:
            naukar_nama_valid = is_in_current_financial_year(end_date)
        naukar_name_value = extracted_naukar.get("naukar_name")
        naukar_employees = extracted_naukar.get("employees") or []
        if not naukar_name_value and naukar_employees:
            # Prefer the first enumerated employee entry as the naukar name when explicit label is missing
            naukar_name_value = naukar_employees[0]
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
            kpi_in_naukar_nama = names_match(kpi_name, naukar_text_combo, threshold=match_threshold)
            # Also check explicit employees list if present
            if naukar_employees:
                kpi_in_naukar_nama = kpi_in_naukar_nama or any(
                    names_match(kpi_name, emp, threshold=max(70, match_threshold)) for emp in naukar_employees
                )
            if naukar_name_value:
                kpi_name_match_with_naukar = names_match(kpi_name, naukar_name_value, threshold=max(70, match_threshold))

        if licensee_name:
            naukar_text_combo = (naukar.get("text_en") or "") + "\n" + (naukar.get("text") or "")
            licensee_name_match = names_match(licensee_name, naukar_text_combo, threshold=match_threshold)
            if naukar_name_value:
                # Direct comparison to a single person's name
                licensee_name_match = (
                    licensee_name_match
                    or names_match(licensee_name, naukar_name_value, threshold=max(70, match_threshold))
                    or person_names_equivalent(licensee_name, naukar_name_value)
                )
            # Also check explicit licensee name extracted from header
            lic2 = extracted_naukar.get("licensee_name")
            if lic2:
                licensee_name_match = (
                    licensee_name_match
                    or names_match(licensee_name, lic2, threshold=max(70, match_threshold))
                    or person_names_equivalent(licensee_name, lic2)
                )
    else:
        # If we couldn't identify Naukar Nama, best-effort KPI presence check in all texts
        if kpi_name:
            all_text = "\n".join([(d.get("text_en") or "") + "\n" + (d.get("text") or "") for d in docs])
            kpi_in_naukar_nama = names_match(kpi_name, all_text, threshold=match_threshold)

    return {
        "naukar_nama_valid": naukar_nama_valid,
        "licensee_name_match": licensee_name_match,
        "kpi_name": kpi_name,
        "kpi_in_naukar_nama": kpi_in_naukar_nama,
        "kpi_pan": kpi_pan,
        "kpi_pan_name": kpi_pan_name,
        "bank_details": bank_details,
        "naukar_name": naukar_name_value,
        "kpi_name_match_with_naukar": kpi_name_match_with_naukar,
        # Surface validity range in summary for export sheets
        "validity_range": validity if naukar else None,
    }


