from __future__ import annotations

import os
import uuid
from typing import List, Optional, Dict, Any

from fastapi import FastAPI, Request, UploadFile, File, Form
from fastapi.responses import HTMLResponse, FileResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from .main import generate_report, write_xlsx_report, autodetect_images


APP_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
UPLOAD_DIR = os.path.join(APP_ROOT, "uploads")
TEMPLATES_DIR = os.path.join(os.path.dirname(__file__), "templates")

os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(TEMPLATES_DIR, exist_ok=True)

app = FastAPI(title="KYC Bot UI")
templates = Jinja2Templates(directory=TEMPLATES_DIR)


@app.get("/", response_class=HTMLResponse)
async def index(request: Request) -> HTMLResponse:
    return templates.TemplateResponse("index.html", {"request": request})


@app.post("/upload", response_class=HTMLResponse)
async def upload(
    request: Request,
    files: List[UploadFile] = File(...),
    gst_name_characters: Optional[str] = Form(default=None),
) -> HTMLResponse:
    # Treat empty string as None to avoid filtering all characters in matching
    if gst_name_characters is not None and not gst_name_characters.strip():
        gst_name_characters = None
    saved_paths: List[str] = []
    # Save uploaded files to disk (preserve original filename to allow OCR cache reuse)
    for f in files:
        base_name = os.path.basename(f.filename)
        dest_path = os.path.join(UPLOAD_DIR, base_name)
        # Handle collisions by appending a counter
        if os.path.exists(dest_path):
            name, ext = os.path.splitext(base_name)
            counter = 1
            while True:
                alt_name = f"{name}_{counter}{ext}"
                dest_path = os.path.join(UPLOAD_DIR, alt_name)
                if not os.path.exists(dest_path):
                    break
                counter += 1
        content = await f.read()
        with open(dest_path, "wb") as out:
            out.write(content)
        saved_paths.append(dest_path)

    # Run pipeline
    report: Dict[str, Any] = generate_report(images=saved_paths, gst_name_characters=gst_name_characters, cwd=APP_ROOT)

    # Optionally pre-generate an XLSX for download
    xlsx_name = f"kyc_report_{uuid.uuid4().hex}.xlsx"
    xlsx_path = os.path.join(UPLOAD_DIR, xlsx_name)
    try:
        write_xlsx_report(xlsx_path, report)
        xlsx_ready = True
    except Exception:
        xlsx_ready = False
        xlsx_name = None

    return templates.TemplateResponse(
        "report.html",
        {
            "request": request,
            "report": report,
            "xlsx_name": xlsx_name if xlsx_ready else None,
        },
    )

@app.get("/process-existing", response_class=HTMLResponse)
async def process_existing(request: Request) -> HTMLResponse:
    # Automatically detect images in the project root (same behavior as CLI)
    images = autodetect_images(APP_ROOT)
    report: Dict[str, Any] = generate_report(images=images, gst_name_characters=None, cwd=APP_ROOT)

    # Pre-generate XLSX for download
    xlsx_name = f"kyc_report_{uuid.uuid4().hex}.xlsx"
    xlsx_path = os.path.join(UPLOAD_DIR, xlsx_name)
    try:
        write_xlsx_report(xlsx_path, report)
        xlsx_ready = True
    except Exception:
        xlsx_ready = False
        xlsx_name = None

    return templates.TemplateResponse(
        "report.html",
        {
            "request": request,
            "report": report,
            "xlsx_name": xlsx_name if xlsx_ready else None,
        },
    )


@app.get("/download/{filename}")
async def download(filename: str) -> FileResponse:
    # Prevent path traversal; only allow files within UPLOAD_DIR
    safe_path = os.path.normpath(os.path.join(UPLOAD_DIR, filename))
    if not safe_path.startswith(UPLOAD_DIR) or not os.path.exists(safe_path):
        return RedirectResponse(url="/", status_code=303)
    return FileResponse(safe_path, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", filename=filename)


