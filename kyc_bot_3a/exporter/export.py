import os
from typing import List, Dict, Any

import pandas as pd
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle


def _rows_from_results(results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Normalize result dictionaries to a flat row structure used by both Excel and PDF exports."""
    rows: List[Dict[str, Any]] = []
    for r in results:
        bank = r.get("bank_details") or {}
        rows.append(
            {
                "file": r.get("file"),
                "doc_type": r.get("doc_type"),
                "naukar_nama_valid": r.get("naukar_nama_valid"),
                "licensee_name_match": r.get("licensee_name_match"),
                "kpi_name": r.get("kpi_name"),
                "kpi_in_naukar_nama": r.get("kpi_in_naukar_nama"),
                "kpi_pan": r.get("kpi_pan"),
                "kpi_pan_name": r.get("kpi_pan_name"),
                "signature_similarity": r.get("signature_similarity"),
                "signature_status": r.get("signature_status"),
                "account_name": bank.get("account_name"),
                "account_number": bank.get("account_number"),
                "ifsc": bank.get("ifsc"),
                "bank_name": bank.get("bank_name"),
                "branch": bank.get("branch"),
            }
        )
    return rows


def export_to_excel(results: List[Dict[str, Any]], path: str) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    rows = _rows_from_results(results)
    df = pd.DataFrame(rows)
    df.to_excel(path, index=False)
    return path


def export_to_pdf(results: List[Dict[str, Any]], path: str) -> str:
    """Render a tabular PDF with a header row and data rows, repeating the header on new pages."""
    os.makedirs(os.path.dirname(path), exist_ok=True)

    # Build table data
    headers = [
        "file",
        "doc_type",
        "naukar_nama_valid",
        "licensee_name_match",
        "kpi_name",
        "kpi_in_naukar_nama",
        "kpi_pan",
        "kpi_pan_name",
        "signature_similarity",
        "signature_status",
        "account_name",
        "account_number",
        "ifsc",
        "bank_name",
        "branch",
    ]
    rows = _rows_from_results(results)
    data = [headers]
    for r in rows:
        data.append([r.get(col, "") for col in headers])

    # Create document using Platypus
    doc = SimpleDocTemplate(
        path,
        pagesize=A4,
        leftMargin=24,
        rightMargin=24,
        topMargin=24,
        bottomMargin=24,
    )

    # Let ReportLab auto-size columns; style ensures readability
    table = Table(data, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f0f3f7")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.black),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, 0), 9),
                ("FONTSIZE", (0, 1), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                ("ALIGN", (0, 0), (-1, -1), "LEFT"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#fafafa")]),
            ]
        )
    )

    doc.build([table])
    return path



def _flatten_doc_row(doc: Dict[str, Any]) -> Dict[str, Any]:
    extracted = (doc.get("extracted") or {})
    bank = (extracted.get("bank_details") or doc.get("bank_details") or {})
    return {
        "file": doc.get("file"),
        "doc_type": doc.get("doc_type"),
        "kpi_name": extracted.get("kpi_name"),
        "pan": extracted.get("pan"),
        "naukar_name": extracted.get("naukar_name"),
        "licensee_name": extracted.get("licensee_name"),
        "employees": ", ".join(extracted.get("employees") or []),
        "account_name": bank.get("account_name"),
        "account_number": bank.get("account_number"),
        "ifsc": bank.get("ifsc"),
        "branch": bank.get("branch"),
    }


def export_to_excel_detailed(results: List[Dict[str, Any]], docs: List[Dict[str, Any]], path: str) -> str:
    """Create an Excel with two sheets: Summary (with approval) and Documents (flattened doc rows)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)

    # Build summary row from the first element (expected to be the summary marker)
    summary = None
    for r in results:
        if (r.get("doc_type") or "").lower() == "summary" or r.get("file") == "SUMMARY":
            summary = r
            break
    if summary is None:
        # Fallback: synthesize minimal summary from results
        summary = {}

    bank = summary.get("bank_details") or {}
    validity = (summary.get("validity_range") or {}) if summary else {}
    employees = []
    # Try to pull employees list from any naukar_nama doc
    for d in docs:
        if d.get("doc_type") == "naukar_nama":
            employees = (d.get("extracted") or {}).get("employees") or []
            break
    summary_row = {
        "kpi_name": summary.get("kpi_name"),
        "kpi_pan": summary.get("kpi_pan"),
        "kpi_pan_name": summary.get("kpi_pan_name"),
        "signature_similarity": summary.get("signature_similarity"),
        "signature_status": summary.get("signature_status"),
        "account_name": bank.get("account_name"),
        "account_number": bank.get("account_number"),
        "ifsc": bank.get("ifsc"),
        "bank_name": bank.get("bank_name"),
        "branch": bank.get("branch"),
        "naukar_nama_valid": summary.get("naukar_nama_valid"),
        "licensee_name_match": summary.get("licensee_name_match"),
        "kpi_in_naukar_nama": summary.get("kpi_in_naukar_nama"),
        "kpi_name_match_with_naukar": summary.get("kpi_name_match_with_naukar"),
        "validity_start": validity.get("start"),
        "validity_end": validity.get("end"),
        "employees": ", ".join(employees),
    }
    # Approval: all critical validations true and key fields present
    approvals = [
        bool(summary_row.get("naukar_nama_valid")),
        bool(summary_row.get("licensee_name_match")),
        bool(summary_row.get("kpi_in_naukar_nama")),
        bool(summary_row.get("kpi_pan")),
        bool(summary_row.get("account_number")),
        bool(summary_row.get("ifsc")),
    ]
    summary_row["approval_status"] = "APPROVED" if all(approvals) else "REVIEW"

    # Documents sheet
    doc_rows = [_flatten_doc_row(d) for d in docs]

    # Build KPI, Licensee, Cheque sheets
    kpi_rows: List[Dict[str, Any]] = []
    licensee_rows: List[Dict[str, Any]] = []
    cheque_rows: List[Dict[str, Any]] = []
    naukar_rows: List[Dict[str, Any]] = []
    signatures_rows: List[Dict[str, Any]] = []

    for d in docs:
        ext = d.get("extracted") or {}
        if d.get("doc_type") == "kpi_letter" or ext.get("kpi_name"):
            kpi_rows.append({
                "file": d.get("file"),
                "doc_type": d.get("doc_type"),
                "kpi_name": ext.get("kpi_name"),
                "pan": ext.get("pan"),
            })
        if ext.get("licensee_name") or d.get("doc_type") == "excise_licence":
            licensee_rows.append({
                "file": d.get("file"),
                "doc_type": d.get("doc_type"),
                "licensee_name": ext.get("licensee_name"),
            })
        bank = ext.get("bank_details")
        if bank:
            cheque_rows.append({
                "file": d.get("file"),
                "doc_type": d.get("doc_type"),
                "account_name": bank.get("account_name"),
                "account_number": bank.get("account_number"),
                "ifsc": bank.get("ifsc"),
                "branch": bank.get("branch"),
            })
        if d.get("doc_type") == "naukar_nama":
            vr = ext.get("validity_range") or {}
            naukar_rows.append({
                "file": d.get("file"),
                "licensee_name": ext.get("licensee_name"),
                "naukar_name": ext.get("naukar_name"),
                "employees": ", ".join(ext.get("employees") or []),
                "validity_start": vr.get("start"),
                "validity_end": vr.get("end"),
                "dates_seen": ", ".join((ext.get("date_candidates") or [])[:5]),
            })

    # Signatures sheet from summary if available
    if summary.get("signature_similarity") is not None or summary.get("signature_status"):
        signatures_rows.append({
            "pan_image": summary.get("signature_pan_path"),
            "kpi_image": summary.get("signature_kpi_path"),
            "pan_aoi": summary.get("signature_pan_aoi"),
            "kpi_aoi": summary.get("signature_kpi_aoi"),
            "similarity": summary.get("signature_similarity"),
            "status": summary.get("signature_status"),
        })

    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        pd.DataFrame([summary_row]).to_excel(writer, sheet_name="Summary", index=False)
        pd.DataFrame(doc_rows).to_excel(writer, sheet_name="Documents", index=False)
        if kpi_rows:
            pd.DataFrame(kpi_rows).to_excel(writer, sheet_name="KPI", index=False)
        if licensee_rows:
            pd.DataFrame(licensee_rows).to_excel(writer, sheet_name="Licensee", index=False)
        if cheque_rows:
            pd.DataFrame(cheque_rows).to_excel(writer, sheet_name="Cheque", index=False)
        if naukar_rows:
            pd.DataFrame(naukar_rows).to_excel(writer, sheet_name="NaukarNama", index=False)
        if signatures_rows:
            pd.DataFrame(signatures_rows).to_excel(writer, sheet_name="Signatures", index=False)

    return path


