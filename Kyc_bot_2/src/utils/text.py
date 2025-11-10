import re
import unicodedata
from typing import Dict, Iterable, List, Optional, Sequence, Tuple


def normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def strip_accents(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)
    )


def normalize_name(text: str) -> str:
    text = strip_accents(text)
    text = text.upper()
    text = re.sub(r"[^A-Z0-9 &.]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def alpha_ratio(text: str) -> float:
    if not text:
        return 0.0
    letters = sum(1 for c in text if c.isalpha() or c.isspace())
    return letters / max(len(text), 1)


def looks_like_name(text: str) -> bool:
    u = normalize_name(text)
    if not u:
        return False
    bad_terms = [
        "INCOME TAX",
        "GOVERNMENT",
        "GOVT",
        "INDIA",
        "DEPARTMENT",
        "FATHER",
        "MOTHER",
        "PARENT",
        "PARENTS",
        "SON",
        "DAUGHTER",
        "S/O",
        "D/O",
        "W/O",
        "GENDER",
        "SEX",
        "MALE",
        "FEMALE",
        "DOB",
        "BIRTH",
        "PERMANENT ACCOUNT",
        "PAN",
        "SIGNATURE",
        "ADDRESS",
        "IFSC",
        "BANK",
        "BRANCH",
        "CHEQUE",
        "MICR",
        "ACCOUNT",
        "NO.",
        "NUMBER",
        "DATE",
        "BREAST",
        "PLEASE",
        "SIGN",
        # Excise generic words
        "ALCOHOL",
        "PERCENT",
        "BEER",
        "WINE",
        "LIQUOR",
        "SPIRIT",
        "SALE",
        "RETAIL",
        "WHOLESALE",
        "RULE",
        "SECTION",
        "HOTEL",
        "BOARDING",
        "RESTAURANT",
        "REFRESHMENT",
        "SCANNED",
        "SCANNER",
        "ADOBE",
        "CAMSCANNER",
        "OKEN",
    ]
    if any(t in u for t in bad_terms):
        return False
    if "/" in text or ":" in text:
        return False
    return alpha_ratio(text) >= 0.6 and 3 <= len(u) <= 60


def iter_lines(text: str) -> Iterable[str]:
    for raw in text.splitlines():
        yield raw.strip()


def find_first_matching_line(text: str, patterns: Sequence[re.Pattern[str]]) -> Optional[str]:
    for line in iter_lines(text):
        for pat in patterns:
            if pat.search(line):
                return line
    return None


def find_all_matching_lines(text: str, patterns: Sequence[re.Pattern[str]]) -> List[str]:
    hits: List[str] = []
    for line in iter_lines(text):
        for pat in patterns:
            if pat.search(line):
                hits.append(line)
                break
    return hits


def extract_key_value_candidates(text: str) -> Dict[str, str]:
    result: Dict[str, str] = {}
    for line in iter_lines(text):
        if ":" in line:
            parts = [p.strip() for p in line.split(":", 1)]
            if len(parts) == 2 and parts[0] and parts[1]:
                result[parts[0]] = parts[1]
        elif "-" in line:
            # Common alt delimiter
            parts = [p.strip() for p in line.split("-", 1)]
            if len(parts) == 2 and len(parts[0]) <= 28 and parts[0] and parts[1]:
                result[parts[0]] = parts[1]
    return result


def extract_by_label(
    text: str, labels: Sequence[str], fallback_patterns: Optional[Sequence[re.Pattern[str]]] = None
) -> Optional[str]:
    kv = extract_key_value_candidates(text)
    label_map = {normalize_name(k): v for k, v in kv.items()}
    for label in labels:
        key = normalize_name(label)
        if key in label_map:
            return label_map[key]
    if fallback_patterns:
        match_line = find_first_matching_line(text, list(fallback_patterns))
        if match_line:
            return match_line
    return None


def extract_pan_candidates(text: str) -> List[str]:
    pan_re = re.compile(r"\b([A-Z]{5}\d{4}[A-Z])\b")
    return [m.group(1) for m in pan_re.finditer(text)]


def normalize_pan_candidate(raw: str) -> Optional[str]:
    """Attempt to correct common OCR confusions for PAN format AAAAA9999A.
    Returns a normalized PAN if confidently fixable, else None.
    """
    if not raw:
        return None
    token = re.sub(r"[^A-Z0-9]", "", strip_accents(raw.upper()))
    # Find any 10-length segment
    for i in range(0, max(0, len(token) - 9)):
        seg = token[i : i + 10]
        if len(seg) != 10:
            continue
        chars = list(seg)
        # Repair letters in positions 0-4,9
        for idx in [0, 1, 2, 3, 4, 9]:
            c = chars[idx]
            if c.isdigit():
                if c == "0":
                    chars[idx] = "O"
                elif c == "1":
                    chars[idx] = "I"
                elif c == "5":
                    chars[idx] = "S"
                elif c == "8":
                    chars[idx] = "B"
        # Repair digits in positions 5-8
        for idx in [5, 6, 7, 8]:
            c = chars[idx]
            if c.isalpha():
                if c == "O":
                    chars[idx] = "0"
                elif c == "I":
                    chars[idx] = "1"
                elif c == "S":
                    chars[idx] = "5"
                elif c == "B":
                    chars[idx] = "8"
                elif c == "Z":
                    # Rarely Z mistaken; treat as 2
                    chars[idx] = "2"
        fixed = "".join(chars)
        if re.fullmatch(r"[A-Z]{5}\d{4}[A-Z]", fixed):
            return fixed
    return None


def find_pan_by_label(text: str) -> Optional[str]:
    """Extract PAN specifically from a labeled context like 'PAN : XXXXX'.
    Applies normalization to fix OCR errors.
    """
    for line in iter_lines(text):
        u = normalize_name(line)
        if "PAN" in u:
            # capture after ':' or '-' or space
            m = re.search(r"PAN\s*[:\-]?\s*([A-Z0-9\s]+)$", line, re.I)
            if m:
                cand = m.group(1).strip()
                # try direct match first
                m2 = re.search(r"([A-Z]{5}\d{4}[A-Z])", cand)
                if m2:
                    return m2.group(1)
                # try normalization
                fixed = normalize_pan_candidate(cand)
                if fixed:
                    return fixed
    return None


def extract_gstin_candidates(text: str) -> List[str]:
    gst_re = re.compile(r"\b(\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9])\b")
    return [m.group(1) for m in gst_re.finditer(text)]


def extract_ifsc_candidates(text: str) -> List[str]:
    ifsc_re = re.compile(r"\b([A-Z]{4}0[A-Z0-9]{6})\b")
    return [m.group(1) for m in ifsc_re.finditer(text)]


def extract_account_numbers(text: str) -> List[str]:
    # Heuristic: 9-20 consecutive digits often represent account numbers
    acc_re = re.compile(r"\b(\d{9,20})\b")
    return [m.group(1) for m in acc_re.finditer(text)]


