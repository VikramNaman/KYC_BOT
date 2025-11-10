KYC Unified Portal
==================

A single FastAPI app that unifies the mini/sub-project UIs:

- KYC Basic (reuses `kyc_bot_1` pipeline)
- KYC v2 (mounts `Kyc_bot_2/src/webapp.py`)
- KPI Analyzer 3a (mounts `kyc_bot_3a/web/app.py`)
- Owner & KPI 3c (mounts `kyc_bot_3c/web/app.py`)

Run
---

From the project root:

```bash
python -m uvicorn portal.app:app --reload --port 8000
```

Then open `http://127.0.0.1:8000/`.

Notes
-----
- The mounted apps are imported by adjusting `sys.path` to each subproject folder. Keep the current directory as the project root when starting.
- KYC Basic requires a Google Vision API key to OCR images. Provide it in the form.
- If any sub-app import fails, it will simply be shown as Unavailable on the landing page.


