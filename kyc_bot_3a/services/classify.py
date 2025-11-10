import re
from typing import Literal, Dict


DocType = Literal[
    "naukar_nama",
    "cancelled_cheque",
    "pan_card",
    "kpi_letter",
    "excise_licence",
    "gst_certificate",
    "form_2",
    "unknown",
]


PATTERNS = [
    (r"(?:\bನೌಕರ\s*ನಾಮ\b|\bನೌಕರ.?ನಾಮ\b|\bnaukarnama\b|\bnaukar\s*nama\b)", "naukar_nama"),
    (r"\bKARNATAKA\s+BANK\s+LTD\b|Cancelled\s+Cheque|Cheque\s+No\b", "cancelled_cheque"),
    # GST certificate cues (English)
    (r"\bGST\b|Goods\s+and\s+Services\s+Tax|GSTIN|Registration\s+Certificate", "gst_certificate"),
    # Form 2 affidavit cues
    (r"\bFORM\s*2\b|\bForm\s*Two\b|Deponent\b|Affidavit\b", "form_2"),
    # Prefer KPI letter classification if both PAN and KPI hints are present
    (r"\bKPI\s+LETTER\b|\bKey\s+Person\s+Information\b|\bNAME\s+OF\s+KPI\b", "kpi_letter"),
    (r"\bINCOME\s+TAX\s+DEPARTMENT\b|\bPermanent\s+Account\s+Number\b|\bPAN\s+Card\b", "pan_card"),
    (r"\bFORM\s+CL-9\b|DEPARTMENT\s+OF\s+EXCISE|EXCISE\s+LICENCE", "excise_licence"),
]


def classify_document(text: str) -> Dict[str, str]:
    t = text or ""
    for pat, doc in PATTERNS:
        if re.search(pat, t, re.IGNORECASE):
            return {"type": doc, "matched": pat}
    return {"type": "unknown", "matched": ""}


