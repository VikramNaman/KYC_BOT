import os
import sys
import json
import time
import re
from typing import Dict, List, Optional, Tuple

import requests
from io import BytesIO
import numpy as np
try:
    import cv2  # type: ignore
except Exception:
    cv2 = None  # optional
try:
    from skimage.metrics import structural_similarity as skimage_ssim  # type: ignore
except Exception:
    skimage_ssim = None
try:
    import torch  # type: ignore
    from facenet_pytorch import InceptionResnetV1  # type: ignore
except Exception:
    torch = None
    InceptionResnetV1 = None


ROOT_DIR = "/Users/namanvikram/Downloads/kyc_bot_3c"
BACKUP_DIR = os.path.join(ROOT_DIR, "3c.Owner & KPI", "_backup_originals")
CLEAN_TEXT_DIR = os.path.join(ROOT_DIR, "services", "ocr_text")
OUTPUT_MD = os.path.join(ROOT_DIR, "services", "output.md")
OUTPUT_XLSX = os.path.join(ROOT_DIR, "services", "output.xlsx")
EXTRACTED_JSON = os.path.join(ROOT_DIR, "services", "extracted.json")
CACHE_JSON = os.path.join(ROOT_DIR, "services", "ocr_cache.json")


def list_candidate_pages() -> List[Tuple[int, str]]:
    # Collect all candidates from root and backup, prefer backup originals (higher quality) with compression if needed
    candidates: Dict[int, List[Tuple[str, int, int]]] = {}

    def add_candidate(num: int, path: str, priority: int) -> None:
        try:
            size = os.path.getsize(path)
        except OSError:
            return
        # priority: higher means more preferred; use 2 for backup originals, 1 for root compressed variants
        candidates.setdefault(num, []).append((path, size, priority))

    # From root (compressed variants)
    for entry in sorted(os.listdir(ROOT_DIR)):
        if not entry.lower().endswith(".png"):
            continue
        m = re.search(r"page_(\d{3})", entry)
        if m:
            num = int(m.group(1))
            add_candidate(num, os.path.join(ROOT_DIR, entry), 1)

    # From originals directory
    for i in range(1, 18):
        path = os.path.join(BACKUP_DIR, f"page_{i:03d}.png")
        if os.path.isfile(path):
            add_candidate(i, path, 2)

    # For each page, prefer file size <= 1024KB; else smallest overall
    selected: List[Tuple[int, str]] = []
    for num in sorted(candidates.keys()):
        files = sorted(candidates[num], key=lambda x: (-x[2], x[1]))
        # Choose top by priority, not strictly by size (we'll compress if needed)
        if files:
            selected.append((num, files[0][0]))
    return selected


def load_cache() -> Dict[str, Dict]:
    if os.path.isfile(CACHE_JSON):
        try:
            with open(CACHE_JSON, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_cache(cache: Dict[str, Dict]) -> None:
    tmp = CACHE_JSON + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CACHE_JSON)


def _compress_image_if_needed(image_path: str, target_max_bytes: int = 1024 * 1024) -> Tuple[str, Optional[bytes]]:
    """Return (filename, filebytes or None).
    If the file is > target_max_bytes and Pillow is available, compress to JPEG in-memory.
    If compression not needed or Pillow unavailable, returns (basename, None) to use original file.
    """
    try:
        size = os.path.getsize(image_path)
    except OSError:
        return os.path.basename(image_path), None
    if size <= target_max_bytes:
        return os.path.basename(image_path), None
    try:
        from PIL import Image  # type: ignore
    except Exception:
        return os.path.basename(image_path), None

    try:
        with Image.open(image_path) as im:
            # Convert to RGB for JPEG
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            # Resize if huge (limit max dimension to 2000px then 1500px)
            for max_dim in (2000, 1500):
                w, h = im.size
                if max(w, h) > max_dim:
                    scale = max_dim / float(max(w, h))
                    im = im.resize((int(w * scale), int(h * scale)))
            # Try multiple qualities to fit under size
            for quality in (85, 75, 65, 55, 45, 35):
                bio = BytesIO()
                im.save(bio, format="JPEG", quality=quality, optimize=True)
                data = bio.getvalue()
                if len(data) <= target_max_bytes:
                    return os.path.splitext(os.path.basename(image_path))[0] + ".jpg", data
            # Last resort: accept smallest produced
            return os.path.splitext(os.path.basename(image_path))[0] + ".jpg", data
    except Exception:
        return os.path.basename(image_path), None


def _preprocess_image(image_path: str, max_dim: int = 2000) -> Optional[bytes]:
    try:
        from PIL import Image, ImageOps, ImageEnhance, ImageFilter  # type: ignore
    except Exception:
        return None
    try:
        with Image.open(image_path) as im:
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            # Resize if huge
            w, h = im.size
            if max(w, h) > max_dim:
                scale = max_dim / float(max(w, h))
                im = im.resize((int(w * scale), int(h * scale)))
            # Convert to grayscale
            im = im.convert("L")
            # Auto-contrast and enhance
            im = ImageOps.autocontrast(im)
            im = ImageEnhance.Contrast(im).enhance(1.6)
            im = ImageFilter.UnsharpMask(radius=1, percent=150)
            # Encode to JPEG
            for quality in (90, 80, 70, 60):
                bio = BytesIO()
                im.save(bio, format="JPEG", quality=quality, optimize=True)
                data = bio.getvalue()
                if len(data) <= 1024 * 1024:
                    return data
            return data
    except Exception:
        return None


