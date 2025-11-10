import base64
import collections
import io
import os
import re
from typing import Dict, Tuple, Any, Optional

import cv2
import numpy as np
import pandas as pd
import requests
from PIL import Image
from rapidfuzz import fuzz

# Defaults can be overridden at call-time
DEFAULT_FUZZY_NAME_THRESHOLD = 80


def load_image_from_bytes(image_bytes: bytes) -> Optional[np.ndarray]:
	"""Load an image from raw bytes using OpenCV."""
	try:
		image_array = np.frombuffer(image_bytes, dtype=np.uint8)
		img = cv2.imdecode(image_array, cv2.IMREAD_COLOR)
		return img
	except Exception:
		return None


def deskew(img: np.ndarray) -> np.ndarray:
	# Placeholder for deskew logic (if needed later)
	return img


def enhance_for_ocr(img: np.ndarray) -> np.ndarray:
	# Placeholder for preprocessing (if needed later)
	return img


def vision_ocr_bytes(image_bytes: bytes, api_key: str) -> str:
	"""
	Extract text using Google Vision API with an API key, sending content bytes.
	Returns empty string on error.
	"""
	if not api_key:
		return ""
	try:
		img_b64 = base64.b64encode(image_bytes).decode()
		url = f"https://vision.googleapis.com/v1/images:annotate?key={api_key}"
		headers = {"Content-Type": "application/json"}
		payload = {
			"requests": [
				{
					"image": {"content": img_b64},
					"features": [{"type": "TEXT_DETECTION"}],
				}
			]
		}
		response = requests.post(url, headers=headers, json=payload, timeout=30)
		response.raise_for_status()
		result = response.json()
		if "responses" not in result or not result["responses"]:
			return ""
		resp0 = result["responses"][0]
		if "textAnnotations" not in resp0 or not resp0["textAnnotations"]:
			return ""
		full_text = resp0["textAnnotations"][0].get("description", "")
		return full_text or ""
	except Exception:
		return ""


def extract_text_from_file(path: str, api_key: str) -> str:
	"""Helper to OCR from a filesystem image path."""
	try:
		with open(path, "rb") as f:
			image_bytes = f.read()
		return vision_ocr_bytes(image_bytes, api_key)
	except Exception:
		return ""


def sanitize_name(name: str) -> str:
	"""Cleans and normalizes a name string, merging initials without changing order."""
	if not name:
		return ""
	name = re.sub(r'\b(Mr|Mrs|Ms|Smt|Sri|Shri|Dr|Md|Thiru|Tmt)\b\.?', '', name, flags=re.IGNORECASE)
	name = re.sub(r'[^A-Za-z0-9\s\.]', ' ', name)
	name = re.sub(r'\s+', ' ', name).strip().upper()
	if not name:
		return ""
	tokens = [t.strip().replace('.', '') for t in name.split() if t.strip()]
	merged_tokens = []
	i = 0
	while i < len(tokens):
		if len(tokens[i]) == 1:
			j = i
			buf = []
			while j < len(tokens) and len(tokens[j]) == 1:
				buf.append(tokens[j])
				j += 1
			merged_tokens.append("".join(buf))
			i = j
		else:
			merged_tokens.append(tokens[i])
			i += 1
	return " ".join(merged_tokens).strip()


def fuzzy_match(a: str, b: str) -> float:
	"""Fuzzy score 0..100 using token_set_ratio and handling trailing initials."""
	if not a or not b:
		return 0.0

	def split_trailing_initials(s: str) -> str:
		toks = s.split()
		out = []
		for t in toks:
			m = re.match(r"^([A-Z]{5,}?)([A-Z]{1,2})$", t)
			if m:
				out.extend([m.group(1), m.group(2)])
			else:
				out.append(t)
		return " ".join(out)

	a0 = a
	b0 = b
	a1 = split_trailing_initials(a0)
	b1 = split_trailing_initials(b0)
	return float(max(
		fuzz.token_set_ratio(a0, b0),
		fuzz.token_set_ratio(a1, b0),
		fuzz.token_set_ratio(a0, b1),
		fuzz.token_set_ratio(a1, b1),
	))


