#!/usr/bin/env python3

import sys
from pathlib import Path
import pandas as pd


def normalize_text(s: str) -> str:
    return " ".join((s or "").strip().split()).lower()


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print("Usage: compare_validations.py <Validations.xlsx> <extracted_detailed.xlsx> [out.xlsx]")
        return 2
    spec_path = Path(argv[1]).resolve()
    extr_path = Path(argv[2]).resolve()
    out_path = Path(argv[3]).resolve() if len(argv) > 3 else extr_path.parent / "validation_comparison.xlsx"

    spec = pd.read_excel(spec_path, sheet_name=0, engine="openpyxl")
    # Expected columns from user's spec
    # Information to Extract/Verify, Source Image, Extracted/Verified Data, Action/Match Verification
    expected_cols = [c for c in spec.columns]

    # Read extracted workbook sheets we built
    xl = pd.ExcelFile(extr_path, engine="openpyxl")
    summary = pd.read_excel(xl, sheet_name="Summary") if "Summary" in xl.sheet_names else pd.DataFrame()
    docs = pd.read_excel(xl, sheet_name="Documents") if "Documents" in xl.sheet_names else pd.DataFrame()
    kpi = pd.read_excel(xl, sheet_name="KPI") if "KPI" in xl.sheet_names else pd.DataFrame()
    licensee = pd.read_excel(xl, sheet_name="Licensee") if "Licensee" in xl.sheet_names else pd.DataFrame()
    cheque = pd.read_excel(xl, sheet_name="Cheque") if "Cheque" in xl.sheet_names else pd.DataFrame()
    naukar = pd.read_excel(xl, sheet_name="NaukarNama") if "NaukarNama" in xl.sheet_names else pd.DataFrame()

    # Build a simple lookup from filename → per-doc row
    doc_by_file = {normalize_text(str(r.get("file",""))): r for _, r in docs.iterrows()} if not docs.empty else {}

    # Resolve expected value from extracted sheets based on the field name & source file hint
    def resolve_extracted(field: str, source_image: str) -> str:
        f = normalize_text(field)
        src = normalize_text(source_image)
        # Try per-doc first
        row = doc_by_file.get(src)
        if row is not None:
            # Heuristic mapping
            if "pan" in f:
                return str(row.get("pan", ""))
            if "kpi name" in f:
                return str(row.get("kpi_name", ""))
            if "account name" in f:
                return str(row.get("account_name", ""))
            if "account no" in f or "account number" in f:
                return str(row.get("account_number", ""))
            if "ifsc" in f:
                return str(row.get("ifsc", ""))
            if "branch" in f:
                return str(row.get("branch", ""))
            if "licensee" in f:
                return str(row.get("licensee_name", ""))
        # Try summary for validity / matches
        if not summary.empty:
            s = summary.iloc[0]
            if "valid" in f and ("naukar" in f or "nokar" in f):
                end = str(s.get("validity_end", "")) if "validity_end" in s else ""
                return end or str(s.get("naukar_nama_valid", ""))
        return ""

    # Build diff sheet
    rows = []
    for _, r in spec.iterrows():
        field = str(r.get(expected_cols[0], ""))
        src = str(r.get(expected_cols[1], ""))
        expected_val = str(r.get(expected_cols[2], ""))
        extracted_val = resolve_extracted(field, src)
        ok = normalize_text(expected_val) in normalize_text(extracted_val) if expected_val and extracted_val else False
        rows.append({
            "field": field,
            "source_image": src,
            "expected": expected_val,
            "extracted": extracted_val,
            "match": ok,
        })

    with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
        spec.to_excel(writer, sheet_name="Expected", index=False)
        if not summary.empty:
            summary.to_excel(writer, sheet_name="Extracted_Summary", index=False)
        if not docs.empty:
            docs.to_excel(writer, sheet_name="Extracted_Documents", index=False)
        pd.DataFrame(rows).to_excel(writer, sheet_name="Diff", index=False)

    print(f"Wrote comparison: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))