def build_detailed_tables(results: List[Dict[str, Any]], docs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Build the same row sets as export_to_excel_detailed but return them
    as plain Python structures for JSON responses.
    """
    # Identify summary
    summary = None
    for r in results:
        if (r.get("doc_type") or "").lower() == "summary" or r.get("file") == "SUMMARY":
            summary = r
            break
    if summary is None:
        summary = {}

    bank = summary.get("bank_details") or {}
    validity = (summary.get("validity_range") or {}) if summary else {}
    employees = []
    for d in docs:
        if d.get("doc_type") == "naukar_nama":
            employees = (d.get("extracted") or {}).get("employees") or []
            break
    summary_row = {
        "kpi_name": summary.get("kpi_name"),
        "kpi_pan": summary.get("kpi_pan"),
        "kpi_pan_name": summary.get("kpi_pan_name"),
        "signature_similarity": summary.get("signature_similarity"),
        "signature_status": summary.get("signature_status"),
        "account_name": bank.get("account_name"),
        "account_number": bank.get("account_number"),
        "ifsc": bank.get("ifsc"),
        "bank_name": bank.get("bank_name"),
        "branch": bank.get("branch"),
        "naukar_nama_valid": summary.get("naukar_nama_valid"),
        "licensee_name_match": summary.get("licensee_name_match"),
        "kpi_in_naukar_nama": summary.get("kpi_in_naukar_nama"),
        "kpi_name_match_with_naukar": summary.get("kpi_name_match_with_naukar"),
        "validity_start": validity.get("start"),
        "validity_end": validity.get("end"),
        "employees": ", ".join(employees),
    }
    approvals = [
        bool(summary_row.get("naukar_nama_valid")),
        bool(summary_row.get("licensee_name_match")),
        bool(summary_row.get("kpi_in_naukar_nama")),
        bool(summary_row.get("kpi_pan")),
        bool(summary_row.get("account_number")),
        bool(summary_row.get("ifsc")),
    ]
    summary_row["approval_status"] = "APPROVED" if all(approvals) else "REVIEW"

    doc_rows = [_flatten_doc_row(d) for d in docs]

    kpi_rows: List[Dict[str, Any]] = []
    licensee_rows: List[Dict[str, Any]] = []
    cheque_rows: List[Dict[str, Any]] = []
    naukar_rows: List[Dict[str, Any]] = []
    signatures_rows: List[Dict[str, Any]] = []

    for d in docs:
        ext = d.get("extracted") or {}
        if d.get("doc_type") == "kpi_letter" or ext.get("kpi_name"):
            kpi_rows.append({
                "file": d.get("file"),
                "doc_type": d.get("doc_type"),
                "kpi_name": ext.get("kpi_name"),
                "pan": ext.get("pan"),
            })
        if ext.get("licensee_name") or d.get("doc_type") == "excise_licence":
            licensee_rows.append({
                "file": d.get("file"),
                "doc_type": d.get("doc_type"),
                "licensee_name": ext.get("licensee_name"),
            })
        bank = ext.get("bank_details")
        if bank:
            cheque_rows.append({
                "file": d.get("file"),
                "doc_type": d.get("doc_type"),
                "account_name": bank.get("account_name"),
                "account_number": bank.get("account_number"),
                "ifsc": bank.get("ifsc"),
                "branch": bank.get("branch"),
            })
        if d.get("doc_type") == "naukar_nama":
            vr = ext.get("validity_range") or {}
            naukar_rows.append({
                "file": d.get("file"),
                "licensee_name": ext.get("licensee_name"),
                "naukar_name": ext.get("naukar_name"),
                "employees": ", ".join(ext.get("employees") or []),
                "validity_start": vr.get("start"),
                "validity_end": vr.get("end"),
                "dates_seen": ", ".join((ext.get("date_candidates") or [])[:5]),
            })

    if summary.get("signature_similarity") is not None or summary.get("signature_status"):
        signatures_rows.append({
            "pan_image": summary.get("signature_pan_path"),
            "kpi_image": summary.get("signature_kpi_path"),
            "pan_aoi": summary.get("signature_pan_aoi"),
            "kpi_aoi": summary.get("signature_kpi_aoi"),
            "similarity": summary.get("signature_similarity"),
            "status": summary.get("signature_status"),
        })

    return {
        "summary": summary_row,
        "documents": doc_rows,
        "kpi": kpi_rows,
        "licensee": licensee_rows,
        "cheque": cheque_rows,
        "naukar_nama": naukar_rows,
        "signatures": signatures_rows,
    }

