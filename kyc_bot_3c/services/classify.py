import re
from typing import Literal, Dict


DocType = Literal[
    "naukar_nama",
    "cancelled_cheque",
    "pan_card",
    "kpi_letter",
    "excise_licence",
    "unknown",
]


PATTERNS = [
    (r"\bನೌಕರ\s*ನಾಮ\b", "naukar_nama"),
    (r"\bNAUKAR\s*NAMA\b|\bNAUKARNAMA\b|\bNaukar\s*Nama\b", "naukar_nama"),
    (r"\bKARNATAKA\s+BANK\s+LTD\b|Cancelled\s+Cheque", "cancelled_cheque"),
    (r"\bINCOME\s+TAX\s+DEPARTMENT\b|\bPermanent\s+Account\s+Number\b|\bPAN\s+Card\b", "pan_card"),
    (r"\bKPI\s+LETTER\b|\bKey\s+Person\s+Information\b", "kpi_letter"),
    (r"\bFORM\s+CL-9\b|DEPARTMENT\s+OF\s+EXCISE|EXCISE\s+LICENCE", "excise_licence"),
]


def classify_document(text: str) -> Dict[str, str]:
    t = text or ""
    for pat, doc in PATTERNS:
        if re.search(pat, t, re.IGNORECASE):
            return {"type": doc, "matched": pat}
    return {"type": "unknown", "matched": ""}


