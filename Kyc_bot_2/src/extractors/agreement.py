import re
from dataclasses import dataclass
from typing import Optional

from ..utils.text import extract_by_label, normalize_name, looks_like_name
import re


@dataclass
class AgreementData:
    licensee_name: Optional[str]
    license_number: Optional[str]
    agreement_date: Optional[str]
    validity_text: Optional[str]
    first_party: Optional[str] = None
    second_party: Optional[str] = None


LABELS_NORM = {
    "CERTIFICATE NO",
    "UNIQUE DOC. REFERENCE",
    "CERTIFICATE ISSUED DATE",
    "FIRST PARTY",
    "SECOND PARTY",
    "STAMP DUTY PAID BY",
    "DESCRIPTION OF DOCUMENT",
    "CONSIDERATION PRICE",
}


def _get_after_label(lines: list[str], label: str, prefer_name: bool = False) -> Optional[str]:
    for i, ln in enumerate(lines):
        if label.lower() in ln.lower():
            # same line tail after ':'
            if ":" in ln:
                tail = ln.split(":", 1)[1].strip()
                if tail:
                    u = normalize_name(tail)
                    if u not in LABELS_NORM and (not prefer_name or looks_like_name(tail)):
                        return tail
            # scan a few lines ahead for the first non-label content
            for j in range(i + 1, min(i + 8, len(lines))):
                cand = lines[j].strip()
                if not cand:
                    continue
                u = normalize_name(cand)
                if u in LABELS_NORM:
                    continue
                if prefer_name and not looks_like_name(cand):
                    continue
                return cand
    return None


ESTAMP_LABELS = [
    "Certificate No.",
    "Certificate Issued Date",
    "Account Reference",
    "Unique Doc. Reference",
    "Purchased by",
    "Description of Document",
    "Property Description",
    "Consideration Price (Rs.)",
    "First Party",
    "Second Party",
    "Stamp Duty Paid By",
    "Stamp Duty Amount(Rs.)",
]


def _parse_estamp_table(lines: list[str]) -> dict[str, str]:
    # Precise mapping: for each known label occurrence, capture value from same line tail or next few lines
    mapping: dict[str, str] = {}
    for lab in ESTAMP_LABELS:
        val = _get_after_label(lines, lab, prefer_name=(lab in ("First Party", "Second Party")))
        if val:
            mapping[lab] = val
    return mapping


def extract_agreement(text: str) -> AgreementData:
    lines = [ln.strip() for ln in text.splitlines()]

    # Parse e-Stamp style labels using local-context extraction
    tmap = _parse_estamp_table(lines)

    # e-Stamp style labels
    cert_no = tmap.get("Unique Doc. Reference") or tmap.get("Certificate No.") or _get_after_label(lines, "Unique Doc. Reference") or _get_after_label(lines, "Certificate No")
    cert_date = tmap.get("Certificate Issued Date") or _get_after_label(lines, "Certificate Issued Date")
    first_party = tmap.get("First Party") or _get_after_label(lines, "First Party", prefer_name=True)
    second_party = tmap.get("Second Party") or _get_after_label(lines, "Second Party", prefer_name=True)

    # Generic fallbacks
    licensee = extract_by_label(
        text,
        labels=[
            "Licensee",
            "Licensee Name",
            "Lessee",
            "Party B",
            "Second Party",
        ],
    )
    lic_no = extract_by_label(
        text,
        labels=[
            "License No",
            "License Number",
            "Licence No",
            "Licence Number",
            "Agreement No",
            "Agreement Number",
        ],
    )
    date_val = extract_by_label(text, labels=["Date", "Agreement Date", "Dated"])

    # Regex date fallback
    if not date_val:
        m = re.search(r"(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})", text)
        if m:
            date_val = m.group(1)

    # Validity text
    validity_line = None
    for line in lines:
        u = normalize_name(line)
        if any(k in u for k in ("VALID", "TERM", "TENURE", "UPTO", "UNTIL", "EXPIRES", "EXPIRY")):
            validity_line = line.strip()
            break

    # Filter out currency-like miscaptures for certificate/license numbers
    def _looks_like_currency(val: str) -> bool:
        u = normalize_name(val)
        return u.startswith("RS") or " RS" in u or u.startswith("INR")

    if cert_no and _looks_like_currency(cert_no):
        cert_no = None
    if lic_no and _looks_like_currency(lic_no):
        lic_no = None

    # Drop values that are just labels echoed back
    def _is_label_like(val: str) -> bool:
        u = normalize_name(val)
        return u in LABELS_NORM or u in {normalize_name(x) for x in ESTAMP_LABELS}

    if lic_no and _is_label_like(lic_no):
        lic_no = None
    if cert_no and _is_label_like(cert_no):
        cert_no = None

    # Regex fallback for e-Stamp unique doc reference (common pattern like IN-KA...)
    if not cert_no:
        m = re.search(r"\bIN-[A-Z]{2}[A-Z0-9\-]{8,}\b", text)
        if m:
            cert_no = m.group(0)

    # Decide licensee_name: prefer labeled licensee or second party; fall back to first party if it looks like a name
    licensee_name = None
    for cand in [licensee, second_party, first_party]:
        if cand and len(cand) >= 3:
            licensee_name = cand
            break

    return AgreementData(
        licensee_name=licensee_name.strip() if licensee_name else None,
        license_number=(cert_no or lic_no).strip() if (cert_no or lic_no) else None,
        agreement_date=(cert_date or date_val).strip() if (cert_date or date_val) else None,
        validity_text=validity_line,
        first_party=first_party,
        second_party=second_party,
    )



