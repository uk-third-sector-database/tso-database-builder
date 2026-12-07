"""Human review sheet: where our rules-based value and the product's vision-model value disagree.

Candidates per field: product row from the PDF route (source_dataset == pdf_extraction), both values
present, our value high confidence, and the two differ by more than 1 (employees: by any whole number).
Samples up to --per-field rows per field (at most one per company), finds each row's original PDF and
writes output/review_sheet_disagreements.csv (+ .xlsx) and output/review_sheet_README.txt.

Usage: uv run --with-requirements ../../requirements.txt python make_review_sheet.py [--per-field 20] [--seed 42]
"""
from __future__ import annotations

import argparse
import os
import zipfile
from pathlib import Path

import pandas as pd

from build_study_set import EMPLOYEES, FIELDS, KEY, OUT_DIR, PRODUCT_MEMBER, PRODUCT_ZIP, write_csv_atomic

PDF_DIR = Path(r"D:\Users\Diarmuid\coh-raw-files\pdf-accounts")  # batch_*/<company number>/<transaction id>.pdf
LABELS = {
    "turnover_gross_operating_revenue": "Turnover",
    "current_assets": "Current assets",
    "creditors_due_within_one_year": "Creditors: due within one year",
    "net_current_assets_liabilities": "Net current assets (liabilities)",
    EMPLOYEES: "Average number of employees",
}
REVIEWER_COLS = ["correct_value", "who_is_right", "reviewer", "note"]  # who_is_right: ours / product / neither / unclear
COLS = (["review_id", "field", "field_label", "coyno", "year_end_date", "product_value", "our_value", "difference",
         "our_status", "layout", "our_source_line", "pdf_path", "pdf_exists", "markdown_path"] + REVIEWER_COLS)
README = """\
How to review this sheet (review_sheet_disagreements)
1. Each row is one figure from one company's accounts where two methods disagree: product_value and our_value.
2. Open the PDF in pdf_path (if pdf_exists is False, write "no pdf" in note and move on).
3. Find the figure named in field_label for the current year (the year in year_end_date), not the comparison year:
   turnover on the profit and loss account; current assets, creditors and net current assets on the balance sheet;
   employees in the notes ("average number of employees during the year").
4. Write the figure from the PDF in correct_value, as a plain number in pounds without commas or the pound sign.
5. Enter creditors as a positive amount, even if the accounts show it in brackets.
6. Enter net current liabilities as a negative number (e.g. (1,234) becomes -1234).
7. Employee counts are the average number of employees for the year, as a whole number.
8. In who_is_right write one of: ours, product, neither, unclear. Put your initials in reviewer.
9. Use note for anything odd (figure in thousands, abbreviated accounts with no profit and loss, page unreadable).
"""


def load_joined(out_dir: Path) -> pd.DataFrame:
    read = lambda name: pd.read_csv(out_dir / name, dtype=str, keep_default_na=False)
    return read("study_set.csv").merge(read("extraction.csv"), on=KEY, how="inner")


def candidates(d: pd.DataFrame, field: str) -> pd.DataFrame:
    """Rows where our high-confidence value disagrees with the product's PDF-route value."""
    c = d[(d["source_dataset"] == "pdf_extraction") & (d[f"cur_{field}"] != "") & (d[field] != "")
          & (d[f"{field}_confidence"] == "high")].copy()
    ours, prod = pd.to_numeric(c[field], errors="coerce"), pd.to_numeric(c[f"cur_{field}"], errors="coerce")
    if field == EMPLOYEES:
        ours, prod = ours.round(), prod.round()
    c["difference"] = ours - prod
    return c[c["difference"].abs() > (0 if field == EMPLOYEES else 1)]


def sample(c: pd.DataFrame, n: int, seed: int) -> pd.DataFrame:
    """Random order, one row per company, first n."""
    return c.sample(frac=1, random_state=seed).drop_duplicates("coyno").head(n)


