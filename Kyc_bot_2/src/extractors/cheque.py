from dataclasses import dataclass
from typing import Optional, List

from ..utils.text import (
    extract_by_label,
    extract_ifsc_candidates,
    extract_account_numbers,
    normalize_name,
    looks_like_name,
)


@dataclass
class ChequeData:
    account_name: Optional[str]
    account_number: Optional[str]
    ifsc: Optional[str]
    branch: Optional[str]


def extract_cheque(text: str) -> ChequeData:
    # IFSC and account number via regex/candidates
    ifsc_candidates = extract_ifsc_candidates(text)
    ifsc = ifsc_candidates[0] if ifsc_candidates else None

    account_numbers: List[str] = extract_account_numbers(text)
    account_number = account_numbers[0] if account_numbers else None

    # Try labeled keys for name/branch
    account_name = extract_by_label(
        text, labels=["Account Name", "A/C Name", "Account Holder", "Name"]
    )
    branch = extract_by_label(text, labels=["Branch", "Branch Name"])    

    # Heuristic: if name missing, choose best line that looks like a human/business name
    if not account_name:
        lines = [ln.strip() for ln in text.splitlines()]
        name_candidates: List[tuple[int, str]] = []
        # Locate proximity anchors
        anchor_indices: List[int] = []
        if account_number:
            for i, ln in enumerate(lines):
                if account_number in ln:
                    anchor_indices.append(i)
                    break
        ifsc_line_idx: Optional[int] = None
        if ifsc:
            for i, ln in enumerate(lines):
                if ifsc in ln or normalize_name("IFSC") in normalize_name(ln):
                    ifsc_line_idx = i
                    anchor_indices.append(i)
                    break
        # Build filtered candidates
        bad_tokens = {
            "PAY", "BEARER", "ORDER", "RUPEES", "ONLY", "OR", "CROSS", "CROSSED",
            "PAYEE", "A/C", "AC ", "ACC", "ACCOUNT", "IFSC", "MICR", "DATE", "NO", "NO.",
            "CHEQUE", "BRANCH", "BANK", "STATE", "INDIA", "SIGN", "AUTHORIZED", "MANAGER",
        }
        for i, raw in enumerate(lines):
            if not raw:
                continue
            n = normalize_name(raw)
            if not looks_like_name(raw):
                continue
            if any(tok in n for tok in bad_tokens):
                continue
            if any(ch.isdigit() for ch in raw):
                continue
            # Uppercase ratio filter to avoid random lowercase sentences
            letters = [c for c in raw if c.isalpha()]
            if letters:
                upper_ratio = sum(1 for c in letters if c.isupper()) / max(len(letters), 1)
                if upper_ratio < 0.6:
                    continue
            # Require at least one word with length >= 3 to avoid 'D D' etc.
            words = [w for w in n.split() if w]
            if not any(len(w) >= 3 for w in words):
                continue
            if n in {"DD", "D D"}:
                continue
            name_candidates.append((i, raw))
        # Scoring
        def score(idx: int, s: str) -> int:
            u = normalize_name(s)
            words = [w for w in u.split() if w]
            avg_len = (sum(len(w) for w in words) / max(len(words), 1)) if words else 0
            sc = 0
            # Prefer typical business/person name shape
            if 2 <= len(words) <= 4:
                sc += 2
            if avg_len >= 4:
                sc += 2
            if "M/S" in u or "M S" in u:
                sc += 1
            if 6 <= len(u) <= 32:
                sc += 1
            # Proximity bonus to anchors
            for a in anchor_indices:
                if abs(idx - a) <= 5:
                    sc += 3
                elif abs(idx - a) <= 10:
                    sc += 1
            return sc
        if name_candidates:
            best_idx, best_line = max(name_candidates, key=lambda t: score(t[0], t[1]))
            account_name = best_line

    # Branch fallback: look for BRANCH near IFSC line
    if not branch:
        lines = [ln.strip() for ln in text.splitlines()]
        # Restrict search near IFSC or account number occurrences
        window_indices: List[int] = []
        if account_number:
            for i, ln in enumerate(lines):
                if account_number in ln:
                    window_indices.append(i)
                    break
        if ifsc:
            for i, ln in enumerate(lines):
                if ifsc in ln or normalize_name("IFSC") in normalize_name(ln):
                    window_indices.append(i)
                    break
        def in_window(idx: int) -> bool:
            return any(abs(idx - w) <= 5 for w in window_indices) if window_indices else True
        for idx, ln in enumerate(lines):
            if not in_window(idx):
                continue
            u = normalize_name(ln)
            if "BRANCH" in u and "BANK BRANCH CODE" not in u:
                # Try capture after 'BRANCH'
                m = None
                try:
                    import re as _re
                    m = _re.search(r"BRANCH[:\- ]*(.*)$", ln, _re.I)
                except Exception:
                    m = None
                if m and m.group(1).strip():
                    branch = m.group(1).strip()
                    break
                # Else take preceding words before BRANCH
                parts = ln.split("BRANCH", 1)[0].strip()
                if parts and len(parts) > 2:
                    branch = parts
                    break

    return ChequeData(
        account_name=account_name.strip() if account_name else None,
        account_number=account_number,
        ifsc=ifsc,
        branch=branch.strip() if branch else None,
    )


