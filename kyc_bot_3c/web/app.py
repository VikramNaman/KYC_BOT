import os
import base64
import re
import shutil
import tempfile
from datetime import datetime
from typing import Dict, List, Tuple

from fastapi import FastAPI, Request, UploadFile, File, Form
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
import requests
from dotenv import load_dotenv

# Ensure project root is importable
PROJECT_ROOT = os.path.dirname(os.path.dirname(__file__))
import sys
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)
# Load environment variables from .env at project root (if present)
try:
    load_dotenv(os.path.join(PROJECT_ROOT, ".env"))
except Exception:
    pass

# Reuse existing OCR and extraction utilities
from services.ocr_analyze import ocr_file, extract_text_from_result, extract_tables  # type: ignore
from services.ocr_analyze import CLEAN_TEXT_DIR  # type: ignore
from services.ocr_analyze import compare_signatures  # type: ignore


app = FastAPI(title="KYC Bot - Document Analyzer")

TEMPLATES_DIR = os.path.join(os.path.dirname(__file__), "templates")
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
templates = Jinja2Templates(directory=TEMPLATES_DIR)
if os.path.isdir(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def parse_page_number(filename: str) -> int:
    """
    Extract page number from a filename like 'page_005.png'.
    Returns -1 if not present.
    """
    m = re.search(r"page_(\d{3})", filename, re.IGNORECASE)
    if m:
        try:
            return int(m.group(1))
        except Exception:
            return -1
    return -1


async def save_uploads(files: List[UploadFile]) -> List[Tuple[int, str]]:
    """
    Save uploaded files into a temporary session directory.
    Returns a list of (page_num, saved_path).
    """
    session_root = os.path.join(PROJECT_ROOT, "output", "web_uploads", datetime.utcnow().strftime("%Y%m%dT%H%M%S"))
    os.makedirs(session_root, exist_ok=True)

    saved: List[Tuple[int, str]] = []
    for f in files:
        # Create a safe filename
        basename = os.path.basename(f.filename or "upload.png")
        dest_path = os.path.join(session_root, basename)
        with open(dest_path, "wb") as out:
            shutil.copyfileobj(f.file, out)
        page_num = parse_page_number(basename)
        saved.append((page_num, dest_path))
    return saved


def run_ocr_over_pages(saved: List[Tuple[int, str]], api_key: str) -> Dict[int, str]:
    """
    For each saved file, run OCR (with fallback) and build {page_num: text}.
    If page number is -1 (missing), those pages are ignored to preserve the
    semantics of existing extract_tables logic.
    """
    pages_text: Dict[int, str] = {}
    for page_num, path in saved:
        if page_num <= 0:
            # Skip files without required naming convention
            continue
        # For page 13 (Naukar Nama), use non-table and preprocessing to help header recognition
        use_table = False if page_num == 13 else True
        preprocess = True if page_num == 13 else False
        res = ocr_file(api_key, path, is_table=use_table, engine=2, preprocess=preprocess)
        text = extract_text_from_result(res) if res else ""
        if len(text.strip()) < 80:
            # Engine-1 fallback if low text
            res_alt_engine = ocr_file(api_key, path, is_table=use_table, engine=1, preprocess=preprocess)
            alt_text_engine = extract_text_from_result(res_alt_engine) if res_alt_engine else ""
            if len(alt_text_engine.strip()) > len(text.strip()):
                text = alt_text_engine
        pages_text[page_num] = text
    return pages_text


def call_google_vision(image_path: str, vision_key: str) -> str:
    """
    Minimal Google Vision OCR (TEXT_DETECTION). Returns detected text (UTF-8).
    """
    try:
        with open(image_path, "rb") as f:
            img_b64 = base64.b64encode(f.read()).decode("utf-8")
        endpoint = f"https://vision.googleapis.com/v1/images:annotate?key={vision_key}"
        body = {
            "requests": [
                {
                    "image": {"content": img_b64},
                    "features": [{"type": "TEXT_DETECTION"}],
                }
            ]
        }
        r = requests.post(endpoint, json=body, timeout=120)
        r.raise_for_status()
        js = r.json()
        if "responses" in js and js["responses"]:
            resp = js["responses"][0]
            if "fullTextAnnotation" in resp and "text" in resp["fullTextAnnotation"]:
                return resp["fullTextAnnotation"]["text"] or ""
            if "textAnnotations" in resp and resp["textAnnotations"]:
                return resp["textAnnotations"][0].get("description") or ""
    except Exception:
        pass
    return ""


def call_google_translate(text: str, translate_key: str) -> str:
    """
    Minimal Google Translate API call (kn -> en). Returns translated text, or "".
    """
    if not text.strip():
        return ""
    try:
        endpoint = f"https://translation.googleapis.com/language/translate/v2?key={translate_key}"
        body = {
            "q": text,
            "source": "kn",
            "target": "en",
            "format": "text",
        }
        r = requests.post(endpoint, json=body, timeout=120)
        r.raise_for_status()
        js = r.json()
        if "data" in js and "translations" in js["data"] and js["data"]["translations"]:
            return js["data"]["translations"][0].get("translatedText") or ""
    except Exception:
        pass
    return ""


def _choose_pan_and_kpi_paths(
    saved: List[Tuple[int, str]],
    pages_text: Dict[int, str],
) -> Tuple[str, str]:
    """
    Heuristically pick the PAN card image and KPI letter image among uploaded files.
    Preference order for PAN: page 006, 014, 005, 003; else any page containing a PAN-like token.
    Preference for KPI letter: page 012; else any page containing 'KPI LETTER' or 'Licensee Signature'.
    Returns ('', '') if not found.
    """
    pan_pref = (6, 14, 5, 3)
    pan_path = ""
    kpi_path = ""
    saved_map = {n: p for (n, p) in saved}
    # Prefer known page numbers
    for n in pan_pref:
        if n in saved_map:
            pan_path = saved_map[n]
            break
    # If not found, search by PAN pattern in texts
    if not pan_path:
        for n, _ in saved:
            txt = (pages_text.get(n) or "").upper()
            if not txt:
                continue
            # Rough PAN detection
            if re.search(r"\b[A-Z]{5}\d{4}[A-Z]\b", txt) and ("INCOME TAX" in txt or "PAN" in txt):
                pan_path = saved_map[n]
                break
    # KPI letter
    if 12 in saved_map:
        kpi_path = saved_map[12]
    if not kpi_path:
        for n, _ in saved:
            txt = (pages_text.get(n) or "").upper()
            if "KPI LETTER" in txt or "LICENSEE SIGNATURE" in txt or "KEY PERSON" in txt:
                kpi_path = saved_map[n]
                break
    return pan_path, kpi_path


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "note": "Upload images named like page_001.png, page_002.png, ... so the analyzer can map them correctly.",
            "has_api_key": bool(os.getenv("OCR_SPACE_API_KEY")),
        },
    )


