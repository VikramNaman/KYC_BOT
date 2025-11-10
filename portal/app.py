import os
import sys
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, Request, UploadFile, File, Form
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

# Paths
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PORTAL_DIR = os.path.dirname(__file__)
TEMPLATES_DIR = os.path.join(PORTAL_DIR, "templates")
STATIC_DIR = os.path.join(PORTAL_DIR, "static")
os.makedirs(TEMPLATES_DIR, exist_ok=True)
os.makedirs(STATIC_DIR, exist_ok=True)

app = FastAPI(title="KYC Unified Portal", version="1.0.0")
templates = Jinja2Templates(directory=TEMPLATES_DIR)
if os.path.isdir(STATIC_DIR):
	app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

MOUNTED_V2 = False
MOUNTED_3A = False
MOUNTED_3C = False


def _mount_kyc_bot_2(main_app: FastAPI) -> None:
	"""
	Mount Kyc_bot_2 FastAPI app under /v2
	"""
	try:
		kyc2_root = os.path.join(ROOT, "Kyc_bot_2")
		if kyc2_root not in sys.path:
			sys.path.insert(0, kyc2_root)
		from src.webapp import app as v2_app  # type: ignore
		main_app.mount("/v2", v2_app)
		global MOUNTED_V2
		MOUNTED_V2 = True
	except Exception:
		# Skip if import fails; the landing page will show a warning
		pass


def _mount_kyc_bot_3a(main_app: FastAPI) -> None:
	"""
	Mount kyc_bot_3a FastAPI app under /kpi-3a
	"""
	try:
		kyc3a_root = os.path.join(ROOT, "kyc_bot_3a")
		if kyc3a_root not in sys.path:
			sys.path.insert(0, kyc3a_root)
		from web.app import app as a3_app  # type: ignore
		main_app.mount("/kpi-3a", a3_app)
		global MOUNTED_3A
		MOUNTED_3A = True
	except Exception:
		pass


def _mount_kyc_bot_3c(main_app: FastAPI) -> None:
	"""
	Mount kyc_bot_3c FastAPI app under /owner-kpi-3c
	"""
	try:
		kyc3c_root = os.path.join(ROOT, "kyc_bot_3c")
		if kyc3c_root not in sys.path:
			sys.path.insert(0, kyc3c_root)
		from web.app import app as c3_app  # type: ignore
		main_app.mount("/owner-kpi-3c", c3_app)
		global MOUNTED_3C
		MOUNTED_3C = True
	except Exception:
		pass


def _import_kyc_basic_pipeline():
	"""
	Lazy-import kyc_bot_1 pipeline functions.
	Returns a module-like object with necessary symbols or None on failure.
	"""
	try:
		kyc1_root = os.path.join(ROOT, "kyc_bot_1")
		if kyc1_root not in sys.path:
			sys.path.insert(0, kyc1_root)
		import kyc_pipeline as kp  # type: ignore
		return kp
	except Exception:
		return None


@app.get("/", response_class=HTMLResponse)
async def index(request: Request) -> HTMLResponse:
	# Detect availability of subapps
	available: Dict[str, bool] = {"v2": False, "a3": False, "c3": False, "basic": False}
	try:
		available["v2"] = True
	except Exception:
		available["v2"] = False
	try:
		available["a3"] = True
	except Exception:
		available["a3"] = False
	try:
		available["c3"] = True
	except Exception:
		available["c3"] = False
	try:
		available["basic"] = _import_kyc_basic_pipeline() is not None
	except Exception:
		available["basic"] = False
	return templates.TemplateResponse("index.html", {"request": request, "available": available})


# No redirects/proxies in the earlier simple setup


@app.get("/kyc-basic", response_class=HTMLResponse)
async def kyc_basic_form(request: Request) -> HTMLResponse:
	available = _import_kyc_basic_pipeline() is not None
	return templates.TemplateResponse("kyc_basic.html", {"request": request, "available": available})


@app.post("/kyc-basic/run", response_class=HTMLResponse)
async def kyc_basic_run(
	request: Request,
	pan: UploadFile = File(...),
	license: UploadFile = File(...),
	cheque: UploadFile = File(...),
	api_key: str = Form(...),
	threshold: int = Form(80),
) -> HTMLResponse:
	kp = _import_kyc_basic_pipeline()
	if kp is None:
		return templates.TemplateResponse(
			"kyc_basic.html",
			{"request": request, "error": "KYC Basic pipeline not available.", "available": False},
			status_code=500,
		)
	try:
		pan_bytes = await pan.read()
		lic_bytes = await license.read()
		chq_bytes = await cheque.read()
		result: Dict[str, Any] = kp.run_kyc_pipeline(  # type: ignore[attr-defined]
			pan_image_bytes=pan_bytes,
			license_image_bytes=lic_bytes,
			cheque_image_bytes=chq_bytes,
			api_key=api_key,
			threshold=threshold,
		)
		parsed_data = result.get("parsed_data", {})
		report = result.get("report", {})
		raw_texts = result.get("raw_texts", {})
	except Exception as e:
		return templates.TemplateResponse(
			"kyc_basic.html",
			{"request": request, "error": f"Processing error: {e}", "available": True},
			status_code=500,
		)

	return templates.TemplateResponse(
		"kyc_basic_result.html",
		{
			"request": request,
			"threshold": threshold,
			"parsed": parsed_data,
			"report": report,
			"raw": {"pan": raw_texts.get("pan", "")[:4000], "license": raw_texts.get("license", "")[:4000], "cheque": raw_texts.get("cheque", "")[:4000]},
		},
	)


# Mount subapps
_mount_kyc_bot_2(app)
_mount_kyc_bot_3a(app)
_mount_kyc_bot_3c(app)


