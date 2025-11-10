import re
from dataclasses import dataclass
from typing import Optional

from ..utils.text import extract_pan_candidates, extract_by_label, normalize_name, looks_like_name


@dataclass
class PANData:
    name: Optional[str]
    pan: Optional[str]


def extract_pan(text: str) -> PANData:
    # Try key-value first
    name = extract_by_label(
        text,
        labels=[
            "Name",
            "Name on Card",
            "Name as per PAN",
            "Name of Applicant",
        ],
    )

    pan_value: Optional[str] = extract_by_label(
        text, labels=["PAN", "Permanent Account Number", "PAN Number"]
    )

    # Fallback to regex candidates
    pan_index: Optional[int] = None
    lines = text.splitlines()
    if not pan_value:
        pans = extract_pan_candidates(text)
        pan_value = pans[0] if pans else None
        # locate the line index of detected PAN to find nearby name
        if pan_value:
            for idx, ln in enumerate(lines):
                if pan_value in ln:
                    pan_index = idx
                    break

    # Heuristic: choose the best-looking person/entity name line if label missing/mis-OCR'ed
    if not name:
        # Rule A: line after a 'Name' label (excluding Father's/Mother's)
        for i, ln in enumerate(lines):
            u = normalize_name(ln)
            if "NAME" in u and "FATHER" not in u and "MOTHER" not in u and "GUARDIAN" not in u:
                # same line after ':' or next non-empty line
                candidate = None
                if ":" in ln:
                    candidate = ln.split(":", 1)[1].strip() or None
                if not candidate:
                    for j in range(i + 1, min(i + 4, len(lines))):
                        if lines[j].strip():
                            candidate = lines[j].strip()
                            break
                if candidate and looks_like_name(candidate):
                    name = candidate
                    break

    if not name:
        # Rule B: Prefer the first strictly uppercase alphabetic line right AFTER the PAN line
        def is_strict_upper_name(s: str) -> bool:
            if not s:
                return False
            if any(ch.isdigit() for ch in s):
                return False
            if any(ch in s for ch in ".,/:;()[]{}"):  # punctuation noise
                return False
            u = normalize_name(s)
            if u in {"GOVT OF INDIA", "GOVT. OF INDIA"}:
                return False
            # allow single-token like DEVEGOWDA
            if not re.fullmatch(r"[A-Z][A-Z ]{2,}", u):
                return False
            return True

        chosen: Optional[str] = None
        if pan_index is not None:
            for i in range(pan_index + 1, min(len(lines), pan_index + 8)):
                cand = lines[i].strip()
                if is_strict_upper_name(cand):
                    chosen = cand
                    break
        # Fallback: scan a window around PAN line
        if not chosen and pan_index is not None:
            for i in range(max(0, pan_index - 5), pan_index):
                cand = lines[i].strip()
                if is_strict_upper_name(cand):
                    chosen = cand
                    break
        # Last resort: previous heuristic with filtering
        if not chosen:
            window_candidates = []
            if pan_index is not None:
                for i in range(max(0, pan_index - 8), min(len(lines), pan_index + 9)):
                    if i == pan_index:
                        continue
                    ln = lines[i].strip()
                    if looks_like_name(ln):
                        u = normalize_name(ln)
                        if u not in {"GOVT OF INDIA", "GOVT. OF INDIA"} and "FATHER" not in u and "MOTHER" not in u:
                            window_candidates.append(ln)
            candidates = window_candidates or [ln.strip() for ln in lines if looks_like_name(ln)]
            def plausible_name(s: str) -> bool:
                if any(ch.isdigit() for ch in s):
                    return False
                if "." in s or "/" in s:
                    return False
                parts = [p for p in s.strip().split() if p]
                if len(parts) < 1:
                    return False
                if not (2 <= len(s) <= 50):
                    return False
                return True
            strong = [s for s in candidates if plausible_name(s)]
            ranked = strong or candidates
            def score(s: str) -> tuple:
                parts = [p for p in s.split() if p]
                return (-(1 <= len(parts) <= 3), " " in s, len(s))
            ranked.sort(key=score)
            chosen = ranked[0] if ranked else None
        name = chosen

    return PANData(name=name.strip() if name else None, pan=pan_value)


