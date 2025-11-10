# KYC Verification UI (Streamlit)

This app lets you upload PAN, License, and Cheque images, performs OCR with Google Vision API, extracts/normalizes key fields, computes fuzzy name matches, and produces a verification report with an optional Excel download.

## Prerequisites
- Python 3.9+ recommended
- Google Vision API Key (API key based access)

## Setup
```bash
python -m venv .venv
source .venv/bin/activate   # On Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
```

Set your Vision API key in the environment (optional), otherwise you can paste it in the UI sidebar:
```bash
export VISION_API_KEY="YOUR_API_KEY"
```

## Run
```bash
streamlit run app.py
```

Open the browser (Streamlit will print a local URL).

## Usage
1. In the sidebar, enter your Google Vision API key and set the fuzzy match threshold if needed.
2. Upload the three images (PAN, License, Cheque).
   - Or enable "Use sample images from project" to test with the included sample images.
3. Click "Run KYC Verification".
4. Review the extracted normalized data and matching report tables.
5. Download the Excel report if desired.

## Notes
- OCR uses the Google Vision REST API via the API key; no GCP SDK required.
- Fuzzy matching uses RapidFuzz token_set_ratio with extra handling for trailing initials.
- The in-memory Excel has two sheets: "Extracted Data" and "Verification Report".