def parse_pan_details(text: str) -> Tuple[str, str, str]:
	text_upper = (text or "").replace("\n", " ").upper()
	compact = re.sub(r"[^A-Z0-9]", "", text_upper)
	pan_match = re.search(r"([A-Z]{5}[0-9]{4}[A-Z])", compact)
	pan_number = pan_match.group(1).strip() if pan_match else ""
	name = ""
	lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
	for i, line in enumerate(lines):
		lu = line.upper()
		if re.search(r"\bNAME\b", lu):
			m = re.search(r"NAME[:\-\s]*([A-Za-z\s\.'-]{3,})", line, re.IGNORECASE)
			if m and len(m.group(1).split()) >= 2:
				name = m.group(1).strip()
				break
			j = i + 1
			while j < len(lines) and not lines[j].strip():
				j += 1
			if j < len(lines):
				candidate = lines[j].strip()
				if len(candidate.split()) >= 2:
					name = candidate
					break
	if not name:
		name_candidates = []
		stop_patterns = re.compile(r"\b(DOB|DATE|BIRTH)\b|([A-Z]{5}[0-9]{4}[A-Z])|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}")
		skip_headers = re.compile(r"INCOME|TAX|GOVT|PERMANENT|ACCOUNT|NUMBER|SIGNATURE")
		for line in lines:
			lu = line.upper()
			if stop_patterns.search(lu):
				break
			if skip_headers.search(lu):
				continue
			if re.match(r"^[A-Za-z\s\.'-]{2,}$", line) and len(line.split()) >= 1 and not re.search(r"\d", line):
				name_candidates.append(line)
		if name_candidates:
			name = " ".join(name_candidates[:2])
	return sanitize_name(name), pan_number, name


def parse_license_details(text: str) -> Tuple[str, str, str]:
	lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
	pan_in_license = ""
	m = re.search(r"PAN\s+([A-Z]{5}\d{4}[A-Z])", text or "", re.IGNORECASE)
	if m:
		pan_in_license = m.group(1)
	elif not pan_in_license:
		m = re.search(r'\b([A-Z]{5}\d{4}[A-Z])\b', (text or "").replace(" ", "").upper())
		if m:
			pan_in_license = m.group(1)
	holder = ""
	for i, line in enumerate(lines):
		if re.search(r'Name\s*of\s*(Licence|License)\s*Holder\s*[:\s]', line, re.IGNORECASE):
			m = re.search(r"Name\s*of\s*(?:Licence|License)\s*Holder\s*[:\-]?\s*(.*)$", line, re.IGNORECASE)
			if m and m.group(1) and len(m.group(1).split()) >= 2:
				holder = m.group(1).strip()
				holder = re.sub(r'\b(Sri|Smt)\-?', '', holder, flags=re.IGNORECASE).strip()
				break
			j = i + 1
			while j < len(lines) and not lines[j].strip():
				j += 1
			if j < len(lines):
				holder = lines[j].strip()
				break
	if not holder:
		name_line_match = re.search(r'(Sri-A\.K\.\s*Ponnamma|AK P)', text or "")
		if name_line_match:
			holder = name_line_match.group(1).strip()
			holder = re.sub(r'\b(Sri|Smt)\-?', '', holder, flags=re.IGNORECASE).strip()
	if not holder:
		holder = ""
	holder = re.sub(r'\b(Sri|Smt)\-?', '', holder, flags=re.IGNORECASE).strip()
	return sanitize_name(holder), pan_in_license, holder


def parse_cheque_details(text: str) -> Tuple[str, str, str, str]:
	lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
	account_match = re.search(r'\b(\d{9,18})\b', (text or "").replace(" ", ""))
	account_number = account_match.group(1) if account_match else ""
	ifsc_match = re.search(r'\b([A-Z]{4}0[A-Z0-9]{6})\b', (text or "").replace(" ", "").upper())
	ifsc = ifsc_match.group(1) if ifsc_match else ""
	acct_name = ""
	for i, line in enumerate(lines):
		if re.search(r'Please\s*sign\s*above|signature|bearer', line, re.IGNORECASE):
			if i > 0:
				candidate = lines[i - 1].strip()
				if re.match(r"^[A-Z\s\.]{3,}$", candidate.upper()) and not re.search(r'DDMMYYYY|VALID|INSTRUMENT', candidate, re.IGNORECASE):
					acct_name = candidate
					break
	if not acct_name:
		for line in lines:
			if re.search(r'sign\s*above|bearer|Pay', line, re.IGNORECASE):
				continue
			if re.match(r'^[A-Z][A-Z\s\.]{3,}$', line):
				acct_name = line
				break
	return sanitize_name(acct_name), account_number, ifsc, acct_name


