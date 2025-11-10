KYC Bot UI - How to Run

Prerequisites:
- Python 3.10+
- Google Vision API key (optional; a default key is used if not set)

Install dependencies:
```bash
pip install -r requirements.txt
```

Run the server:
```bash
uvicorn web.app:app --reload
```

Open the UI:
- Visit http://127.0.0.1:8000 in your browser

Notes:
- Uploaded images are processed using the same pipeline as the CLI.
- Per-document JSON and logs are written under `output/processed_web/` and `output/logs_web/`.
- The results are rendered into tables mirroring the detailed Excel export (Summary, Documents, KPI, Licensee, Cheque, NaukarNama, Signatures).


