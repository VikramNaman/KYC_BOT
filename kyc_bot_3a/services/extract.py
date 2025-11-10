import re
from typing import Dict, Optional, Tuple, List


PAN_RE = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")
# Loose PAN pattern that tolerates whitespace/line breaks between segments
PAN_RE_LOOSE = re.compile(r"\b([A-Z]{5})\s*([0-9]{4})\s*([A-Z])\b")
IFSC_RE = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
ACCOUNT_NUM_RE = re.compile(r"\b\d{9,18}\b")
DATE_RE = re.compile(
    r"\b(\d{1,2}[\-/](?:\d{1,2}|[A-Za-z]{3,9})[\-/]\d{2,4}|\d{4}[\-/]\d{1,2}[\-/]\d{1,2})\b"
)


def extract_pan(text: str) -> Optional[str]:
    m = PAN_RE.search(text)
    if m:
        return m.group(0)
    # Try loose form (handles line-break separated PAN segments)
    m2 = PAN_RE_LOOSE.search(text)
    if m2:
        return "".join(m2.groups())
    # Token-window heuristic: five letters token then a 4digits+letter token later
    toks = [t for t in re.findall(r"[A-Za-z0-9]+", text)]
    for i, tok in enumerate(toks):
        if re.fullmatch(r"[A-Z]{5}", tok):
            for j in range(i + 1, min(i + 12, len(toks))):
                if re.fullmatch(r"\d{4}[A-Z]", toks[j]):
                    return tok + toks[j]
    return None


def extract_ifsc(text: str) -> Optional[str]:
    m = IFSC_RE.search(text)
    return m.group(0) if m else None


def _linewise(text: str) -> List[str]:
    return [ln.strip() for ln in (text or "").splitlines() if ln.strip()]


def _clean_name_value(raw: str) -> str:
    name = re.sub(r"\s{2,}", " ", (raw or "").strip())
    # Trim trailing common tokens that are not part of names
    name = re.split(r"\b(PAN|A/C|AC\s*NO|ACCOUNT\s*NO|IFSC|IFS\s*CODE|CODE|BRANCH|BANK\s*NAME|BANK)\b", name, 1)[0].strip()
    # Keep a reasonable number of tokens with alphabetic characters
    tokens = [t for t in re.findall(r"[A-Za-z.]+", name) if t]
    if not tokens:
        return ""
    if len(tokens) > 6:
        tokens = tokens[:6]
    return re.sub(r"\s{2,}", " ", " ".join(tokens)).title()