def source_files(product_zip: Path, keys: pd.DataFrame) -> pd.DataFrame:
    """Product source_file for the sampled company-years (PDF-route rows; first row per key)."""
    want = set(zip(keys["coyno"], keys["year_end_date"]))
    parts = []
    with zipfile.ZipFile(product_zip) as z, z.open(PRODUCT_MEMBER) as f:
        for chunk in pd.read_csv(f, dtype=str, keep_default_na=False, chunksize=200_000,
                                 usecols=["coyno", "period_end", "source_file", "source_dataset"]):
            hit = pd.Series([k in want for k in zip(chunk["coyno"], chunk["period_end"])], index=chunk.index)
            parts.append(chunk[hit & (chunk["source_dataset"] == "pdf_extraction")])
    p = pd.concat(parts, ignore_index=True).rename(columns={"period_end": "year_end_date"})
    return p.drop_duplicates(KEY)[KEY + ["source_file"]]


def find_pdf(pdf_dir: Path, coyno: str, source_file: str) -> str:
    """batch_*/<coyno>/<transaction id>.pdf; a company's filings are spread across batches."""
    if not source_file:
        return ""
    tid = Path(source_file).stem
    return next((str(p) for p in sorted(pdf_dir.glob(f"batch_*/{coyno}/{tid}.pdf"))), "")


def build_sheet(d: pd.DataFrame, per_field: int, seed: int, product_zip: Path, pdf_dir: Path) -> pd.DataFrame:
    rows = []
    for f in FIELDS:
        c = candidates(d, f)
        print(f"{f}: {len(c):,} candidates ({c['coyno'].nunique():,} companies)", flush=True)
        s = sample(c, per_field, seed)
        rows.append(pd.DataFrame({
            "field": f, "field_label": LABELS[f], "coyno": s["coyno"], "year_end_date": s["year_end_date"],
            "product_value": s[f"cur_{f}"], "our_value": s[f], "difference": s["difference"],
            "our_status": s[f"{f}_status"], "layout": s["layout"], "our_source_line": s[f"{f}_raw"],
            "markdown_path": s["file_path"]}))
    sheet = pd.concat(rows, ignore_index=True)
    sheet = sheet.merge(source_files(product_zip, sheet), on=KEY, how="left").fillna({"source_file": ""})
    sheet["pdf_path"] = [find_pdf(pdf_dir, c, s) for c, s in zip(sheet["coyno"], sheet["source_file"])]
    sheet["pdf_exists"] = sheet["pdf_path"] != ""
    sheet["review_id"] = range(1, len(sheet) + 1)
    for col in REVIEWER_COLS:
        sheet[col] = ""
    print(f"sheet: {len(sheet):,} rows, {int(sheet['pdf_exists'].sum()):,} with a PDF found, "
          f"{int((sheet['source_file'] == '').sum()):,} with no product source_file", flush=True)
    return sheet[COLS]


def write_xlsx_atomic(df: pd.DataFrame, path: Path) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with pd.ExcelWriter(tmp, engine="openpyxl") as xw:
        df.to_excel(xw, index=False, sheet_name="review")
        ws = xw.sheets["review"]
        ws.freeze_panes = "A2"
        for i, col in enumerate(df.columns, start=1):
            width = max(len(col), *(len(str(v)) for v in df[col])) if len(df) else len(col)
            ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = min(width + 2, 60)
    os.replace(tmp, path)


def main() -> None:
    ap = argparse.ArgumentParser(description="Sample rules-vs-product disagreements for human review against the PDF.")
    ap.add_argument("--per-field", type=int, default=20)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--product-zip", type=Path, default=PRODUCT_ZIP, help=f"product zip (member {PRODUCT_MEMBER})")
    ap.add_argument("--pdf-dir", type=Path, default=PDF_DIR)
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR)
    a = ap.parse_args()

    sheet = build_sheet(load_joined(a.out_dir), a.per_field, a.seed, a.product_zip, a.pdf_dir)
    write_csv_atomic(sheet, a.out_dir / "review_sheet_disagreements.csv")
    write_xlsx_atomic(sheet, a.out_dir / "review_sheet_disagreements.xlsx")
    (a.out_dir / "review_sheet_README.txt").write_text(README, encoding="utf-8")


if __name__ == "__main__":
    main()
