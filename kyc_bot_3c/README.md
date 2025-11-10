## KYC Bot – Web UI

FastAPI app to upload page images and display the final results tables (same logic as `services/output.xlsx`).

### Setup

1) Create a Python 3.10+ virtual environment.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

2) Set your OCR.Space API key:

```bash
export OCR_SPACE_API_KEY="YOUR_OCR_SPACE_API_KEY"
```

You can also paste the key in the form if not set as an environment variable.

### Run the server

```bash
uvicorn web.app:app --reload
```

Open `http://127.0.0.1:8000/` in your browser.

### Usage

- Upload the document images.
- Make sure filenames follow the pattern `page_001.png`, `page_002.png`, ..., `page_017.png` so the analyzer can map them to the expected pages.
- Click “Analyze” to run OCR and extraction, then view the two result tables and the extracted JSON.

### Notes

- The app reuses OCR and extraction routines from `services/ocr_analyze.py` to ensure parity with your current pipeline.
- OCR for page 013 is tuned (non-table + preprocessing) to better capture headers.
- Results and uploads are stored under `output/web_uploads/` for traceability.

### Optional: Google Vision + Translate (for page 013)

If available, the web app will use Google Vision for page 013 and, if configured, translate it to English. This improves recognition on that page.

Set the following environment variables before starting the server:

```bash
export GOOGLE_VISION_API_KEY="YOUR_GOOGLE_VISION_API_KEY"
export GOOGLE_TRANSLATE_API_KEY="YOUR_GOOGLE_TRANSLATE_API_KEY"   # optional
```

When enabled:
- The detected Kannada text is saved to `services/ocr_text/unknown_page_013_google_kn.txt`.
- The translated English text (if key provided) is saved to `services/ocr_text/unknown_page_013_google_en.txt`.
- The analyzer also feeds the translated text into extraction to improve matching.

### Optional: Signature Matching (KPI letter vs PAN)

The web UI attempts to compare signatures (KPI letter vs Owner/Licensee PAN card) and shows a similarity score and status. By default it uses OpenCV if available and falls back gracefully if not. For stronger results (face embedding based), install the optional heavy dependencies:

```bash
pip install opencv-python-headless scikit-image torch torchvision facenet-pytorch
```

Notes:
- If these packages are not installed, signature compare may be skipped or rely only on SSIM.
- Heuristics pick the PAN and KPI pages from your uploads (prefers pages 006/014 for PAN and 012 for KPI). Ensure you upload those pages or name files like `page_006.png`, `page_012.png` to help detection.


