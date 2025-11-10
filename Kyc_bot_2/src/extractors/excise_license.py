import re
from dataclasses import dataclass, field
from typing import List, Optional

from ..utils.text import (
    extract_by_label,
    extract_pan_candidates,
    normalize_name,
    looks_like_name,
    find_pan_by_label,
    normalize_pan_candidate,
)


@dataclass
class ExciseLicenseData:
    license_number: Optional[str]
    licensee_name: Optional[str]
    pan_in_document: List[str] = field(default_factory=list)
    validity_text: Optional[str] = None


def extract_excise_license(text: str) -> ExciseLicenseData:
    lines = [ln.strip() for ln in text.splitlines()]

    def _get_after_label(label: str, prefer_name: bool = False) -> Optional[str]:
        for i, ln in enumerate(lines):
            if label.lower() in ln.lower():
                if ":" in ln:
                    tail = ln.split(":", 1)[1].strip()
                    if tail:
                        if prefer_name and not looks_like_name(tail):
                            pass
                        else:
                            return tail
                for j in range(i + 1, min(i + 8, len(lines))):
                    cand = lines[j].strip()
                    if not cand:
                        continue
                    u2 = normalize_name(cand)
                    # skip lines that are clearly labels echoed back
                    if (u2.startswith("NAME") and ("LICENCE" in u2 or "LICENSE" in u2) and ("HOLDER" in u2 or "LICENSEE" in u2)):
                        continue
                    if prefer_name and not looks_like_name(cand):
                        continue
                    return cand
        return None
    lic_no = extract_by_label(
        text,
        labels=[
            "Licence No",
            "License No",
            "License Number",
            "Licence Number",
            "Register Number",
        ],
        fallback_patterns=[re.compile(r"\bCL[- ]?\d+\b", re.I)],
    )

    name = extract_by_label(
        text,
        labels=[
            "Licensee",
            "Licensee Name",
            "Name of Licensee",
            "Name of Licence Holder",
            "Name of License Holder",
            "Proprietor",
            "Owner Name",
        ],
    )

    if not name:
        for lab in [
            "Name of Licensee",
            "Name of Licence Holder",
            "Name of License Holder",
            "Licensee Name",
            "Licensee",
            "Proprietor",
            "Owner Name",
        ]:
            name = _get_after_label(lab, prefer_name=True)
            if name:
                break

    # Prefer PAN captured from explicit 'PAN :' label; fallback to any candidates
    pans: List[str] = []
    pan_from_label = find_pan_by_label(text)
    if pan_from_label:
        pans.append(pan_from_label)
    # Add any other candidates found across the document
    for p in extract_pan_candidates(text):
        if p not in pans:
            pans.append(p)
    # As a last resort, try to normalize any token after PAN label even if not matching regex
    if not pans:
        # Scan lines for PAN and attempt normalization
        pfix = find_pan_by_label(text)
        if pfix:
            pans.append(pfix)

    # Validity lines
    validity_line = None
    for line in text.splitlines():
        u = normalize_name(line)
        if any(k in u for k in ("VALID", "EXPIRY", "EXPIRES", "UPTO", "UNTIL")):
            validity_line = line.strip()
            break

    # More robust license no pattern search
    if not lic_no:
        m = re.search(r"LICEN[CS]E\s*(?:NO\.?|NUMBER)?\s*[:\-]?\s*([A-Z0-9\-/]+)", text, re.I)
        if m:
            cand = m.group(1).strip()
            if any(ch.isdigit() for ch in cand) and len(cand) >= 4:
                lic_no = cand
    if not lic_no:
        m = re.search(r"\bCL\s*[-/]?\s*\d+(?:[A-Z0-9\-/]+)?\b", text, re.I)
        if m:
            cand = m.group(0).strip()
            if any(ch.isdigit() for ch in cand) and len(cand) >= 4:
                lic_no = cand
    # Try Register Number
    if not lic_no:
        m = re.search(r"REGISTER\s+NUMBER\s*[:\-]?\s*([A-Z0-9\-/]+)", text, re.I)
        if m:
            lic_no = m.group(1).strip()

    # Try explicit pattern: Name of Licence Holder : <name>
    if not name:
        m = re.search(r"NAME\s+OF\s+LICEN[CS]E\s+HOLDER\s*[:\-]\s*(.+)", text, re.I)
        if m:
            nm = m.group(1).strip()
            nm = re.split(r"\s{2,}|\bADDRESS\b|\bHOLDER\b|\bSR\.?\b|\bPHOTO\b|\bTYPE\b|\bINDIVIDUAL\b", nm, flags=re.I)[0].strip()
            if nm:
                name = nm

    # Try to get M/s style business name if missing
    if not name:
        for line in text.splitlines():
            if re.search(r"\bM\s*/\s*S\.?\s+", line, re.I):
                nm = re.sub(r"^.*?M\s*/\s*S\.?\s+", "", line, flags=re.I).strip()
                # Stop at trailing qualifiers
                nm = re.split(r"\bFOR\b|\bFOR\s+SALE\b|\bAT\b|\bOF\b", nm, flags=re.I)[0].strip()
                if nm:
                    name = nm
                    break

    # Try capture after phrasing "licence is granted to <name> for ..."
    if not name:
        m = re.search(r"licen[cs]e\s+(?:is\s+)?granted\s+to\s+(.+)$", text, re.I | re.M)
        if m:
            nm = m.group(1).strip()
            nm = re.split(r"\bFOR\b|\bFOR\s+SALE\b|\bAT\b|\bOF\b", nm, flags=re.I)[0].strip()
            if nm:
                name = nm

    # Try common honorifics
    if not name:
        for line in text.splitlines():
            if re.search(r"\b(SHRI|SRI|SMT|SHREE)\b\s+", line, re.I):
                nm = re.sub(r"^.*?\b(SHRI|SRI|SMT|SHREE)\b\s+", "", line, flags=re.I).strip()
                nm = re.split(r"\bS/O\b|\bD/O\b|\bW/O\b|,|\.", nm, flags=re.I)[0].strip()
                if nm:
                    name = nm
                    break

    # Post-filter: remove trailing official titles and reject authority names
    if name:
        official_terms = {
            "COMMISSIONER",
            "DEPUTY",
            "ASSISTANT",
            "GOVERNMENT",
            "DEPARTMENT",
            "OFFICER",
            "EXCISE",
            "AUTHORITY",
            "INSPECTOR",
            "SUPERINTENDENT",
            "DISTRICT",
        }
        # Trim part before comma if remainder looks like an official title
        if "," in name:
            left, right = name.split(",", 1)
            if any(t in normalize_name(right) for t in official_terms):
                name = left.strip()
        # Reject entirely if still contains official terms
        if any(t in normalize_name(name) for t in official_terms):
            name = None
        # Reject label echo like 'HOLDER' or 'LICENSEE'
        if name and normalize_name(name) in {"HOLDER", "LICENCE HOLDER", "LICENSE HOLDER", "LICENSEE", "OWNER", "PROPRIETOR", "NAME OF LICENCE HOLDER", "NAME OF LICENSE HOLDER", "NAME OF LICENSEE"}:
            name = None
        # Weak single short token like 'D D'
        if name:
            tokens = [t for t in normalize_name(name).split() if t]
            if len(tokens) == 1 and len(tokens[0]) <= 2:
                name = None

    # Fallback: score candidate lines and pick the most plausible entity name
    if not name:
        banned = {"COMMISSIONER", "DEPUTY", "ASSISTANT", "GOVERNMENT", "DEPARTMENT", "OFFICER", "EXCISE", "HOLDER", "LICENSEE"}
        common_words = {"THE", "OF", "AND", "FOR", "TO", "IN", "ON", "AT", "THIS", "THAT", "WITH", "BY", "FROM", "UNDER", "SUBJECT"}
        # Find anchor indices near licensee labels
        anchors: List[int] = []
        for i, ln in enumerate(lines):
            u = normalize_name(ln)
            if ("LICENSEE" in u) or ("LICENCE HOLDER" in u) or ("LICENSE HOLDER" in u):
                anchors.append(i)
        def near_anchor(idx: int) -> int:
            if not anchors:
                return 0
            d = min(abs(idx - a) for a in anchors)
            if d <= 3:
                return 4
            if d <= 8:
                return 2
            return 0
        best = (float("-inf"), "")
        for i, ln in enumerate(lines):
            if not looks_like_name(ln):
                continue
            uln = normalize_name(ln)
            if any(t in uln for t in banned):
                continue
            if uln.startswith("NAME OF"):
                continue
            words = [w for w in uln.split() if w]
            score = 0
            # Prefer few-word names
            if 1 <= len(words) <= 3:
                score += 3
            elif len(words) == 4:
                score += 2
            # Penalize if contains sentence-like common words
            if any(w in common_words for w in words):
                score -= 3
            # Uppercase-only pattern gets a bonus
            if re.fullmatch(r"[A-Z&. ]+", uln):
                score += 1
            # Business prefix bonus
            if "M/S" in uln or "M S" in uln:
                score += 2
            # Length sanity
            if 3 <= len(uln) <= 30:
                score += 1
            # Proximity to label
            score += near_anchor(i)
            if score > best[0]:
                best = (score, ln.strip())
        name = best[1] or None

    # PAN-nearby heuristic: look for name-like line within 3 lines of PAN occurrence
    if not name and pans:
        try:
            pan_targets = set(pans[:2])
            for idx, ln in enumerate(lines):
                if any(p in ln for p in pan_targets) or "PAN" in normalize_name(ln):
                    for j in range(max(0, idx - 3), min(len(lines), idx + 4)):
                        cand = lines[j].strip()
                        u3 = normalize_name(cand)
                        if looks_like_name(cand) and 3 <= len(u3) <= 60:
                            if not (u3.startswith("NAME OF") or any(t in u3 for t in {"COMMISSIONER", "DEPUTY", "ASSISTANT", "EXCISE", "HOLDER", "LICENSEE"})):
                                name = cand
                                raise StopIteration()
        except StopIteration:
            pass

    return ExciseLicenseData(
        license_number=lic_no.strip() if lic_no else None,
        licensee_name=name.strip() if name else None,
        pan_in_document=list(dict.fromkeys(pans)),
        validity_text=validity_line,
    )


