from dataclasses import dataclass
from typing import Optional

from ..utils.text import extract_by_label, extract_gstin_candidates, normalize_name


@dataclass
class GSTData:
    gstin: Optional[str]
    legal_name: Optional[str]
    trade_name: Optional[str]


def extract_gst(text: str) -> GSTData:
    gstin = extract_by_label(
        text,
        labels=[
            "GSTIN",
            "GSTIN/UIN",
            "GSTIN of Taxpayer",
        ],
    )
    if not gstin:
        candidates = extract_gstin_candidates(text)
        gstin = candidates[0] if candidates else None

    legal = extract_by_label(
        text,
        labels=[
            "Legal Name",
            "Legal Name of Business",
            "Name of Taxpayer",
        ],
    )
    trade = extract_by_label(
        text,
        labels=[
            "Trade Name",
            "Trade Name of Business",
        ],
    )
    # Fallbacks: capture next non-empty line after the label words if colon missing
    def clean_value(val: Optional[str]) -> Optional[str]:
        if not val:
            return None
        u = normalize_name(val)
        if any(k in u for k in ("LEGAL NAME", "TRADE NAME", "CONSTITUTION", "BUSINESS", "REGISTRATION", "CERTIFICATE", "ADDRESS", "PRINCIPAL PLACE")):
            return None
        return val.strip()

    if not legal:
        lines = text.splitlines()
        for i, ln in enumerate(lines):
            u = normalize_name(ln)
            if "LEGAL NAME" in u or "NAME OF TAXPAYER" in u:
                # Use same line tail after ':' or next line
                if ":" in ln:
                    legal = clean_value(ln.split(":", 1)[1])
                else:
                    # find next non-empty
                    for j in range(i + 1, min(i + 4, len(lines))):
                        cand = clean_value(lines[j])
                        if cand:
                            legal = cand
                            break
                if legal:
                    break
    if not trade:
        lines = text.splitlines()
        for i, ln in enumerate(lines):
            u = normalize_name(ln)
            if "TRADE NAME" in u:
                if ":" in ln:
                    trade = clean_value(ln.split(":", 1)[1])
                else:
                    for j in range(i + 1, min(i + 4, len(lines))):
                        cand = clean_value(lines[j])
                        if cand:
                            trade = cand
                            break
                if trade:
                    break

    # Extra: try regex on single lines to catch colon variants
    import re
    if not legal:
        m = re.search(r"LEGAL\s+NAME[^:\n]*:\s*(.+)", text, re.I)
        if m:
            legal = clean_value(m.group(1))
    if not trade:
        m = re.search(r"TRADE\s+NAME[^:\n]*:\s*(.+)", text, re.I)
        if m:
            trade = clean_value(m.group(1))

    # Layout-aware fallback: labels block followed by values block in the same order
    if not legal or not trade:
        lines = [ln.strip() for ln in text.splitlines()]
        norms = [normalize_name(ln) for ln in lines]
        # Find 'LEGAL NAME' and 'TRADE NAME' label positions
        idx_legal = next((i for i, u in enumerate(norms) if u.startswith("LEGAL NAME")), None)
        idx_trade = next((i for i, u in enumerate(norms) if u.startswith("TRADE NAME")), None)
        # Find 'ADDRESS OF PRINCIPAL PLACE OF' + 'BUSINESS' two-line label to bound end
        idx_addr1 = next((i for i, u in enumerate(norms) if u.startswith("ADDRESS OF PRINCIPAL PLACE OF")), None)
        idx_addr2 = idx_addr1 + 1 if idx_addr1 is not None and idx_addr1 + 1 < len(norms) and norms[idx_addr1 + 1].startswith("BUSINESS") else None
        # Consider also 'CONSTITUTION OF BUSINESS'
        idx_const = next((i for i, u in enumerate(norms) if u.startswith("CONSTITUTION OF BUSINESS")), None)
        label_end_candidates = [x for x in [idx_legal, idx_trade, idx_const, idx_addr2 or idx_addr1] if x is not None]
        if label_end_candidates:
            start_vals = max(label_end_candidates) + 1
            value_lines = []
            for ln in lines[start_vals:start_vals + 8]:
                if not ln:
                    continue
                u = normalize_name(ln)
                if any(k in u for k in ("LEGAL NAME", "TRADE NAME", "CONSTITUTION", "BUSINESS", "REGISTRATION", "CERTIFICATE", "ADDRESS", "PRINCIPAL PLACE")):
                    continue
                value_lines.append(ln)
            # Map first value to legal, second to trade if missing
            if not legal and len(value_lines) >= 1:
                legal = value_lines[0]
            if not trade and len(value_lines) >= 2:
                trade = value_lines[1]
    return GSTData(gstin=gstin, legal_name=legal, trade_name=trade)


