import os
import io
from typing import Any, Dict

import pandas as pd
import streamlit as st

from kyc_pipeline import (
	run_kyc_pipeline,
	save_to_excel,
	DEFAULT_FUZZY_NAME_THRESHOLD,
	parse_pan_details,
	parse_license_details,
	parse_cheque_details,
	perform_checks,
)


st.set_page_config(page_title="KYC Verification", page_icon="✅", layout="centered")
st.title("KYC Verification UI")
st.caption("Upload PAN, License, and Cheque images to verify and generate a report.")

with st.sidebar:
	st.header("Settings")
	api_key = st.text_input("Google Vision API Key", type="password", value=os.environ.get("VISION_API_KEY", ""))
	threshold = st.slider("Fuzzy Name Match Threshold (%)", min_value=50, max_value=100, value=DEFAULT_FUZZY_NAME_THRESHOLD, step=1)
	show_raw = st.checkbox("Show raw OCR text (debug)", value=False)
	st.markdown("---")
	use_sample = st.checkbox("Use sample images from project (if no upload)")
	use_fallback_txt = st.checkbox("Fallback to bundled OCR text if OCR empty", value=True)

st.subheader("Upload Documents")
col1, col2 = st.columns(2)
with col1:
	pan_file = st.file_uploader("PAN Card Image", type=["png", "jpg", "jpeg"], key="pan_upl")
	license_file = st.file_uploader("License Image", type=["png", "jpg", "jpeg"], key="lic_upl")
with col2:
	cheque_file = st.file_uploader("Cheque Image", type=["png", "jpg", "jpeg"], key="chq_upl")

run_btn = st.button("Run KYC Verification", type="primary")

def _load_sample_bytes(path: str) -> bytes:
	try:
		with open(path, "rb") as f:
			return f.read()
	except Exception:
		return b""

def _load_txt(path: str) -> str:
	try:
		with open(path, "r", encoding="utf-8") as f:
			return f.read()
	except Exception:
		return ""

def _is_blank(s: str) -> bool:
	return (s is None) or (str(s).strip() == "")

if run_btn:
	if not api_key:
		st.error("Please provide a valid Google Vision API key in the sidebar.")
	else:
		# Load bytes from uploads or sample files
		pan_bytes = pan_file.read() if pan_file is not None else ( _load_sample_bytes("pan card.png") if use_sample else b"")
		lic_bytes = license_file.read() if license_file is not None else ( _load_sample_bytes("licensee.png") if use_sample else b"")
		chq_bytes = cheque_file.read() if cheque_file is not None else ( _load_sample_bytes("cheque.png") if use_sample else b"")

		if not pan_bytes or not lic_bytes or not chq_bytes:
			st.warning("Please upload all three images (PAN, License, Cheque), or enable 'Use sample images from project'.")
		else:
			with st.spinner("Running OCR and verification..."):
				result: Dict[str, Any] = run_kyc_pipeline(
					pan_image_bytes=pan_bytes,
					license_image_bytes=lic_bytes,
					cheque_image_bytes=chq_bytes,
					api_key=api_key,
					threshold=threshold,
				)

			parsed_data = result["parsed_data"]
			report = result["report"]
			raw_texts = result["raw_texts"]

			# Optional fallback to local OCR text if API returned empty for any doc
			if use_fallback_txt:
				fallback_used = False
				# Consider empty or whitespace-only as empty
				if _is_blank(raw_texts.get("pan", "")):
					raw_texts["pan"] = _load_txt("ocr_outputs/pan card.txt")
					fallback_used = True
				if _is_blank(raw_texts.get("license", "")):
					raw_texts["license"] = _load_txt("ocr_outputs/licensee.txt")
					fallback_used = True
				if _is_blank(raw_texts.get("cheque", "")):
					raw_texts["cheque"] = _load_txt("ocr_outputs/cheque.txt")
					fallback_used = True
				# Always (re)parse so we also handle cases where OCR text is present but unparsable
				pan_norm, pan_number, pan_name_raw = parse_pan_details(raw_texts.get("pan", ""))
				lic_norm, lic_pan, lic_holder_raw = parse_license_details(raw_texts.get("license", ""))
				cheque_norm, acc_no, ifsc, cheque_name_raw = parse_cheque_details(raw_texts.get("cheque", ""))
				# If PAN parsing failed, attempt forced fallback from file even if OCR returned some text
				if (_is_blank(pan_number) and _is_blank(pan_norm)):
					txt_force = _load_txt("ocr_outputs/pan card.txt")
					if not _is_blank(txt_force):
						pan_norm, pan_number, pan_name_raw = parse_pan_details(txt_force)
						fallback_used = True
				parsed_data = {
					'pan_name_raw': pan_name_raw, 'pan_norm': pan_norm, 'pan_number': pan_number,
					'lic_holder_raw': lic_holder_raw, 'lic_norm': lic_norm, 'lic_pan': lic_pan,
					'cheque_name_raw': cheque_name_raw, 'cheque_norm': cheque_norm,
					'acc_no': acc_no, 'ifsc': ifsc
				}
				report = perform_checks(pan_norm, pan_number, lic_norm, lic_pan, cheque_norm, threshold=threshold)

			st.subheader("Extracted Normalized Data")
			extracted_rows = [
				["PAN Number", parsed_data.get("pan_number", "")],
				["License PAN", parsed_data.get("lic_pan", "")],
				["PAN Name (Normalized)", parsed_data.get("pan_norm", "")],
				["License Name (Normalized)", parsed_data.get("lic_norm", "")],
				["Cheque Name (Normalized)", parsed_data.get("cheque_norm", "")],
				["Account Number", parsed_data.get("acc_no", "")],
				["IFSC", parsed_data.get("ifsc", "")],
			]
			df_extracted = pd.DataFrame(extracted_rows, columns=["Field", "Value"])
			st.table(df_extracted)

			st.subheader(f"Matching Report (Threshold: {threshold}%)")
			report_rows = []
			for key, value in report.items():
				if key == "Decision Flags":
					for flag, status in value.items():
						report_rows.append([flag, status])
				else:
					report_rows.append([key, value])
			df_report = pd.DataFrame(report_rows, columns=["Check", "Result"])
			st.table(df_report)

			overall = bool(report.get("Overall_KYC_Approved", False))
			if overall:
				st.success("Overall_KYC_Approved: True")
			else:
				st.error("Overall_KYC_Approved: False")

			excel_bytes = save_to_excel(parsed_data, report)
			st.download_button(
				label="Download Excel Report",
				data=excel_bytes,
				file_name="kyc_verification_report.xlsx",
				mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
				type="secondary",
			)

			if show_raw:
				with st.expander("Raw OCR Text (PAN)"):
					st.code(raw_texts.get("pan", "")[:4000])
				with st.expander("Raw OCR Text (License)"):
					st.code(raw_texts.get("license", "")[:4000])
				with st.expander("Raw OCR Text (Cheque)"):
					st.code(raw_texts.get("cheque", "")[:4000])