def _find_name_near_label(text: str, label_regex: str) -> Optional[str]:
    """Generic extractor: value after label (colon/space), or on the next/prev line.

    Designed to handle cases like:
    - "Name: John Doe"
    - "Name" on one line and the value on the next line
    - Value appears on the line above when label is on next line in tables
    """
    lines = _linewise(text)
    for idx, ln in enumerate(lines):
        # Direct inline value after label
        m = re.search(label_regex + r"\s*[:\-]\s*(.+)$", ln, re.IGNORECASE)
        if m:
            candidate = _clean_name_value(m.group(1))
            if candidate:
                return candidate
        # Label alone on the line; take next non-empty line as value
        if re.fullmatch(label_regex, ln.strip(), re.IGNORECASE):
            for j in range(idx + 1, min(idx + 4, len(lines))):
                cand = _clean_name_value(lines[j])
                if cand:
                    return cand
        # Label occurs with no colon; try token after label
        m2 = re.search(label_regex + r"\s+([A-Za-z.].+)$", ln, re.IGNORECASE)
        if m2:
            cand = _clean_name_value(m2.group(1))
            if cand:
                return cand
        # Value above label in some table layouts
        if re.search(label_regex + r"\b", ln, re.IGNORECASE) and idx > 0:
            cand = _clean_name_value(lines[idx - 1])
            if cand:
                return cand
    return None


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
    # Generic label-neighbor extraction (avoid picking 'Bank Name')
    cand = _find_name_near_label(text, r"(Account\s*Name|A/?C\s*Name|Payee\s*Name)")
    if cand and cand.upper() not in {"BANK", "BANK NAME"}:
        return cand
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
        "AND",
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
        norm = _normalize_compact_person_token(pick)
        return norm or pick.title()
    # Second pass: bottom-region all-caps single token like 'ANILTN'
    for ln in lines[-12:]:
        up = re.sub(r"[^A-Z]", "", ln.upper()).strip()
        if 5 <= len(up) <= 20 and up.isalpha():
            if up not in {"RUPEES", "ONLY"}:
                norm = _normalize_compact_person_token(up)
                return norm or up.title()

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
        pick2 = candidates[0]
        norm = _normalize_compact_person_token(pick2)
        return norm or pick2
    # Try context: line above IFSC line or Account No line
    if ifsc:
        for i, ln in idx_map.items():
            if ifsc in ln:
                if i > 0:
                    prev = re.sub(r"[^A-Za-z .]", " ", idx_map.get(i - 1, "")).strip()
                    if prev and prev.upper() not in (branch_upper or "") and 2 <= len(prev.split()) <= 6:
                        norm = _normalize_compact_person_token(prev)
                        return norm or prev
    if account_number:
        for i, ln in idx_map.items():
            if account_number in ln:
                if i > 0:
                    prev = re.sub(r"[^A-Za-z .]", " ", idx_map.get(i - 1, "")).strip()
                    if prev and prev.upper() not in (branch_upper or "") and 2 <= len(prev.split()) <= 6:
                        norm = _normalize_compact_person_token(prev)
                        return norm or prev
    return None


def _normalize_compact_person_token(name: str) -> Optional[str]:
    """Normalize compact uppercase name tokens like 'ANILTN' -> 'T N Anil'.

    - Operates on alpha-only strings, ignoring other chars
    - Splits into trailing 2-3 initials + leading name if plausible
    - Returns Title-cased name with spaced initials, else None if not applicable
    """
    if not name:
        return None
    up = re.sub(r"[^A-Z]", "", name.upper())
    if len(up) < 5 or not up.isalpha():
        return None
    banned = {"BANK", "HDFC", "KARNATAKA", "SBI", "RUPEES", "ONLY"}
    if up in banned:
        return None
    for k in (3, 2):
        if len(up) - k >= 3:
            main = up[:-k]
            initials = up[-k:]
            if main.isalpha() and initials.isalpha():
                initials_str = " ".join(list(initials))
                return f"{initials_str} {main.title()}"
    return None


def extract_bank_name(text: str) -> Optional[str]:
    """Extract bank name from cheque text."""
    lines = _linewise(text)
    best: Optional[str] = None
    for ln in lines:
        up = ln.upper()
        if "BANK" in up and "BANK NAME" not in up:
            # Strip trailing address
            cand = re.split(r"\bBRANCH\b|IFSC|MICR|RTGS|NEFT|ROAD|DIST|PIN|KARNATAKA|KODAGU|VIRAJPET", up, 1)[0].strip()
            cand = re.sub(r"\s{2,}", " ", cand)
            # Prefer lines with LTD
            if "BANK LTD" in cand or "BANK LIMITED" in cand:
                return cand.title()
            if not best:
                best = cand.title()
    return best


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


def extract_validity_range_en(text_en: str) -> Optional[Dict[str, str]]:
    """Extract a validity start/end date range from English Naukar Nama text.

    We look for two dates that appear close to each other (in the same line or
    consecutive lines) around the conditions sentence, but fall back to the first
    two dates in the document if necessary.
    """
    lines = _linewise(text_en)
    pairs: List[Tuple[str, str]] = []
    # First pass: same line pairs
    for ln in lines:
        ds = extract_date_candidates(ln)
        if len(ds) >= 2:
            pairs.append((ds[0], ds[1]))
    # Second pass: consecutive lines
    if not pairs:
        for i in range(len(lines) - 1):
            a = extract_date_candidates(lines[i])
            b = extract_date_candidates(lines[i + 1])
            if a and b:
                pairs.append((a[0], b[0]))
                break
    # Fallback: first two in the whole text
    if not pairs:
        all_ds = extract_date_candidates(text_en)
        if len(all_ds) >= 2:
            pairs.append((all_ds[0], all_ds[1]))
    if not pairs:
        return None
    start, end = pairs[0]
    return {"start": start, "end": end}