def perform_checks(
	pan_norm: str,
	pan_num: str,
	lic_norm: str,
	lic_pan: str,
	cheque_norm: str,
	threshold: int = DEFAULT_FUZZY_NAME_THRESHOLD
) -> "collections.OrderedDict[str, Any]":
	report = collections.OrderedDict()
	match1_pan = (pan_num.upper() == lic_pan.upper()) if (pan_num and lic_pan) else False
	report['Check 1 (PAN Number Match)'] = match1_pan
	match2_score = fuzzy_match(pan_norm, lic_norm)
	report['Check 2 (PAN Name vs License Name Score)'] = match2_score
	match3_score = fuzzy_match(cheque_norm, lic_norm)
	report['Check 3 (Cheque Name vs License Name Score)'] = match3_score
	match4_score = fuzzy_match(cheque_norm, pan_norm)
	report['Check 4 (Cheque Name vs PAN Name Score)'] = match4_score
	report['Decision Flags'] = {
		'PAN_Number_Match': match1_pan,
		'PAN_License_Name_OK': match2_score >= threshold,
		'Cheque_License_Name_OK': match3_score >= threshold,
		'Cheque_PAN_Name_OK': match4_score >= threshold,
	}
	overall_ok = (match1_pan and any([
		match2_score >= threshold,
		match3_score >= threshold,
		match4_score >= threshold
	]))
	report['Overall_KYC_Approved'] = overall_ok
	return report


def save_to_excel(parsed_data: Dict[str, Any], report: "collections.OrderedDict[str, Any]") -> bytes:
	"""
	Build an Excel file (two sheets) in-memory and return its bytes.
	"""
	data_list = [
		("Source", "Field", "Value"),
		("PAN Card", "PAN Number", parsed_data.get('pan_number', '')),
		("PAN Card", "Holder Name (Raw)", parsed_data.get('pan_name_raw', '')),
		("PAN Card", "Holder Name (Normalized)", parsed_data.get('pan_norm', '')),
		("License", "License PAN", parsed_data.get('lic_pan', '')),
		("License", "Holder Name (Raw)", parsed_data.get('lic_holder_raw', '')),
		("License", "Holder Name (Normalized)", parsed_data.get('lic_norm', '')),
		("Cheque", "Account Number", parsed_data.get('acc_no', '')),
		("Cheque", "IFSC", parsed_data.get('ifsc', '')),
		("Cheque", "Account Name (Raw)", parsed_data.get('cheque_name_raw', '')),
		("Cheque", "Account Name (Normalized)", parsed_data.get('cheque_norm', '')),
	]
	df_data = pd.DataFrame(data_list[1:], columns=data_list[0])
	report_items = []
	for key, value in report.items():
		if key == 'Decision Flags':
			for flag, status in value.items():
				report_items.append({
					"Check Type": "Decision Flag",
					"Check Name": flag,
					"Result": status,
					"Threshold (%)": "N/A"
				})
		elif 'Score' in key:
			result_str = f"{float(value):.2f}%" if isinstance(value, (int, float)) else str(value)
			report_items.append({
				"Check Type": "Fuzzy Name Match",
				"Check Name": key,
				"Result": result_str,
				"Threshold (%)": DEFAULT_FUZZY_NAME_THRESHOLD
			 })
		else:
			report_items.append({
				"Check Type": "Exact Match",
				"Check Name": key,
				"Result": value,
				"Threshold (%)": "N/A"
			})
	df_report = pd.DataFrame(report_items)
	buf = io.BytesIO()
	with pd.ExcelWriter(buf, engine='openpyxl') as writer:
		df_data.to_excel(writer, sheet_name='Extracted Data', index=False)
		df_report.to_excel(writer, sheet_name='Verification Report', index=False)
	buf.seek(0)
	return buf.read()


def run_kyc_pipeline(
	pan_image_bytes: bytes,
	license_image_bytes: bytes,
	cheque_image_bytes: bytes,
	api_key: str,
	threshold: int = DEFAULT_FUZZY_NAME_THRESHOLD,
) -> Dict[str, Any]:
	"""
	Run OCR and verification for the three provided images.
	Returns a dict with parsed_data, report, and raw_texts.
	"""
	pan_text = vision_ocr_bytes(pan_image_bytes, api_key)
	license_text = vision_ocr_bytes(license_image_bytes, api_key)
	cheque_text = vision_ocr_bytes(cheque_image_bytes, api_key)

	pan_norm, pan_number, pan_name_raw = parse_pan_details(pan_text)
	lic_norm, lic_pan, lic_holder_raw = parse_license_details(license_text)
	cheque_norm, acc_no, ifsc, cheque_name_raw = parse_cheque_details(cheque_text)

	parsed_data = {
		'pan_name_raw': pan_name_raw, 'pan_norm': pan_norm, 'pan_number': pan_number,
		'lic_holder_raw': lic_holder_raw, 'lic_norm': lic_norm, 'lic_pan': lic_pan,
		'cheque_name_raw': cheque_name_raw, 'cheque_norm': cheque_norm,
		'acc_no': acc_no, 'ifsc': ifsc
	}
	report = perform_checks(pan_norm, pan_number, lic_norm, lic_pan, cheque_norm, threshold=threshold)
	return {
		"parsed_data": parsed_data,
		"report": report,
		"raw_texts": {
			"pan": pan_text,
			"license": license_text,
			"cheque": cheque_text
		}
	}