@app.post("/analyze", response_class=HTMLResponse)
async def analyze(
    request: Request,
    files: List[UploadFile] = File(...),
    api_key_override: str = Form(default=""),
):
    api_key = api_key_override.strip() or os.getenv("OCR_SPACE_API_KEY", "").strip()
    if not api_key:
        return templates.TemplateResponse(
            "index.html",
            {
                "request": request,
                "error": "Missing OCR API key. Set OCR_SPACE_API_KEY env var or input it in the form.",
                "has_api_key": False,
                "note": "Upload images named like page_001.png, page_002.png, ...",
            },
            status_code=400,
        )

    if not files:
        return templates.TemplateResponse(
            "index.html",
            {
                "request": request,
                "error": "Please select at least one image to upload.",
                "has_api_key": bool(api_key),
                "note": "Upload images named like page_001.png, page_002.png, ...",
            },
            status_code=400,
        )

    saved = await save_uploads(files)
    # Warn about any skipped files
    bad_names = [os.path.basename(p) for n, p in saved if n <= 0]

    pages_text = run_ocr_over_pages(saved, api_key)
    # Google Vision + Translate fallback for page 13 if keys are present
    vision_key = os.getenv("GOOGLE_VISION_API_KEY", "").strip()
    translate_key = os.getenv("GOOGLE_TRANSLATE_API_KEY", "").strip()
    try:
        page13 = next(((n, p) for (n, p) in saved if n == 13), None)
    except Exception:
        page13 = None
    if page13 and vision_key:
        _, page13_path = page13
        gv_text = call_google_vision(page13_path, vision_key)
        if gv_text:
            # Persist to services/ocr_text for extractor-side fallbacks
            try:
                os.makedirs(CLEAN_TEXT_DIR, exist_ok=True)
                out_kn = os.path.join(CLEAN_TEXT_DIR, "unknown_page_013_google_kn.txt")
                with open(out_kn, "w", encoding="utf-8") as fh:
                    fh.write(gv_text)
            except Exception:
                pass
            # Translate if key present
            tr_text = call_google_translate(gv_text, translate_key) if translate_key else ""
            if tr_text:
                try:
                    out_en = os.path.join(CLEAN_TEXT_DIR, "unknown_page_013_google_en.txt")
                    with open(out_en, "w", encoding="utf-8") as fh:
                        fh.write(tr_text)
                except Exception:
                    pass
                # Prefer translated English text in the pages map to aid heuristics
                pages_text[13] = (tr_text or "").strip() or pages_text.get(13, "")
            else:
                # If translation not available, append raw Vision text to OCR text
                existing = pages_text.get(13, "")
                combined = (existing + "\n" + gv_text).strip()
                pages_text[13] = combined or existing
    if not pages_text:
        return templates.TemplateResponse(
            "index.html",
            {
                "request": request,
                "error": "No valid pages recognized. Ensure filenames follow page_XXX.png and try again.",
                "has_api_key": bool(api_key),
                "note": "Upload images named like page_001.png, page_002.png, ...",
            },
            status_code=400,
        )

    # Build tables with existing logic
    table1_md, table2_md, extracted, table1_rows_xlsx, table2_rows_xlsx = extract_tables(pages_text)

    # Prepare rows for HTML rendering
    table1_rows = [{"task": t, "detail": d, "result": r} for (t, d, r) in table1_rows_xlsx]
    # table2_rows_xlsx format: (KPI Name, details string, presence)
    # We’ll also render a value table similar to the workbook sheet
    # But stick to the existing rows for parity
    table2_rows = [{"kpi_name": name, "detail": detail, "presence": presence} for (name, detail, presence) in table2_rows_xlsx]

    # Signature comparison (optional; returns neutral result if cv2 is unavailable)
    sig_match = None
    try:
        pan_img, kpi_img = _choose_pan_and_kpi_paths(saved, pages_text)
        if pan_img and kpi_img:
            sim, status = compare_signatures(pan_img, kpi_img)
            sig_match = {"comparison": "KPI Letter vs PAN (Owner/Licensee)", "similarity": sim, "status": status}
    except Exception:
        sig_match = None

    return templates.TemplateResponse(
        "result.html",
        {
            "request": request,
            "bad_names": bad_names,
            "table1_rows": table1_rows,
            "table2_rows": table2_rows,
            "extracted": extracted,
            "signature_match": sig_match,
        },
    )


