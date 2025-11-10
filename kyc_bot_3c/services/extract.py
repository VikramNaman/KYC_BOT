import re
from typing import Dict, Optional, Tuple, List


PAN_RE = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")
IFSC_RE = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
ACCOUNT_NUM_RE = re.compile(r"\b\d{9,18}\b")
DATE_RE = re.compile(
    r"\b(\d{1,2}[\-/](?:\d{1,2}|[A-Za-z]{3,9})[\-/]\d{2,4}|\d{4}[\-/]\d{1,2}[\-/]\d{1,2})\b"
)


def extract_pan(text: str) -> Optional[str]:
    m = PAN_RE.search(text)
    return m.group(0) if m else None


def extract_ifsc(text: str) -> Optional[str]:
    m = IFSC_RE.search(text)
    return m.group(0) if m else None


def _linewise(text: str) -> List[str]:
    return [ln.strip() for ln in (text or "").splitlines() if ln.strip()]


def extract_account_number(text: str) -> Optional[str]:
    # Prefer numbers near account markers
    lines = _linewise(text)
    markers = ["account", "a/c", "ac no", "account no", "acc no", "account number"]
    for ln in lines:
        if any(m in ln.lower() for m in markers):
            m = ACCOUNT_NUM_RE.search(ln)
            if m:
                return m.group(0)
    # fallback: first plausible long number
    m = ACCOUNT_NUM_RE.search(text)
    return m.group(0) if m else None


