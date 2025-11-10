## KYC Extraction and Validation (Google Vision API)

This tool extracts key data from KYC images using Google Vision API and validates cross-document consistency for:

- Excise License
- PAN (Owner and Licensee)
- Agreement
- GST Certificate (legal name, trade name)
- Cheque (account name, number, IFSC, branch)

### Setup

1) Python 3.9+

2) Install dependencies:

```bash
pip install -r requirements.txt
```

3) Set your Google Vision API key via environment or a `.env` file:

```bash
export GOOGLE_VISION_API_KEY="YOUR_API_KEY"
```

Or create a `.env` file in this folder with:

```
GOOGLE_VISION_API_KEY=YOUR_API_KEY
```

### Usage

Run against the sample images already in this folder (auto-detected):

```bash
python -m src.main
```

Or specify custom files and options:

```bash
python -m src.main \
  --images \
    "Cheque_MahendraS.jpeg" \
    "Excise_License_CL7_Page1.jpeg" \
    "Excise_License_CL7_Page2.jpeg" \
    "GST_Registration_SiriComforts.jpeg" \
    "PAN_Devegowda.jpeg" \
    "PAN_MahendraS.jpeg" \
    "DocumentSheet_Agreement_Continuation.jpeg" \
    "Estamp Agreement.png" \
  --gst-name-characters "ABCDEFGHIJKLMNOPQRSTUVWXYZ &."
```

Outputs:

- `kyc_report.json`: structured data with extraction results and validation statuses
- `kyc_report.txt`: concise human-readable summary

### Web UI

You can run a simple UI to upload images and view the results as tables (and download an Excel file):

```bash
uvicorn src.webapp:app --reload
```

Then open `http://127.0.0.1:8000/` and upload your KYC images (PAN, GST, Cheque, Excise License, Agreement). The results page will display:

- Validations table (Key, Status, Reason)
- Extracted Owner PANs
- Extracted Excise, GST, Cheque, and Agreement fields
- Signature verification section (if available)

You can also download an Excel report from the results page.

### What gets validated

- Match name and PAN in Excise record to PAN document(s)
- Capture PAN of Licensee and Owner
- If no license in owner name, capture agreement details and match licensee in agreement with excise records
- Match cheque name to PAN name or GST trade name; extract account no, IFSC, branch
- Extract GST legal and trade names; optionally apply a character filter during name matching

### Notes

- OCR quality varies by image clarity; results are best with sharp, high-contrast scans.
- The tool retries OCR calls briefly for transient failures.
- No external government database lookups are performed; validations are based on cross-document matching only.