def ocr_file(api_key: str, image_path: str, retries: int = 3, backoff: float = 2.0, is_table: bool = True, engine: int = 2, preprocess: bool = False) -> Optional[Dict]:
    url = "https://api.ocr.space/parse/image"
    for attempt in range(retries):
        pre_bytes = _preprocess_image(image_path) if preprocess else None
        compressed_name, compressed_bytes = (os.path.basename(image_path), pre_bytes) if pre_bytes is not None else _compress_image_if_needed(image_path)
        if compressed_bytes is None:
            with open(image_path, "rb") as f:
                file_tuple = (os.path.basename(image_path), f)
                files = {"file": file_tuple}
                data = {
                    "apikey": api_key,
                    "language": "eng",
                    "OCREngine": engine,
                    "isTable": is_table,
                    "scale": True,
                    "detectOrientation": True,
                }
                resp = requests.post(url, files=files, data=data, timeout=120)
        else:
            files = {"file": (compressed_name, compressed_bytes)}
            data = {
                "apikey": api_key,
                "language": "eng",
                "OCREngine": engine,
                "isTable": is_table,
                "scale": True,
                "detectOrientation": True,
            }
            resp = requests.post(url, files=files, data=data, timeout=120)
        if resp.status_code == 200:
            try:
                js = resp.json()
                return js
            except Exception:
                pass
        time.sleep(backoff * (attempt + 1))
    return None


def _crop_rel(img: np.ndarray, x0: float, y0: float, x1: float, y1: float) -> np.ndarray:
    h, w = img.shape[:2]
    a = max(0, int(x0 * w)); b = max(0, int(y0 * h)); c = min(w, int(x1 * w)); d = min(h, int(y1 * h))
    if c <= a or d <= b:
        return img
    return img[b:d, a:c]


