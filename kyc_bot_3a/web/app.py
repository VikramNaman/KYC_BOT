import os
from typing import List, Optional, Dict, Any

from fastapi import FastAPI, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from dotenv import load_dotenv

from services.ocr_vision import GoogleVisionClient
from services.translate import Translator
from exporter.export import build_detailed_tables
from services.signature import compute_signature_similarity
from services.extract import (
    extract_date_candidates,
    extract_validity_range_en,
    extract_naukar_name,
    extract_naukar_employees_en,
    extract_licensee_from_naukar_en,
    extract_licensee_name_from_licence,
    extract_licensee_name,
)

# Load env and set defaults similar to CLI
load_dotenv()
if not os.getenv("GOOGLE_VISION_API_KEY") and not os.getenv("GOOGLE_API_KEY"):
    os.environ["GOOGLE_VISION_API_KEY"] = "AIzaSyDJ6FqZ5hjUIKihRQRArT0tZiXRwGaHibI"
    os.environ["GOOGLE_API_KEY"] = os.environ["GOOGLE_VISION_API_KEY"]

# Ensure output dirs default for web
base_out = os.path.join(os.getcwd(), "output")
os.environ.setdefault("OUTPUT_PROCESSED_DIR", os.path.join(base_out, "processed_web"))
os.environ.setdefault("OUTPUT_LOGS_DIR", os.path.join(base_out, "logs_web"))

# Import after env defaults are set
from services.pipeline import process_document_bytes, aggregate_results  # noqa: E402

app = FastAPI(title="KYC Bot UI API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Singletons
ocr_client = GoogleVisionClient(default_languages="en")
translator = Translator()


@app.get("/api/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


@app.post("/api/process")
async def process(
    files: List[UploadFile] = File(...),
    kpi_name: Optional[str] = Form(None),
    licensee_name: Optional[str] = Form(None),
    match_threshold: int = Form(70),
    signatures: Optional[bool] = Form(False),
    use_manual_texts: Optional[bool] = Form(False),
) -> Dict[str, Any]:
    # Process uploads using existing pipeline
    docs: List[Dict[str, Any]] = []
    # Persist uploads temporarily so signature code can read from paths
    tmp_root = os.path.join(os.getcwd(), "output", "tmp_web")
    os.makedirs(tmp_root, exist_ok=True)
    saved_paths: Dict[str, str] = {}
    for f in files:
        content = await f.read()
        res = process_document_bytes(f.filename, content, ocr_client, translator)
        docs.append(res)
        # Save to tmp with original filename for later path-based heuristics
        save_path = os.path.join(tmp_root, f.filename)
        os.makedirs(os.path.dirname(save_path), exist_ok=True)
        try:
            with open(save_path, "wb") as fh:
                fh.write(content)
            saved_paths[f.filename] = save_path
        except Exception:
            pass

    # Optional: inject/replace Naukar Nama from manual English texts (like CLI)
    if use_manual_texts:
        # Prefer specifically known path for 3b if present
        candidates: List[str] = []
        try:
            manual_root = os.path.join(os.getcwd(), "output", "manual_vision")
            for root, _, files in os.walk(manual_root):
                for name in files:
                    if name.endswith(".en.txt"):
                        candidates.append(os.path.join(root, name))
        except Exception:
            candidates = []
        # Try to pick the most relevant: prefer a file with 'page_006' in name, else the longest
        picked_path = None
        for p in candidates:
            if "page_006" in os.path.basename(p):
                picked_path = p
                break
        if not picked_path and candidates:
            picked_path = max(candidates, key=lambda p: os.path.getsize(p) if os.path.exists(p) else 0)
        if picked_path and os.path.exists(picked_path):
            try:
                with open(picked_path, "r", encoding="utf-8") as fh:
                    naukar_text_en = fh.read()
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
                    "file": os.path.basename(picked_path),
                    "doc_type": "naukar_nama",
                    "text": "",
                    "text_en": naukar_text_en,
                    "extracted": extracted,
                    "ocr_success": True,
                    "ocr_error": None,
                    "json_path": None,
                    "log_text_path": picked_path,
                    "log_text_en_path": picked_path,
                }
                replaced = False
                for i, d in enumerate(docs):
                    if (d.get("doc_type") or "").lower() == "naukar_nama":
                        docs[i] = manual_doc
                        replaced = True
                        break
                if not replaced:
                    docs.append(manual_doc)
            except Exception:
                pass

    summary = aggregate_results(
        docs,
        provided_kpi_name=kpi_name,
        provided_licensee_name=licensee_name,
        match_threshold=match_threshold,
    )
    # Optional signatures (mimic CLI defaults)
    if signatures:
        # Try exact expected filenames first
        pan_path = None
        kpi_path = None
        for name, p in saved_paths.items():
            low = name.lower()
            if "pan_page_002" in low and pan_path is None:
                pan_path = p
            if "kpi_a_c_no_kpi" in low and kpi_path is None:
                kpi_path = p
        # Fallback heuristics
        if pan_path is None:
            for name, p in saved_paths.items():
                if "pan" in name.lower():
                    pan_path = p
                    break
        if kpi_path is None:
            for name, p in saved_paths.items():
                if "kpi" in name.lower():
                    kpi_path = p
                    break
        if pan_path and kpi_path:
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
    results: List[Dict[str, Any]] = [{**summary, "file": "SUMMARY", "doc_type": "summary"}] + docs

    tables = build_detailed_tables(results, docs)
    return {
        "tables": tables,
        "documents": docs,
    }


# Serve static UI
static_dir = os.path.join(os.path.dirname(__file__), "static")
if os.path.isdir(static_dir):
    app.mount("/", StaticFiles(directory=static_dir, html=True), name="static")


