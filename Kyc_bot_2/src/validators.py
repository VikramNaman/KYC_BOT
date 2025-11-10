from dataclasses import dataclass, asdict
from typing import Dict, List, Optional, Tuple, Any

from .extractors.pan import PANData
from .extractors.gst import GSTData
from .extractors.cheque import ChequeData
from .extractors.excise_license import ExciseLicenseData
from .extractors.agreement import AgreementData
from .utils.matching import names_match
from .utils.text import normalize_name


@dataclass
class ValidationResult:
    success: bool
    reason: str


@dataclass
class KYCExtraction:
    owner_pans: List[PANData]
    excise: Optional[ExciseLicenseData]
    gst: Optional[GSTData]
    cheque: Optional[ChequeData]
    agreement: Optional[AgreementData]


def _collect_owner_names(owner_pans: List[PANData]) -> List[str]:
    names: List[str] = []
    for p in owner_pans:
        if p.name:
            names.append(p.name)
    return names


def validate_pan_vs_excise(ex: KYCExtraction, allowed_chars: Optional[str]) -> ValidationResult:
    if not ex.excise:
        return ValidationResult(False, "Excise license not provided")

    excise_name = ex.excise.licensee_name
    excise_pans = set(ex.excise.pan_in_document)
    owner_pan_values = {p.pan for p in ex.owner_pans if p.pan}
    owner_names = _collect_owner_names(ex.owner_pans)

    # Prefer exact PAN intersection if present
    if excise_pans and owner_pan_values:
        if excise_pans.intersection(owner_pan_values):
            return ValidationResult(True, "Excise PAN matches owner PAN")

    # Else try name match
    if excise_name and owner_names:
        for n in owner_names:
            if names_match(excise_name, n, allowed_chars=allowed_chars):
                return ValidationResult(True, "Excise licensee name matches owner PAN name")

    return ValidationResult(False, "No match between excise and owner PANs/names")


def validate_owner_pans_present(ex: KYCExtraction) -> ValidationResult:
    pans = [p.pan for p in ex.owner_pans if p.pan]
    if pans:
        return ValidationResult(True, "Owner PAN(s) captured")
    return ValidationResult(False, "Owner PAN not found in provided PAN document(s)")


def validate_cheque_name(ex: KYCExtraction, allowed_chars: Optional[str]) -> ValidationResult:
    if not ex.cheque:
        return ValidationResult(False, "Cheque not provided")
    if not ex.cheque.account_name:
        return ValidationResult(False, "Cheque account name not found")

    cheque_name = ex.cheque.account_name
    owner_names = _collect_owner_names(ex.owner_pans)
    gst_trade = ex.gst.trade_name if ex.gst else None

    if gst_trade and names_match(cheque_name, gst_trade, allowed_chars=allowed_chars):
        return ValidationResult(True, "Cheque name matches GST trade name")

    for n in owner_names:
        if names_match(cheque_name, n, allowed_chars=allowed_chars):
            return ValidationResult(True, "Cheque name matches PAN name")

    return ValidationResult(False, "Cheque name does not match PAN/GST trade name")


def validate_agreement_if_needed(ex: KYCExtraction, allowed_chars: Optional[str]) -> ValidationResult:
    if not ex.excise:
        return ValidationResult(False, "Excise license not provided to evaluate agreement")

    owner_names = _collect_owner_names(ex.owner_pans)
    excise_name = ex.excise.licensee_name

    # Determine if agreement presence is required
    excise_in_owner_name = False
    if excise_name and any(names_match(excise_name, n, allowed_chars=allowed_chars) for n in owner_names):
        excise_in_owner_name = True

    # If agreement provided, enforce matching between agreement and excise regardless
    if ex.agreement and excise_name:
        candidates = [ex.agreement.licensee_name]
        # Include parties when available
        try:
            from .extractors.agreement import AgreementData  # type: ignore
            if isinstance(ex.agreement, AgreementData):
                candidates.extend([ex.agreement.first_party, ex.agreement.second_party])
        except Exception:
            pass
        for cand in candidates:
            if cand and names_match(cand, excise_name, allowed_chars=allowed_chars):
                return ValidationResult(True, "Agreement licensee matches excise record")
        return ValidationResult(False, "Agreement does not match excise licensee")

    # If no agreement provided and excise in owner name, it's acceptable
    if excise_in_owner_name:
        return ValidationResult(True, "Agreement not required: excise is in owner name")

    # Otherwise required but missing
    return ValidationResult(False, "Agreement missing while excise not in owner name")


def validate_gst_capture(ex: KYCExtraction) -> ValidationResult:
    if not ex.gst:
        return ValidationResult(False, "GST certificate not provided")
    if ex.gst.legal_name or ex.gst.trade_name:
        return ValidationResult(True, "GST legal/trade name captured")
    return ValidationResult(False, "GST legal/trade name not found")


def validate_other_state_licenses(_: KYCExtraction) -> ValidationResult:
    # Not feasible without external data sources
    return ValidationResult(False, "Not verifiable without state license registry access")


def assemble_report(ex: KYCExtraction, allowed_chars: Optional[str]) -> Dict[str, Any]:
    # Attempt to correct excise licensee name if it looks invalid using PAN/GST context
    try:
        if ex.excise:
            bad = False
            nm = ex.excise.licensee_name or ""
            u = normalize_name(nm)
            if not nm or len(u) < 3:
                bad = True
            label_like = (
                u.startswith("NAME OF") or "HOLDER" in u or "LICENSEE" in u
            )
            official_terms = {"COMMISSIONER", "DEPUTY", "ASSISTANT", "GOVERNMENT", "DEPARTMENT", "OFFICER", "EXCISE"}
            if label_like or any(t in u for t in official_terms) or u in {"CONDITIONS", "FOLLOWING MONTH", "THE FOLLOWING MONTH", "VALID"}:
                bad = True
            if bad:
                # Prefer owner whose PAN appears in excise document
                pan_to_name = {p.pan: p.name for p in ex.owner_pans if p.pan and p.name}
                match_name: Optional[str] = None
                for p in ex.excise.pan_in_document:
                    if p in pan_to_name:
                        match_name = pan_to_name[p]
                        break
                # Else consider GST names
                if not match_name and ex.gst:
                    match_name = ex.gst.legal_name or ex.gst.trade_name
                if match_name:
                    ex.excise.licensee_name = match_name
    except Exception:
        pass

    validations: Dict[str, ValidationResult] = {
        "pan_vs_excise": validate_pan_vs_excise(ex, allowed_chars),
        "owner_pan_present": validate_owner_pans_present(ex),
        "cheque_name_match": validate_cheque_name(ex, allowed_chars),
        "agreement_link": validate_agreement_if_needed(ex, allowed_chars),
        "gst_capture": validate_gst_capture(ex),
        "other_state_licenses": validate_other_state_licenses(ex),
    }

    return {
        "extracted": {
            "owner_pans": [asdict(p) for p in ex.owner_pans],
            "excise": asdict(ex.excise) if ex.excise else None,
            "gst": asdict(ex.gst) if ex.gst else None,
            "cheque": asdict(ex.cheque) if ex.cheque else None,
            "agreement": asdict(ex.agreement) if ex.agreement else None,
        },
        "validations": {k: asdict(v) for k, v in validations.items()},
    }