def extract_account_name(text: str) -> Optional[str]:
    patterns = [
        r"Account\s*Name\s*[:\-]\s*(.+)",
        r"A/?C\s*Name\s*[:\-]\s*(.+)",
        r"Name\s*of\s*Account\s*[:\-]\s*(.+)",
        r"Payee\s*Name\s*[:\-]\s*(.+)",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            candidate = m.group(1).strip()
            # Trim trailing non-name noise
            candidate = re.split(r"\s{2,}|\s+Branch\b|\bIFSC\b|\bA/c\b", candidate, 1)[0].strip()
            return candidate
    # Sometimes the name is on the line before 'Account No'
    lines = _linewise(text)
    for idx, ln in enumerate(lines):
        if re.search(r"Account\s*(No|Number)", ln, re.IGNORECASE) and idx > 0:
            prev = lines[idx - 1]
            if 2 <= len(prev.split()) <= 5:
                return prev.strip()
    return None


def extract_account_name_from_cheque_text(
    text: str,
    branch: Optional[str] = None,
    ifsc: Optional[str] = None,
    account_number: Optional[str] = None,
) -> Optional[str]:
    # Look for PAY/PAYEE line content
    lines = _linewise(text)
    branch_upper = (branch or "").upper()
    for ln in lines:
        m = re.search(r"\b(PAYEE|PAY)\b\s*[:\-]?\s*(.+)", ln, re.IGNORECASE)
        if m:
            val = m.group(2).strip()
            val = re.sub(r"\b(RUPEES|ONLY)\b.*$", "", val, flags=re.IGNORECASE).strip()
            if 2 <= len(val.split()) <= 6 and val.upper() not in (branch_upper or ""):
                return val
    # If not explicit, pick best uppercase name-like line near account/IFSC markers
    stop_phrases = [
        "KARNATAKA BANK", "KARNATAKA BANK LTD", "INCOME TAX", "RUPEES", "ONLY", "BRANCH",
        "ACCOUNT", "A/C", "IFSC", "MICR", "CHEQUE", "CTS", "PAY", "BEARER", "BANK",
    ]
    if branch_upper:
        stop_phrases.append(branch_upper)
    address_tokens = {"ROAD", "RD", "LAYOUT", "NAGAR", "CIRCLE", "BENGALURU", "BANGALORE", "PIN"}
    candidates: List[str] = []
    # Build index map for context lookups
    idx_map = {i: ln for i, ln in enumerate(lines)}
    # First pass: strong uppercase single/dual word names
    strong_candidates: List[str] = []
    banned_tokens = {
        "PLEASE", "SIGN", "ABOVE", "VALID", "THREE", "MONTHS", "DATE", "INSTRUMENT",
        "PAYABLE", "AT", "PAR", "MULTI", "CITY", "CHEQUE", "RUPEES", "ONLY", "BRANCH",
        "ACCOUNT", "BANK", "LTD", "DIGI", "CIRCLE", "HEAD", "OFFICE", "MANGALURU",
        "CBS", "CANCELLED", "MCC", "SB", "IFSC", "A", "NO", "NUMBER",
    }
    for ln in lines:
        up = re.sub(r"[^A-Z ]", " ", ln.upper()).strip()
        if not up:
            continue
        if any(phr in up for phr in stop_phrases):
            continue
        toks = [t for t in up.split() if t]
        if 1 <= len(toks) <= 3 and all(t.isalpha() for t in toks):
            if not any(tok in address_tokens for tok in toks):
                if not any(tok in banned_tokens for tok in toks):
                    strong_candidates.append(" ".join(toks))
    if strong_candidates:
        # Prefer last single-word candidate if present, else last overall
        single_word = [c for c in strong_candidates if len(c.split()) == 1]
        pick = single_word[-1] if single_word else strong_candidates[-1]
        return pick.title()
    for ln in lines:
        ln_clean = re.sub(r"[^A-Za-z .]", " ", ln).strip()
        if not ln_clean:
            continue
        if any(phr in ln_clean.upper() for phr in stop_phrases):
            continue
        # Prefer lines with Capitalized words (name-like)
        tokens = ln_clean.split()
        if 2 <= len(tokens) <= 6 and all(t[0].isalpha() for t in tokens):
            # Avoid all-lowercase
            if any(t[0].isupper() for t in tokens):
                candidates.append(ln_clean)
    if candidates:
        # Longest reasonable candidate
        candidates.sort(key=lambda s: (-len(s), s))
        return candidates[0]
    # Try context: line above IFSC line or Account No line
    if ifsc:
        for i, ln in idx_map.items():
            if ifsc in ln:
                if i > 0:
                    prev = re.sub(r"[^A-Za-z .]", " ", idx_map.get(i - 1, "")).strip()
                    if prev and prev.upper() not in (branch_upper or "") and 2 <= len(prev.split()) <= 6:
                        return prev
    if account_number:
        for i, ln in idx_map.items():
            if account_number in ln:
                if i > 0:
                    prev = re.sub(r"[^A-Za-z .]", " ", idx_map.get(i - 1, "")).strip()
                    if prev and prev.upper() not in (branch_upper or "") and 2 <= len(prev.split()) <= 6:
                        return prev
    return None


def extract_branch(text: str, ifsc: Optional[str]) -> Optional[str]:
    if ifsc:
        # Look for line containing IFSC and take nearby text
        for ln in _linewise(text):
            if ifsc in ln:
                # Try to capture Branch following word
                m = re.search(r"Branch\s*[:\-]?\s*(.+)", ln, re.IGNORECASE)
                if m:
                    return m.group(1).strip()
        # scan 200 chars around IFSC
        idx = text.find(ifsc)
        if idx != -1:
            window = text[max(0, idx - 120) : idx + 200]
            m2 = re.search(r"Branch\s*[:\-]?\s*([A-Za-z0-9, \-\/]+)", window, re.IGNORECASE)
            if m2:
                return m2.group(1).strip()
    # Look for explicit branch line
    m3 = re.search(r"\bBranch\b\s*[:\-]?\s*(.+)", text, re.IGNORECASE)
    if m3:
        return m3.group(1).strip()
    return None


def extract_date_candidates(text: str) -> List[str]:
    return [m.group(1) for m in DATE_RE.finditer(text or "")]


def extract_kpi_name_from_letter(text: str) -> Optional[str]:
    # Look for explicit markers
    label_patterns = [
        r"\bKPI\s*Name\s*[:\-]\s*([A-Za-z .]+)",
        r"\bKey\s*Person\s*[:\-]\s*([A-Za-z .]+)",
        r"\bKey\s*Person\s*Name\s*[:\-]\s*([A-Za-z .]+)",
        r"\bName\s*[:\-]\s*([A-Za-z .]+)",
        r"\bAuthorized\s*Signatory\s*[:\-]\s*([A-Za-z .]+)",
        r"\bProprietor\s*[:\-]\s*([A-Za-z .]+)",
        r"\bOwner\s*[:\-]\s*([A-Za-z .]+)",
    ]

    def clean_person_name(raw: str) -> str:
        name = raw.strip().strip(':').strip()
        name = re.sub(r"\s{2,}", " ", name)
        # Drop trailing non-name words
        name = re.split(r"\b(Designation|S/o|W/o|D/o|Address|Mobile|Email)\b", name, 1)[0].strip()
        return name

    for pat in label_patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            candidate = clean_person_name(m.group(1))
            if 2 <= len(candidate) <= 60 and any(ch.isalpha() for ch in candidate):
                return candidate

    # Honorific patterns
    honorific = re.search(r"\b(Mr\.?|Mrs\.?|Ms\.?|Shri|Smt\.)\s+([A-Za-z][A-Za-z. ]{1,60})", text)
    if honorific:
        return clean_person_name(honorific.group(2))

    # Heuristic around 'KPI' / 'Key Person' lines: check table headers and neighbors
    lines = _linewise(text)
    # Explicit table header case: 'NAME OF KPI' then next line is the name
    for idx, ln in enumerate(lines):
        if re.search(r"\bNAME\s+OF\s+KPI\b", ln, re.IGNORECASE):
            for j in range(idx + 1, min(idx + 5, len(lines))):
                cand = lines[j].strip()
                # Skip if this looks like PAN/AC/IFSC row
                if re.search(r"\b(PAN|A/C|AC\s*NO|IFSC|IFS\s*CODE|CODE)\b", cand, re.IGNORECASE):
                    continue
                cand_clean = re.sub(r"[^A-Za-z .]", " ", cand).strip()
                toks = [t for t in cand_clean.split() if t]
                if 1 <= len(toks) <= 4 and any(t[0].isupper() for t in toks):
                    return cand_clean.title()
    for idx, ln in enumerate(lines):
        if re.search(r"\b(KPI|Key\s*Person|Key\s*Personnel)\b", ln, re.IGNORECASE):
            # From current line
            tokens = re.findall(r"\b[A-Z][a-zA-Z.]+\b", ln)
            tokens = [t for t in tokens if t.upper() not in {"KPI", "LETTER", "KEY", "PERSON", "INFORMATION"}]
            if 1 <= len(tokens) <= 4:
                return " ".join(tokens)
            # From next line if it looks like a name
            if idx + 1 < len(lines):
                nxt = lines[idx + 1]
                nxt_tokens = re.findall(r"\b[A-Z][a-zA-Z.]+\b", nxt)
                if 1 <= len(nxt_tokens) <= 4:
                    return " ".join(nxt_tokens)

    # Uppercase single/dual word names near 'Signature' or closing lines
    for ln in reversed(lines[-10:]):
        up = re.sub(r"[^A-Z ]", " ", ln.upper()).strip()
        toks = [t for t in up.split() if t]
        if 1 <= len(toks) <= 3 and all(t.isalpha() for t in toks):
            if up not in {"KPI", "LETTER", "KEY PERSON"}:
                return ln.title()
    return None


def extract_licensee_name(text: str) -> Optional[str]:
    patterns = [
        r"Licensee\s*Name\s*[:\-]\s*(.+)",
        r"Licencee\s*Name\s*[:\-]\s*(.+)",
        r"Licensee\s*[:\-]\s*(.+)",
        r"Trade\s*Name\s*[:\-]\s*(.+)",
        r"GST\s*Trade\s*Name\s*[:\-]\s*(.+)",
        r"Name\s*of\s*Licensee\s*[:\-]\s*(.+)",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            val = m.group(1).strip()
            val = re.split(r"\s{2,}|\bAddress\b|\bLicence\b|\bGST\b", val, 1)[0].strip()
            return val
    return None


def extract_bank_details(text: str) -> Dict[str, Optional[str]]:
    ifsc = extract_ifsc(text)
    account_number = extract_account_number(text)
    branch = extract_branch(text, ifsc)
    account_name = extract_account_name(text)
    if account_name is None:
        account_name = extract_account_name_from_cheque_text(text, branch=branch, ifsc=ifsc, account_number=account_number)
    return {
        "account_name": account_name,
        "account_number": account_number,
        "ifsc": ifsc,
        "branch": branch,
    }


def extract_naukar_name(text: str) -> Optional[str]:
    # Common label patterns
    patterns = [
        r"\bEmployee\s*Name\s*[:\-]\s*([A-Za-z .]+)",
        r"\bName\s*of\s*Employee\s*[:\-]\s*([A-Za-z .]+)",
        r"\bName\s*[:\-]\s*([A-Za-z .]+)",
        r"\bWorker\s*Name\s*[:\-]\s*([A-Za-z .]+)",
        r"\bNaukar\s*Nama\s*Name\s*[:\-]\s*([A-Za-z .]+)",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            val = m.group(1).strip()
            val = re.split(r"\s{2,}|\bAddress\b|\bS/o\b|\bW/o\b|\bD/o\b|\bAge\b|\bDOB\b|\bMobile\b", val, 1)[0].strip()
            if 2 <= len(val) <= 60:
                return re.sub(r"\s{2,}", " ", val)

    # Table-style header on separate line
    lines = _linewise(text)
    for idx, ln in enumerate(lines):
        if re.fullmatch(r"(?i)employee\s*name", ln.strip()):
            for j in range(idx + 1, min(idx + 5, len(lines))):
                nxt = lines[j].strip()
                if not nxt:
                    continue
                # Drop honorific prefix with optional comma
                cleaned = re.sub(r"^\s*(Mr\.?|Mrs\.?|Ms\.?|Shri|Smt\.)\s*,?\s*", "", nxt, flags=re.IGNORECASE)
                # Take text up to first comma/semicolon/paren/dash-space/space-digit
                first = re.split(r",|;|\(|-\s|\s\d", cleaned, 1)[0]
                first = re.sub(r"\s{2,}", " ", first)
                # Keep 1-4 tokens
                toks = first.split()
                if 1 <= len(toks) <= 4:
                    return first
            break

    # Heuristic: pick the first clean Title-cased 1-3 token name near the top
    for ln in lines[:15]:
        tokens = re.findall(r"\b[A-Z][a-zA-Z.]+\b", ln)
        if 1 <= len(tokens) <= 3:
            candidate = " ".join(tokens)
            # Avoid labels
            if not re.search(r"\b(Name|Employee|Licensee|KPI|PAN|A/C|IFSC)\b", ln, re.IGNORECASE):
                return candidate
    return None