def extract_kpi_name_from_letter(text: str) -> Optional[str]:
    # Prefer table/structural extraction first
    specific_label_patterns = [
        r"\bKPI\s*Name\s*[:\-]\s*([A-Za-z .]+)",
        r"\bKey\s*Person\s*[:\-]\s*([A-Za-z .]+)",
        r"\bKey\s*Person\s*Name\s*[:\-]\s*([A-Za-z .]+)",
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

    # Try explicit, KPI-specific labels (avoid generic 'Name' to skip 'Group Name', 'Bank Name', etc.)
    def strip_trailing_pan_letters(name: str) -> str:
        toks = [t for t in name.split() if t]
        if toks and re.fullmatch(r"[A-Za-z]{5}", toks[-1]):
            toks = toks[:-1]
        return re.sub(r"\s{2,}", " ", " ".join(toks)).strip()

    for pat in specific_label_patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            candidate = clean_person_name(m.group(1))
            if 2 <= len(candidate) <= 60 and any(ch.isalpha() for ch in candidate):
                return strip_trailing_pan_letters(candidate)

    # Honorific patterns
    honorific = re.search(r"\b(Mr\.?|Mrs\.?|Ms\.?|Shri|Smt\.)\s+([A-Za-z][A-Za-z. ]{1,60})", text)
    if honorific:
        return clean_person_name(honorific.group(2))

    # Heuristic around 'KPI' / 'Key Person' lines: check table headers and neighbors
    lines = _linewise(text)
    # Explicit table header case: 'NAME OF KPI' then following lines contain the name
    for idx, ln in enumerate(lines):
        if re.search(r"\bNAME\s+OF\s+KPI\b", ln, re.IGNORECASE):
            # Look up to 12 lines to allow multi-column headers before the row content
            window_lines = lines[idx + 1 : min(idx + 12, len(lines))]
            # First, try a combined window to catch PAN split across lines
            combined = " ".join(window_lines)
            mwin = PAN_RE_LOOSE.search(combined)
            if mwin:
                start = mwin.start()
                left = combined[:start]
                left = re.sub(r"[^A-Za-z .]", " ", left).strip()
                toks = [t for t in left.split() if t]
                if toks:
                    name_tokens: List[str] = [t for t in toks if re.fullmatch(r"[A-Za-z.]+", t)]
                    if name_tokens:
                        pick = " ".join(name_tokens[-4:])
                        return strip_trailing_pan_letters(re.sub(r"\s{2,}", " ", pick).title())
            # Heuristic: PAN letters token then later a 4digits+letter token
            toks = [t for t in re.findall(r"[A-Za-z0-9]+", combined)]
            for i, tok in enumerate(toks):
                if re.fullmatch(r"[A-Z]{5}", tok):
                    for j in range(i + 1, min(i + 8, len(toks))):
                        if re.fullmatch(r"\d{4}[A-Z]", toks[j]):
                            # Build a pseudo-PAN and take left side before first token
                            first = tok
                            jpos = combined.find(toks[j])
                            ipos = combined.find(first)
                            left = combined[:ipos]
                            left = re.sub(r"[^A-Za-z .]", " ", left).strip()
                            name_tokens = [t for t in left.split() if re.fullmatch(r"[A-Za-z.]+", t)]
                            if name_tokens:
                                pick = " ".join(name_tokens[-4:])
                                return strip_trailing_pan_letters(re.sub(r"\s{2,}", " ", pick).title())
            # New heuristic: if a line contains IFSC or a long account number, take the leading name-like tokens
            for j in range(idx + 1, min(idx + 12, len(lines))):
                cand_line = lines[j].strip()
                if not cand_line:
                    continue
                has_ifsc = bool(IFSC_RE.search(cand_line))
                has_long_num = bool(re.search(r"\b\d{9,18}\b", cand_line))
                if has_ifsc or has_long_num:
                    # Take prefix before numbers/IFSC/bank markers
                    prefix = re.split(r"\b(\d{3,}|IFSC|IFS\s*CODE|A/C|AC\s*NO|PAN|BANK)\b", cand_line, 1, flags=re.IGNORECASE)[0]
                    prefix = re.sub(r"[^A-Za-z .]", " ", prefix).strip()
                    tokens2 = [t for t in prefix.split() if re.fullmatch(r"[A-Za-z.]+", t)]
                    if 1 <= len(tokens2) <= 6:
                        pick = " ".join(tokens2[-4:])
                        if any(ch.isalpha() for ch in pick):
                            return strip_trailing_pan_letters(re.sub(r"\s{2,}", " ", pick).title())
            for j in range(idx + 1, min(idx + 12, len(lines))):
                cand = lines[j].strip()
                # If the row line contains PAN, take the text before PAN as KPI name
                m_pan = PAN_RE.search(cand) or PAN_RE_LOOSE.search(cand)
                if m_pan:
                    left = cand[: m_pan.start()]
                    left = re.sub(r"[^A-Za-z .]", " ", left).strip()
                    # Prefer last 1-4 title-casable tokens
                    toks = [t for t in left.split() if t]
                    if 1 <= len(toks) <= 6:
                        # Take last contiguous alpha tokens (avoid trailing labels)
                        name_tokens: List[str] = []
                        for tok in toks:
                            if re.fullmatch(r"[A-Za-z.]+", tok):
                                name_tokens.append(tok)
                        if name_tokens:
                            # Use last 1-4 tokens as name
                            pick = " ".join(name_tokens[-4:])
                            return strip_trailing_pan_letters(re.sub(r"\s{2,}", " ", pick).title())
                # Skip obvious column header lines
                if re.search(r"\b(PAN|A/C|AC\s*NO|IFSC|IFS\s*CODE|CODE|BANK\s*NAME|BANK)\b", cand, re.IGNORECASE):
                    continue
                cand_clean = re.sub(r"[^A-Za-z .]", " ", cand).strip()
                toks = [t for t in cand_clean.split() if t]
                if 1 <= len(toks) <= 4 and any(t[0].isupper() for t in toks):
                    return cand_clean.title()
    # As a last resort, check nearby lines containing 'KPI' tokens
    for idx, ln in enumerate(lines):
        if re.search(r"\b(KPI|Key\s*Person|Key\s*Personnel)\b", ln, re.IGNORECASE):
            # From current line
            tokens = re.findall(r"\b[A-Z][a-zA-Z.]+\b", ln)
            tokens = [t for t in tokens if t.upper() not in {"KPI", "LETTER", "KEY", "PERSON", "INFORMATION"}]
            if 1 <= len(tokens) <= 4:
                return strip_trailing_pan_letters(" ".join(tokens))
            # From next line if it looks like a name
            if idx + 1 < len(lines):
                nxt = lines[idx + 1]
                nxt_tokens = re.findall(r"\b[A-Z][a-zA-Z.]+\b", nxt)
                if 1 <= len(nxt_tokens) <= 4:
                    return strip_trailing_pan_letters(" ".join(nxt_tokens))
    # Generic label-neighbor near 'Name' inside KPI context (but avoid 'Bank Name', 'Group Name')
    generic = _find_name_near_label(text, r"(KPI\s*Name|Key\s*Person(?:\s*Name)?|Name)")
    if generic and generic.upper() not in {"BANK", "BANK NAME", "GROUP", "GROUP NAME"}:
        return strip_trailing_pan_letters(generic)

    # Uppercase single/dual word names near 'Signature' or closing lines
    for ln in reversed(lines[-10:]):
        up = re.sub(r"[^A-Z ]", " ", ln.upper()).strip()
        toks = [t for t in up.split() if t]
        if 1 <= len(toks) <= 3 and all(t.isalpha() for t in toks):
            if up not in {"KPI", "LETTER", "KEY PERSON"}:
                return strip_trailing_pan_letters(ln.title())
    return None


def extract_pan_holder_name(text: str) -> Optional[str]:
    """Extract the name printed on a PAN card image text.

    Heuristics:
    - Look for the section between 'INCOME TAX DEPARTMENT' and 'Permanent Account Number'
    - Pick the first line in that region that looks like a person name (2-4 tokens, mostly letters)
    - Prefer all-uppercase tokens but return Title-case value
    """
    lines = _linewise(text)
    start_idx = 0
    end_idx = len(lines)
    for i, ln in enumerate(lines):
        if re.search(r"INCOME\s*TAX\s*DEPARTMENT", ln, re.IGNORECASE):
            start_idx = i + 1
            break
    for i in range(start_idx, len(lines)):
        if re.search(r"Permanent\s*Account\s*Number", lines[i], re.IGNORECASE):
            end_idx = i
            break
    region = lines[start_idx:end_idx]
    # Scan for the first plausible name line
    for ln in region:
        if re.search(r"\b(GOVT|GOVERNMENT|OF|INDIA|DEPARTMENT|INCOME|TAX|DOB|DATE|FATHER|MOTHER)\b", ln, re.IGNORECASE):
            continue
        # Avoid obvious numeric lines
        if re.search(r"\d", ln):
            continue
        tokens = re.findall(r"\b[A-Za-z][A-Za-z.]+\b", ln)
        if 1 <= len(tokens) <= 4:
            name = " ".join(tokens)
            return name
    return None


def extract_licensee_name(text: str) -> Optional[str]:
    patterns = [
        r"Licensee\s*Name\s*[:\-]\s*(.+)",
        r"Licencee\s*Name\s*[:\-]\s*(.+)",
        r"Licensee\s*[:\-]\s*(.+)",
        r"Trade\s*Name\s*[:\-]\s*(.+)",
        r"GST\s*Trade\s*Name\s*[:\-]\s*(.+)",
        r"Name\s*of\s*Licensee\s*[:\-]\s*(.+)",
        r"Name\s*of\s*Licence\s*Holder\s*[:\-]\s*(.+)",
        r"Name\s*of\s*License\s*Holder\s*[:\-]\s*(.+)",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            val = m.group(1).strip()
            val = re.split(r"\s{2,}|\bAddress\b|\bLicence\b|\bLicense\b|\bGST\b", val, 1)[0].strip()
            # Guard: avoid returning label text itself like 'Address Of Licence Holder'
            if re.search(r"(?i)\bAddress\s+Of\s+Licen[cs]e\s+Holder\b", val):
                continue
            if re.fullmatch(r"(?i)Address", val):
                continue
            return _normalize_person_name(val)
    # Try generic neighbor extraction using label variants
    cand = _find_name_near_label(text, r"(Licensee\s*Name|Licencee\s*Name|Trade\s*Name|GST\s*Trade\s*Name|Name\s*of\s*Licensee|Name\s*of\s*Licence\s*Holder|Name\s*of\s*License\s*Holder)")
    if cand and not re.search(r"(?i)\bAddress(\s+Of\s+Licen[cs]e\s+Holder)?\b", cand):
        return _normalize_person_name(cand)
    return None


def extract_licensee_name_from_licence(text: str) -> Optional[str]:
    """Context-aware licensee name extraction for Excise Licence pages.

    Heuristics:
    - Prefer explicit patterns already handled by extract_licensee_name.
    - If the document mentions Licence/License or FORM CL, allow generic 'Name' label.
    - Fallback: honorific-based capture (Shri/Sri/Mr/Smt) near the top portion.
    """
    # Licence context check
    is_lic = bool(re.search(r"\b(Licen[cs]e|FORM\s*CL)\b", text, re.IGNORECASE))
    lines = _linewise(text)
    if is_lic:
        # Generic 'Name' label – scan ahead for a plausible person name (skip other labels)
        for idx, ln in enumerate(lines):
            if re.fullmatch(r"(?i)(name|name\s*of\s*licen[cs]e\s*holder)", ln.strip()):
                for j in range(idx + 1, min(idx + 12, len(lines))):
                    raw = lines[j].lstrip(":- ")
                    up = raw.upper()
                    if re.search(r"\b(ADDRESS|REGISTER|NUMBER|EXCISE|YEAR|FORM|CL)\b", up):
                        continue
                    # Honorific pattern
                    m = re.search(r"\b(Shri\.?|Sri\-?|Mr\.?|Smt\.?)\s*([A-Za-z][A-Za-z .\-]{1,60})", raw)
                    if m:
                        val = m.group(2).strip()
                        val = re.split(r"\s{2,}|,|;|\(|\bAddress\b|\bLicence\b|\bRegister\b", val, 1)[0].strip()
                        if val:
                            return _normalize_person_name(val)
                    # Title-cased tokens heuristic (2-6 tokens)
                    tokens = re.findall(r"\b[A-Z][a-zA-Z.]+\b", raw)
                    if 2 <= len(tokens) <= 6:
                        cand = " ".join(tokens)
                        if cand and not re.search(r"\b(Address|Register|Number)\b", cand, re.IGNORECASE):
                            return _normalize_person_name(cand)
                break
    # Honorific fallback near the top
    head = "\n".join(lines[:40])
    m = re.search(r"\b(Shri\.?|Sri\-?|Mr\.?|Smt\.?)\s*([A-Za-z][A-Za-z .\-]{1,60})", head)
    if m:
        val = m.group(2).strip()
        val = re.split(r"\s{2,}|,|;|\(|\bAddress\b|\bLicence\b|\bRegister\b|\bExcise\b|\bYear\b", val, 1)[0].strip()
        val = re.sub(r"\s{2,}", " ", val)
        if val:
            return _normalize_person_name(val)
    # Fallback to standard extractor, with guard against label-like captures
    name = extract_licensee_name(text)
    if name and not re.search(r"\b(Address|Register|Number|Licence|License|Holder)\b", name, re.IGNORECASE):
        return _normalize_person_name(name)
    return None


def _normalize_person_name(raw: str) -> str:
    """Normalize person names: strip honorifics, hyphens, extra punctuation and collapse spaces.

    Example: 'Sri- T - A- Narayana' -> 'T A Narayana'
    """
    if not raw:
        return ""
    s = raw.strip()
    # Remove leading honorific(s)
    s = re.sub(r"^(?i)\s*(Shri\.?|Sri\-?|Mr\.?|Mrs\.?|Ms\.?|Smt\.?)\s*", "", s)
    # Replace hyphens and multiple separators with single spaces
    s = re.sub(r"[-_/]+", " ", s)
    # Keep only name-like tokens (letters and dots)
    tokens = re.findall(r"[A-Za-z.]+", s)
    if not tokens:
        return s.strip()
    # Title-case words; keep single-letter initials uppercase
    norm_tokens: List[str] = []
    for t in tokens:
        if len(t) == 1 or (len(t) == 2 and t.endswith(".")):
            norm_tokens.append(t.upper().replace(".", ""))
        else:
            norm_tokens.append(t.title())
    # Merge consecutive single-letter initials with spaces (no dots)
    return re.sub(r"\s{2,}", " ", " ".join(norm_tokens)).strip()


def extract_bank_details(text: str) -> Dict[str, Optional[str]]:
    ifsc = extract_ifsc(text)
    account_number = extract_account_number(text)
    branch = extract_branch(text, ifsc)
    account_name = extract_account_name(text)
    if account_name is None:
        account_name = extract_account_name_from_cheque_text(text, branch=branch, ifsc=ifsc, account_number=account_number)
    bank_name = extract_bank_name(text)
    # Fallback: infer bank by IFSC prefix
    if (not bank_name) and ifsc:
        prefix = ifsc[:4].upper()
        ifsc_bank_map = {
            "HDFC": "HDFC Bank Ltd",
            "ICIC": "ICICI Bank Ltd",
            "SBIN": "State Bank of India",
            "KARB": "Karnataka Bank Ltd",
            "CNRB": "Canara Bank",
            "UTIB": "Axis Bank",
            "PUNB": "Punjab National Bank",
            "UBIN": "Union Bank of India",
            "YESB": "Yes Bank",
            "RATN": "RBL Bank",
            "IDFB": "IDFC First Bank",
            "INDB": "IndusInd Bank",
            "BKID": "Bank of India",
            "BARB": "Bank of Baroda",
        }
        bank_name = ifsc_bank_map.get(prefix)
    # Normalize obvious OCR mangles using fuzzy match if available
    try:
        if bank_name:
            from rapidfuzz import process  # type: ignore
            choices = [
                "HDFC Bank Ltd", "ICICI Bank Ltd", "State Bank of India", "Karnataka Bank Ltd",
                "Canara Bank", "Axis Bank", "Punjab National Bank", "Union Bank of India",
                "Yes Bank", "RBL Bank", "IDFC First Bank", "IndusInd Bank", "Bank of India",
                "Bank of Baroda",
            ]
            best = process.extractOne(bank_name, choices, score_cutoff=80)
            if best and best[0]:
                bank_name = best[0]
    except Exception:
        pass
    return {
        "account_name": account_name,
        "account_number": account_number,
        "ifsc": ifsc,
        "branch": branch,
        "bank_name": bank_name,
    }


def extract_naukar_name(text: str) -> Optional[str]:
    # Common label patterns
    patterns = [
        r"\bEmployee\s*Name\s*[:\-]\s*([A-Za-z .]+)",
        r"\bName\s*of\s*Employee\s*[:\-]\s*([A-Za-z .]+)",
        r"\bName\s*[:\-]\s*([A-Za-z .]+)",
        r"\bWorker\s*Name\s*[:\-]\s*([A-Za-z .]+)",
        r"\bNaukar\s*Nama\s*Name\s*[:\-]\s*([A-Za-z .]+)",
        # Kannada label variants (best-effort)
        r"(?u)\bಹೆಸರು\s*[:\-]?\s*([^\n,0-9]{2,60})",
        r"(?u)\bಉದ್ಯೋಗಿ\s*ಹೆಸರು\s*[:\-]?\s*([^\n,0-9]{2,60})",
        r"(?u)\bಶ್ರೀ\.?\s*([^\n,0-9]{2,60})",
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
    # Enumerated line heuristic: lines like '1. Name ...' or '1) Shri <name>'
    for ln in lines:
        mnum = re.match(r"^\s*\d+\s*[\).:-]?\s*(.+)$", ln)
        if mnum:
            rest = mnum.group(1)
            # Remove leading honorifics
            rest = re.sub(r"^(Shri\.?|Mr\.?|Ms\.?|Smt\.?)\s*", "", rest, flags=re.IGNORECASE)
            # Cut at relationship/age/address markers early
            rest = re.split(r"\b(bin|s/o|d/o|w/o|age|address)\b", rest, 1, flags=re.IGNORECASE)[0]
            # Drop after comma/semicolon/paren/dash-space/space-digit
            rest = re.split(r",|;|\(|-\s|\s\d", rest, 1)[0]
            # Clean multiple spaces
            rest = re.sub(r"\s{2,}", " ", rest).strip()
            # Take first 1-4 tokens that look name-like (letters and dots)
            tokens = re.findall(r"[A-Za-z][A-Za-z.]+", rest)
            if tokens:
                cand = " ".join(tokens[:4])
                if len(cand) >= 2:
                    return cand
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
    header_stop = {"GOVERNMENT", "KARNATAKA", "EXCISE", "DEPARTMENT", "FORM", "CL"}
    for ln in lines[:15]:
        # Skip noisy lines with digits, slashes or colons
        if re.search(r"[:/0-9]", ln):
            continue
        tokens = re.findall(r"\b[A-Z][a-zA-Z.]+\b", ln)
        if 1 <= len(tokens) <= 3:
            candidate = " ".join(tokens)
            up = re.sub(r"[^A-Z ]", " ", candidate.upper()).strip()
            # Avoid labels and header boilerplate
            if re.search(r"\b(Name|Employee|Licensee|KPI|PAN|A/C|IFSC)\b", ln, re.IGNORECASE):
                continue
            if any(tok in header_stop for tok in up.split()):
                continue
            return candidate
    return None


# Naukar Nama helpers (English translation oriented)
def extract_naukar_employees_en(text_en: str) -> List[str]:
    """Extract a list of employee names from translated Naukar Nama text.

    Heuristics:
    - Look for the section header like 'Details of employees approved'
    - Parse enumerated lines starting with 1./2./3. and capture name up to 'bin'/'s/o'/'age'/'address'
    - Allow honorifics like 'Shri.', 'Mr.'
    """
    lines = _linewise(text_en)
    # Prefer starting after details header if present; else scan entire doc
    start_idx = 0
    for idx, ln in enumerate(lines):
        if re.search(r"details\s+of\s+employees", ln, re.IGNORECASE):
            start_idx = idx
            break
    scan_lines = lines[start_idx:]
    if not scan_lines:
        scan_lines = lines
    employees: List[str] = []
    for ln in scan_lines:
        m = re.match(r"^\s*\d+\s*[\).:-]?\s*(.+)$", ln)
        if not m:
            continue
        rest = m.group(1)
        # Remove leading honorifics
        rest = re.sub(r"^(Shri\.?|Mr\.?|Ms\.?)\s*", "", rest, flags=re.IGNORECASE)
        # Cut at relationship/age/address markers
        rest = re.split(r"\b(bin|s/o|d/o|w/o|age|address)\b", rest, 1, flags=re.IGNORECASE)[0]
        rest = re.sub(r"\s{2,}", " ", rest).strip()
        # Keep name-like tokens only
        tokens = re.findall(r"[A-Za-z][A-Za-z.]+", rest)
        if not tokens:
            continue
        cand = " ".join(tokens[:6])
        # Sanity check: drop if this clearly looks like place-only words
        if len(cand) >= 2:
            employees.append(cand)
    # De-duplicate in order
    out: List[str] = []
    seen = set()
    for n in employees:
        k = n.lower()
        if k in seen:
            continue
        seen.add(k)
        out.append(n)
    return out


def extract_licensee_from_naukar_en(text_en: str) -> Optional[str]:
    """Best-effort licensee name extraction from Naukar Nama English text.

    We scan the first part before the employee details and look for 'Shri./Mr.' patterns.
    """
    lines = _linewise(text_en)
    stop_idx = len(lines)
    for idx, ln in enumerate(lines):
        if re.search(r"details\s+of\s+employees", ln, re.IGNORECASE):
            stop_idx = idx
            break
    head = "\n".join(lines[:stop_idx])
    m = re.search(r"\b(Shri\.?|Mr\.?|Ms\.?)\s*([A-Za-z][A-Za-z .]{1,60})\b", head)
    if m:
        name = m.group(2).strip()
        name = re.split(r",|;|\(|\bNo\b|\bSurvey\b|\bage\b|\bAddress\b", name, 1)[0].strip()
        return re.sub(r"\s{2,}", " ", name)
    return None