def _preprocess_signature(image: np.ndarray) -> Optional[np.ndarray]:
    if image is None:
        return None
    if len(image.shape) == 3:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if cv2 is not None else np.mean(image, axis=2).astype(np.uint8)
    else:
        gray = image
    if cv2 is not None:
        blur = cv2.GaussianBlur(gray, (5, 5), 0)
        thr = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 15)
        contours, _ = cv2.findContours(thr, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return None
        x, y, w, h = cv2.boundingRect(max(contours, key=cv2.contourArea))
        sig = gray[y:y + h, x:x + w]
        sig = cv2.resize(sig, (160, 160))
        sig = cv2.cvtColor(sig, cv2.COLOR_GRAY2RGB)
        return sig
    # Fallback without cv2
    small = (gray > (np.mean(gray) + 0.5 * np.std(gray))).astype(np.uint8) * 255
    ys, xs = np.where(small > 0)
    if ys.size == 0:
        return None
    y0, y1 = ys.min(), ys.max()
    x0, x1 = xs.min(), xs.max()
    sig = gray[y0:y1 + 1, x0:x1 + 1]
    sig = np.stack([sig, sig, sig], axis=2)
    return sig


_face_model = None


def _get_face_model():
    global _face_model
    if _face_model is None and InceptionResnetV1 is not None and torch is not None:
        _face_model = InceptionResnetV1(pretrained='vggface2').eval()
    return _face_model


def _embedding(image: np.ndarray) -> Optional[np.ndarray]:
    model = _get_face_model()
    if model is None or torch is None:
        return None
    tensor = torch.tensor(image.transpose(2, 0, 1)).unsqueeze(0).float() / 255.0
    with torch.no_grad():
        emb = model(tensor)
    return emb.cpu().numpy().flatten()


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    if a is None or b is None:
        return 0.0
    denom = (np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0:
        return 0.0
    return float(np.dot(a, b) / denom)


def compare_signatures(pan_path: str, kpi_path: str) -> Tuple[float, str]:
    if cv2 is None:
        return 0.0, "Signature compare skipped (cv2 not available)"
    pan = cv2.imread(pan_path)
    kpi = cv2.imread(kpi_path)
    if pan is None or kpi is None:
        return 0.0, "Error: Could not read one or both images"
    # Candidate AOIs (relative) - heuristic
    pan_candidates = [
        (0.55, 0.60, 0.98, 0.96),
        (0.45, 0.60, 0.95, 0.98),
    ]
    kpi_candidates = [
        (0.55, 0.55, 0.98, 0.90),
        (0.50, 0.50, 0.95, 0.95),
    ]
    best_sim = 0.0
    best_status = "Mismatch / Low Confidence"
    for pc in pan_candidates:
        pan_crop = _crop_rel(pan, *pc)
        pan_sig = _preprocess_signature(pan_crop)
        if pan_sig is None:
            continue
        for kc in kpi_candidates:
            kpi_crop = _crop_rel(kpi, *kc)
            kpi_sig = _preprocess_signature(kpi_crop)
            if kpi_sig is None:
                continue
            emb1 = _embedding(pan_sig)
            emb2 = _embedding(kpi_sig)
            cos = _cosine(emb1, emb2) if emb1 is not None and emb2 is not None else 0.0
            # SSIM fallback
            ssim_val = 0.0
            if skimage_ssim is not None:
                s1 = cv2.cvtColor(pan_sig, cv2.COLOR_RGB2GRAY)
                s2 = cv2.cvtColor(kpi_sig, cv2.COLOR_RGB2GRAY)
                ssim_val = float(skimage_ssim(s1, s2))
            # Decide status per thresholds
            if cos >= 0.75 or ssim_val >= 0.70:
                status = "Strong Match"
                sim_score = max(cos, ssim_val)
            elif cos >= 0.65 or ssim_val >= 0.60:
                status = "Probable Match"
                sim_score = max(cos, ssim_val)
            else:
                status = "Mismatch / Low Confidence"
                sim_score = max(cos, ssim_val)
            if sim_score > best_sim:
                best_sim = sim_score
                best_status = status
    return round(best_sim, 3), best_status
def extract_text_from_result(result: Dict) -> str:
    try:
        parsed = result.get("ParsedResults", [])
        if not parsed:
            return ""
        # Concatenate all parsed text blocks
        texts = []
        for pr in parsed:
            t = pr.get("ParsedText") or ""
            texts.append(t)
        return "\n".join(texts)
    except Exception:
        return ""


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def find_pan_candidates(text: str) -> List[str]:
    # PAN format: 5 letters + 4 digits + 1 letter
    return sorted(set(re.findall(r"\b([A-Z]{5}\d{4}[A-Z])\b", text)))


def contains_name(text: str, name_variants: List[str]) -> bool:
    t = text.upper()
    return any(v.upper() in t for v in name_variants)


def _normalize_letters(s: str) -> str:
    return re.sub(r"[^A-Z]", "", (s or "").upper())


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if la == 0:
        return lb
    if lb == 0:
        return la
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        cur = [i] + [0] * lb
        ca = a[i - 1]
        for j in range(1, lb + 1):
            cost = 0 if ca == b[j - 1] else 1
            cur[j] = min(cur[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost)
        prev = cur
    return prev[lb]


def fuzzy_contains_name(text: str, target: str, max_dist: int = 2) -> bool:
    T = _normalize_letters(text)
    t = _normalize_letters(target)
    if not T or not t:
        return False
    lt = len(t)
    for L in (lt - 1, lt, lt + 1):
        if L <= 0:
            continue
        for i in range(0, max(0, len(T) - L + 1)):
            chunk = T[i:i + L]
            if _levenshtein(chunk, t) <= max_dist:
                return True
    return False


def search_value(patterns: List[str], text: str) -> Optional[str]:
    for pat in patterns:
        m = re.search(pat, text, flags=re.I)
        if m:
            if m.groups():
                return norm(m.group(1))
            return norm(m.group(0))
    return None


def extract_tables(pages_text: Dict[int, str]) -> Tuple[str, str, Dict, List[Tuple[str, str, str]], List[Tuple[str, str, str]]]:
    # Defaults
    result_rows: List[Tuple[str, str, str]] = []

    def add_row(task: str, detail: str, res: str) -> None:
        result_rows.append((task, detail, res))

    # 1) Partner PAN matches: from page 001 (Excise licence) vs PAN cards 003/005
    p001 = pages_text.get(1, "")
    p004 = pages_text.get(4, "")  # Business PAN card (Hotel Nagarjuna)
    p003 = pages_text.get(3, "")
    p005 = pages_text.get(5, "")

    # Expected
    kavitha_name_variants = ["KAVITHA R", "KAVITHA R.", "R KAVITHA"]
    kavitha_pan_expected = "FCEPK3465C"
    ramesh_name_variants = ["RAMESH N", "N RAMESH", "RAMESH. N"]
    ramesh_pan_expected = "AIBPR1457R"

    # From license pages
    lic_has_kavitha = contains_name(p001, kavitha_name_variants)
    lic_has_ramesh = contains_name(p001, ramesh_name_variants)
    lic_pans = find_pan_candidates(p001)

    # From PAN cards pages
    p003_text = p003.upper()
    p005_text = p005.upper()
    p003_pans = find_pan_candidates(p003_text)
    p005_pans = find_pan_candidates(p005_text)

    # Determine matches
    kavitha_pan_on_pan = kavitha_pan_expected if kavitha_pan_expected in (p003_pans + p005_pans) else None
    ramesh_pan_on_pan = ramesh_pan_expected if ramesh_pan_expected in (p003_pans + p005_pans) else None
    kavitha_pan_on_license = kavitha_pan_expected if kavitha_pan_expected in lic_pans else None
    ramesh_pan_on_license = ramesh_pan_expected if ramesh_pan_expected in lic_pans else None

    kavitha_excise_pan_text = kavitha_pan_on_license or 'Not printed on Excise'
    ramesh_excise_pan_text = ramesh_pan_on_license or 'Not printed on Excise'
    kavitha_detail = f"Excise: name={'Y' if lic_has_kavitha else 'N'}, PAN={kavitha_excise_pan_text} vs PAN Card PAN={kavitha_pan_on_pan or 'N/A'}"
    ramesh_detail = f"Excise: name={'Y' if lic_has_ramesh else 'N'}, PAN={ramesh_excise_pan_text} vs PAN Card PAN={ramesh_pan_on_pan or 'N/A'}"

    kavitha_match = "Match" if (lic_has_kavitha and kavitha_pan_on_license and kavitha_pan_on_pan and kavitha_pan_on_license == kavitha_pan_on_pan == kavitha_pan_expected) else ("Mismatch (PAN not on Excise)" if lic_has_kavitha and not kavitha_pan_on_license else "Mismatch")
    ramesh_match = "Match" if (lic_has_ramesh and ramesh_pan_on_license and ramesh_pan_on_pan and ramesh_pan_on_license == ramesh_pan_on_pan == ramesh_pan_expected) else ("Mismatch (PAN not on Excise)" if lic_has_ramesh and not ramesh_pan_on_license else "Mismatch")

    # Partner PAN match rows are not part of the required tasks; skip adding them to the table

    # 1b) Business (Hotel Nagarjuna) PAN + Name match: Excise (page 1) vs Business PAN card (page 4)
    excise_pan = search_value([
        r"PAN\s*[:\-]\s*([A-Z]{5}\d{4}[A-Z])",
    ], p001) or "N/A - Not found in OCR"
    excise_name_present = contains_name(p001.upper(), ["HOTEL NAGARJUNA"]) 
    business_pan_card_pan = search_value([
        r"\b([A-Z]{5}\d{4}[A-Z])\b",
    ], p004) or "N/A - Not found in OCR"
    business_pan_card_name_present = contains_name(p004.upper(), ["HOTEL NAGARJUNA"]) 

    business_detail = (
        f"Excise: Name={'Y' if excise_name_present else 'N'}, PAN={excise_pan} vs PAN Card: Name={'Y' if business_pan_card_name_present else 'N'}, PAN={business_pan_card_pan}"
    )
    business_match = (
        "Match"
        if excise_name_present and business_pan_card_name_present and excise_pan != "N/A - Not found in OCR" and business_pan_card_pan != "N/A - Not found in OCR" and excise_pan.upper() == business_pan_card_pan.upper()
        else "Mismatch"
    )
    add_row("Business (Hotel Nagarjuna) PAN Match", business_detail, business_match)

    # 2) Outlet Operator VENUGOPAL N PAN match: declarations 007/008 vs PAN cards 006/014
    p007 = pages_text.get(7, "")
    p008 = pages_text.get(8, "")
    p006 = pages_text.get(6, "")
    p014 = pages_text.get(14, "")
    decl = (p007 + "\n" + p008).upper()
    venugopal_variants = ["VENUGOPAL N", "N VENUGOPAL", "VENUGOPAL N."]
    venugopal_pan_expected = "AJGPV5841F"
    decl_has_name = contains_name(decl, venugopal_variants) or fuzzy_contains_name(decl, "VENUGOPAL N") or fuzzy_contains_name(decl, "N VENUGOPAL")
    decl_pans = find_pan_candidates(decl)
    decl_has_pan = venugopal_pan_expected in decl_pans

    pans_ven_pages = find_pan_candidates((p006 + "\n" + p014).upper())
    pan_card_has_pan = venugopal_pan_expected in pans_ven_pages
    # Outlet Operator row not required in final output; computed but not added

    # 3) GST details (page 009)
    p009 = pages_text.get(9, "")
    gst_text = p009
    # Support labels without colon (tab separated) and with comma phrases
    legal_name = search_value([
        r"Legal\s*Name\s*[:\-]?\s*([A-Z0-9 ,.\-&'()/]+)",
        r"Name\s*of\s*Business\s*[:\-]?\s*([A-Z0-9 ,.\-&'()/]+)",
    ], gst_text) or "N/A - Not found in OCR"
    trade_name = search_value([
        r"Trade\s*Name(?:,?\s*if\s*any)?\s*[:\-]?\s*([A-Z0-9 ,.\-&'()/]+)",
    ], gst_text) or "N/A - Not found in OCR"
    gstin = search_value([
        r"\b(\d{2}[A-Z]{5}\d{4}[A-Z]\d[Zz]\d)\b",
        r"GSTIN\s*[:\-]\s*([0-9A-Z]{15})",
        r"GSTIN/UIN\s*[:\-]\s*([0-9A-Z]{15})",
    ], gst_text) or "N/A - Not found in OCR"
    business_pan_explicit = search_value([
        r"PAN\s*[:\-]\s*([A-Z]{5}\d{4}[A-Z])",
        r"Business PAN\s*[:\-]\s*([A-Z]{5}\d{4}[A-Z])",
    ], gst_text) or "N/A - Not found in OCR"
    # Derive Business PAN from GSTIN if explicit is missing but GSTIN available
    business_pan = business_pan_explicit
    business_pan_source = "explicit" if business_pan_explicit != "N/A - Not found in OCR" else "na"
    if business_pan == "N/A - Not found in OCR" and len(gstin) == 15:
        business_pan = gstin[2:12]
        business_pan_source = "derived_from_gstin"

    legal_vs_trade = "Match" if (legal_name != "N/A - Not found in OCR" and trade_name != "N/A - Not found in OCR" and norm(legal_name).upper() == norm(trade_name).upper()) else "Mismatch"
    pan_component_match = "Mismatch"
    gstin_detail = "N/A - Not found in OCR"
    if len(gstin) == 15 and business_pan != "N/A - Not found in OCR":
        mid = gstin[2:12]
        pan_component_match = "Match" if mid.upper() == business_pan.upper() else "Mismatch"
        gstin_detail = f"Business PAN ({business_pan}) [{business_pan_source}] in GSTIN {gstin} -> mid={mid}"
    else:
        gstin_detail = f"GSTIN={gstin}, Business PAN={business_pan}"

    add_row("GST Legal Name", legal_name, "N/A (Only value needed)")
    add_row("GST Trade Name", trade_name, "N/A (Only value needed)")
    add_row("GST Legal vs. Trade Name Match", f"{legal_name} vs {trade_name}", legal_vs_trade)

    # 4) Naukar Nama (page 013)
    p013 = pages_text.get(13, "")
    naukar_text = p013
    # Validity check for 2024-2025
    valid_yr = False
    valid_period = search_value([
        r"(2024\s*[-/\u2013]\s*2025)",
        r"(2024-25)",
        r"(\bFY\s*2024-25\b)",
    ], naukar_text)
    if valid_period:
        valid_yr = True
    # Licensee mention (use OCR text and Google Vision fallback if available)
    licensee_present = contains_name(naukar_text, ["HOTEL NAGARJUNA", "NAGARJUNA", "KAVITHA", "RAMESH"])  # partner name acceptable
    try:
        g_en_path = os.path.join(CLEAN_TEXT_DIR, "unknown_page_013_google_en.txt")
        if os.path.isfile(g_en_path):
            with open(g_en_path, "r", encoding="utf-8") as gf:
                g_text = gf.read()
            if contains_name(g_text, ["HOTEL NAGARJUNA", "NAGARJUNA"]):
                licensee_present = True
    except Exception:
        pass

    add_row("Naukar Nama (Staff List) Validity", valid_period or "N/A - Not found in OCR", "Valid" if valid_yr else "Invalid")
    add_row("Naukar Nama Licensee Mention", "Header mentions HOTEL NAGARJUNA or partner", "Match" if licensee_present else "Mismatch")

    # 5) KPI personnel details (Page 012 KPI letter, Page 010 cheque Venugopal, Page 016 cheque Mukesh)
    p012 = pages_text.get(12, "")
    p010 = pages_text.get(10, "")
    p016 = pages_text.get(16, "")
    kpi_text = p012
    # Names
    kpi_names = []
    if contains_name(kpi_text, ["N. VENUGOPAL", "N VENUGOPAL", "VENUGOPAL N"]):
        kpi_names.append("N. Venugopal")
    if contains_name(kpi_text, ["MUKESH"]):
        kpi_names.append("Mukesh")

    # PANs for KPI personnel from pages 014,015 and also in letter (012)
    pan_text_kpi = (pages_text.get(12, "") + "\n" + pages_text.get(14, "") + "\n" + pages_text.get(15, "")).upper()
    all_pans = find_pan_candidates(pan_text_kpi)

    # Attempt assign by context
    ven_pan = None
    mukesh_pan = None
    if "AJGPV5841F" in all_pans:
        ven_pan = "AJGPV5841F"
    # any other PAN for Mukesh among remaining candidates (exclude firm PAN AABFH1301E and partners)
    for cand in all_pans:
        if cand in {"AJGPV5841F", "AABFH1301E", "FCEPK3465C", "AIBPR1457R"}:
            continue
        # heuristic: if word 'MUKESH' co-occurs on 015
        if "MUKESH" in pages_text.get(15, "").upper():
            mukesh_pan = cand
            break
    def normalize_digits(s: str) -> str:
        return re.sub(r"\D", "", s or "")

    def find_account(text: str) -> Optional[str]:
        # allow spaces in digits; return the longest 8-18 digit sequence
        candidates = re.findall(r"(\d[\d\s]{6,20}\d)", text)
        candidates = [normalize_digits(c) for c in candidates]
        candidates = [c for c in candidates if 8 <= len(c) <= 18]
        return max(candidates, key=len) if candidates else None

    def find_accounts(text: str) -> List[str]:
        candidates = re.findall(r"(\d[\d\s]{6,20}\d)", text)
        candidates = [normalize_digits(c) for c in candidates]
        uniques: List[str] = []
        for c in candidates:
            if 8 <= len(c) <= 18 and c not in uniques:
                uniques.append(c)
        return uniques

    def find_ifsc(text: str) -> Optional[str]:
        # Match IFSC or IFS CODE with tolerant pattern (OCR errors like SBN0061689)
        val = search_value([
            r"IFSC\s*CODE\s*[:\-]?\s*([A-Z0-9]{6,12})",
            r"IFSC\s*[:\-]?\s*([A-Z0-9]{6,12})",
            r"IFS\s*CODE\s*[:\-]?\s*([A-Z0-9]{6,12})",
        ], text)
        return val

    def find_ifscs(text: str) -> List[str]:
        results: List[str] = []
        for pat in [
            r"IFSC\s*CODE\s*[:\-]?\s*([A-Z0-9]{6,12})",
            r"IFSC\s*[:\-]?\s*([A-Z0-9]{6,12})",
            r"IFS\s*CODE\s*[:\-]?\s*([A-Z0-9]{6,12})",
        ]:
            for m in re.finditer(pat, text, flags=re.I):
                results.append(norm(m.group(1)))
        # Also capture free-floating tokens that look like IFSC codes
        for token in re.findall(r"\b[A-Z]{3,5}[0-9O][A-Z0-9]{5,7}\b", text):
            if token not in results:
                results.append(token)
        return results

    def normalize_ifsc(token: str) -> str:
        if not token:
            return token
        t = token.upper()
        # visual lookalikes
        t = t.replace('O', '0')
        # common bank code fixes
        if t.startswith('SBN'):
            t = 'SBIN' + t[3:]
        # ensure 5th char is 0 per IFSC format
        if len(t) >= 5:
            t = t[:4] + '0' + t[5:]
        return t

    def find_bank_branch(text: str) -> Optional[str]:
        bname = search_value([r"BANK\s*[:\-]\s*([A-Z0-9 ,.\-&'()/]+)"], text)
        branch = search_value([r"BRANCH\s*[:\-]\s*([A-Z0-9 ,.\-&'()/]+)"], text)
        if bname and branch:
            return f"{bname} - {branch}"
        return branch or bname

    # Venugopal details from KPI letter (priority) and page 010 cheque (for bank/branch)
    ven_accounts = find_accounts(p012)
    ven_acc = None
    for a in ven_accounts:
        if len(a) >= 12:
            ven_acc = a
            break
    ven_acc = ven_acc or (find_account(p010) or "N/A - Not found in OCR")
    ifsc_candidates = find_ifscs(p012) + find_ifscs(p010)
    ven_ifsc = None
    for code in ifsc_candidates:
        c = normalize_ifsc(code)
        if "PKGB" in c:
            ven_ifsc = c
            break
    ven_ifsc = ven_ifsc or (normalize_ifsc(find_ifsc(p012 + "\n" + p010) or "") or "N/A - Not found in OCR")
    ven_bank_branch = find_bank_branch(p010) or find_bank_branch(p012) or "N/A - Not found in OCR"
    ven_account_name = search_value([
        r"PAY\s*[:\-]\s*([A-Z0-9 ,.\-&'()/]+)",
        r"NAME\s*[:\-]\s*([A-Z0-9 ,.\-&'()/]+)",
    ], p010) or "N/A - Not found in OCR"

    # Mukesh details from KPI letter and page 016 cheque
    muk_accounts = [a for a in find_accounts(p012) if a != ven_acc]
    # Prefer 11-16 digit sequences over 10-digit (avoid contact numbers)
    muk_pref = [a for a in muk_accounts if 11 <= len(a) <= 16]
    muk_acc = (muk_pref[0] if muk_pref else (muk_accounts[0] if muk_accounts else None))
    muk_acc = muk_acc or (find_account(p016) or "N/A - Not found in OCR")
    ifsc_candidates_muk = [c for c in find_ifscs(p012) if c != ven_ifsc] + find_ifscs(p016)
    muk_ifsc = None
    for code in ifsc_candidates_muk:
        c = normalize_ifsc(code)
        if c.startswith('SBIN'):
            muk_ifsc = c
            break
    muk_ifsc = muk_ifsc or (normalize_ifsc(find_ifsc(p012 + "\n" + p016) or "") or "N/A - Not found in OCR")
    muk_bank_branch = find_bank_branch(p016) or find_bank_branch(p012) or "N/A - Not found in OCR"
    muk_account_name = search_value([
        r"PAY\s*[:\-]\s*([A-Z0-9 ,.\-&'()/]+)",
        r"NAME\s*[:\-]\s*([A-Z0-9 ,.\-&'()/]+)",
    ], p016) or "N/A - Not found in OCR"

    # Presence in Naukar Nama
    naukar_up = naukar_text.upper()
    ven_present = contains_name(naukar_up, ["VENUGOPAL", "N VENUGOPAL", "VENUGOPAL N"]) or fuzzy_contains_name(naukar_up, "VENUGOPAL")
    mukesh_present = contains_name(naukar_up, ["MUKESH"]) or fuzzy_contains_name(naukar_up, "MUKESH")
    # If Mukesh not found in our OCR, fallback to Google Vision translation output if available
    if not mukesh_present:
        try:
            g_en_path = os.path.join(CLEAN_TEXT_DIR, "unknown_page_013_google_en.txt")
            if os.path.isfile(g_en_path):
                with open(g_en_path, "r", encoding="utf-8") as gf:
                    g_text = gf.read().upper()
                if "MUKESH" in g_text or fuzzy_contains_name(g_text, "MUKESH"):
                    mukesh_present = True
        except Exception:
            pass

    # Build Table 1 markdown
    table1_lines = []
    table1_lines.append("| Verification Task | Extracted Value / Detail | Result (Match/Mismatch/Valid/Invalid) |")
    table1_lines.append("|---|---|---|")
    for task, detail, res in result_rows:
        table1_lines.append(f"| {task} | {detail} | {res} |")

    # Build Table 2 markdown
    table2_lines = []
    table2_lines.append("| KPI Name | PAN Number | Account Name | Account No. | IFSC Code | Bank/Branch | Naukar Nama Status |")
    table2_lines.append("|---|---|---|---|---|---|---|")
    # Row for N. Venugopal
    ven_row_detail = (f"PAN={ven_pan or 'N/A - Not found in OCR'}; Account={ven_acc}; IFSC={ven_ifsc}; Bank/Branch={ven_bank_branch}")
    table2_lines.append(
        f"| N. Venugopal | {ven_pan or 'N/A - Not found in OCR'} | {ven_account_name} | {ven_acc} | {ven_ifsc} | {ven_bank_branch} | {'Present' if ven_present else 'Absent'} |"
    )
    # Row for Mukesh
    muk_row_detail = (f"PAN={mukesh_pan or 'N/A - Not found in OCR'}; Account={muk_acc}; IFSC={muk_ifsc}; Bank/Branch={muk_bank_branch}")
    table2_lines.append(
        f"| Mukesh | {mukesh_pan or 'N/A - Not found in OCR'} | {muk_account_name} | {muk_acc} | {muk_ifsc} | {muk_bank_branch} | {'Present' if mukesh_present else 'Absent'} |"
    )

    extracted: Dict = {
        "partners": {
            "kavitha": {
                "name_on_excise": lic_has_kavitha,
                "pan_on_excise": kavitha_pan_on_license,
                "pan_on_pan_card": kavitha_pan_on_pan,
            },
            "ramesh": {
                "name_on_excise": lic_has_ramesh,
                "pan_on_excise": ramesh_pan_on_license,
                "pan_on_pan_card": ramesh_pan_on_pan,
            },
        },
        "operator": {
            "venugopal": {
                "name_on_declarations": decl_has_name,
                "pan_on_declarations": decl_has_pan,
                "pan_on_pan_card": pan_card_has_pan,
            }
        },
        "gst": {
            "legal_name": legal_name,
            "trade_name": trade_name,
            "gstin": gstin,
            "business_pan": business_pan,
            "business_pan_source": business_pan_source,
            "legal_vs_trade_match": legal_vs_trade == "Match",
            "pan_component_match": pan_component_match == "Match",
        },
        "naukar_nama": {
            "valid_period_text": valid_period,
            "valid_for_2024_2025": valid_yr,
            "licensee_or_partner_mentioned": licensee_present,
        },
        "kpi": {
            "names_from_letter": kpi_names,
            "venugopal": {
                "pan": ven_pan,
                "account_no": ven_acc,
                "ifsc": ven_ifsc,
                "bank_branch": ven_bank_branch,
                "account_name": ven_account_name,
                "present_in_naukar": ven_present,
            },
            "mukesh": {
                "pan": mukesh_pan,
                "account_no": muk_acc,
                "ifsc": muk_ifsc,
                "bank_branch": muk_bank_branch,
                "account_name": muk_account_name,
                "present_in_naukar": mukesh_present,
            },
        },
        "signatures": {},
    }

    # Signature comparison (KPI letter vs PAN - Venugopal)
    pan_img = os.path.join(ROOT_DIR, "page_006 (1).png")
    kpi_img = os.path.join(ROOT_DIR, "page_012-min (1).png")
    if os.path.isfile(pan_img) and os.path.isfile(kpi_img):
        sim, status = compare_signatures(pan_img, kpi_img)
        extracted["signatures"]["kpi_vs_pan"] = {"similarity": sim, "status": status}

    # Prepare rows for XLSX
    table1_rows_for_xlsx = list(result_rows)
    table2_rows_for_xlsx: List[Tuple[str, str, str]] = [
        ("N. Venugopal", ven_row_detail, "Present" if ven_present else "Absent"),
        ("Mukesh", muk_row_detail, "Present" if mukesh_present else "Absent"),
    ]

    return "\n".join(table1_lines), "\n".join(table2_lines), extracted, table1_rows_for_xlsx, table2_rows_for_xlsx


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python services/ocr_analyze.py <OCR_SPACE_API_KEY>")
        sys.exit(1)
    api_key = sys.argv[1]

    pages = list_candidate_pages()
    if not pages:
        print("No images found.")
        sys.exit(1)

    cache = load_cache()
    pages_text: Dict[int, str] = {}
    for num, path in pages:
        key = str(num)
        cached = cache.get(key)
        should_use_cache = False
        if cached:
            raw = cached.get("raw", "")
            is_error = cached.get("IsErroredOnProcessing", False) is True
            if raw and not is_error:
                should_use_cache = True
        if should_use_cache:
            text = cached.get("raw", "")
        else:
            # Use non-table OCR for page 13 (Naukar Nama header recognition)
            use_table = False if num == 13 else True
            preprocess = True if num == 13 else False
            res = ocr_file(api_key, path, is_table=use_table, engine=2, preprocess=preprocess)
            if not res:
                text = ""
            else:
                text = extract_text_from_result(res)
            # Engine-1 fallback if low text
            if len(text.strip()) < 80:
                res_alt_engine = ocr_file(api_key, path, is_table=use_table, engine=1, preprocess=preprocess)
                alt_text_engine = extract_text_from_result(res_alt_engine) if res_alt_engine else ""
                if len(alt_text_engine.strip()) > len(text.strip()):
                    res = res_alt_engine
                    text = alt_text_engine
            # If text is very short, try alternate compressed variants in ROOT_DIR
            if len(text.strip()) < 50:
                basename_prefix = f"page_{num:03d}"
                try:
                    alts = [p for p in os.listdir(ROOT_DIR) if basename_prefix in p and p.lower().endswith('.png')]
                except Exception:
                    alts = []
                for alt in sorted(alts):
                    alt_path = os.path.join(ROOT_DIR, alt)
                    if alt_path == path:
                        continue
                    res_alt = ocr_file(api_key, alt_path, is_table=use_table, engine=2, preprocess=preprocess)
                    alt_text = extract_text_from_result(res_alt) if res_alt else ""
                    if len(alt_text.strip()) > len(text.strip()):
                        text = alt_text
                        # annotate meta with chosen alt
                        path = alt_path
            meta = {
                "file": path,
                "raw": text,
            }
            try:
                if isinstance(res, dict):
                    meta["OCRExitCode"] = res.get("OCRExitCode")
                    meta["IsErroredOnProcessing"] = res.get("IsErroredOnProcessing")
                    meta["ErrorMessage"] = res.get("ErrorMessage")
                    meta["ErrorDetails"] = res.get("ErrorDetails")
            except Exception:
                pass
            cache[key] = meta
            save_cache(cache)
        pages_text[num] = text

    # Save per-page OCR text for review
    os.makedirs(CLEAN_TEXT_DIR, exist_ok=True)
    for num, text in pages_text.items():
        with open(os.path.join(CLEAN_TEXT_DIR, f"page_{num:03d}.txt"), "w", encoding="utf-8") as tf:
            tf.write(text)

    table1, table2, extracted, table1_rows, table2_rows = extract_tables(pages_text)
    content = (
        "## Table 1: Licensee, Business, and Document Verification (Modified)\n\n"
        + table1
        + "\n\n## Table 2: KPI Personnel Financial and Identity Details\n\n"
        + table2
        + "\n"
    )
    with open(OUTPUT_MD, "w", encoding="utf-8") as f:
        f.write(content)
    # Save structured extraction JSON
    with open(EXTRACTED_JSON, "w", encoding="utf-8") as jf:
        json.dump(extracted, jf, ensure_ascii=False, indent=2)

    # Save Excel workbook with two sheets
    try:
        from openpyxl import Workbook  # type: ignore
        wb = Workbook()
        # Sheet 1
        ws1 = wb.active
        ws1.title = "Licensee & Docs"
        ws1.append(["Verification Task", "Extracted Value / Detail", "Result (Match/Mismatch/Valid/Invalid)"])
        for task, detail, res in table1_rows:
            ws1.append([task, detail, res])
        # Sheet 2 (structured columns)
        ws2 = wb.create_sheet("KPI Details")
        ws2.append(["KPI Name", "PAN Number", "Account Name", "Account No.", "IFSC Code", "Bank/Branch", "Naukar Nama Status"])
        ws2.append([
            "N. Venugopal",
            extracted["kpi"]["venugopal"]["pan"] or "",
            extracted["kpi"]["venugopal"].get("account_name", ""),
            extracted["kpi"]["venugopal"]["account_no"],
            extracted["kpi"]["venugopal"]["ifsc"],
            extracted["kpi"]["venugopal"]["bank_branch"],
            "Present" if extracted["kpi"]["venugopal"]["present_in_naukar"] else "Absent",
        ])
        ws2.append([
            "Mukesh",
            extracted["kpi"]["mukesh"]["pan"] or "",
            extracted["kpi"]["mukesh"].get("account_name", ""),
            extracted["kpi"]["mukesh"]["account_no"],
            extracted["kpi"]["mukesh"]["ifsc"],
            extracted["kpi"]["mukesh"]["bank_branch"],
            "Present" if extracted["kpi"]["mukesh"]["present_in_naukar"] else "Absent",
        ])
        # Sheet 3: Signature Match
        ws3 = wb.create_sheet("Signature Match")
        ws3.append(["Comparison", "Similarity_Score", "Status"]) 
        if extracted.get("signatures", {}).get("kpi_vs_pan"):
            m = extracted["signatures"]["kpi_vs_pan"]
            ws3.append(["KPI Letter vs PAN (Venugopal)", m.get("similarity", 0.0), m.get("status", "")])
        wb.save(OUTPUT_XLSX)
    except Exception as e:
        # Silently skip if openpyxl not available; Markdown/JSON outputs still produced
        pass

    print(content)


if __name__ == "__main__":
    main()


