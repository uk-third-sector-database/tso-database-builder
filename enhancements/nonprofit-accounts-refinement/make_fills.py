"""Proposed fills (v1): our rules-based values used only to fill blanks in the existing product.

A fill is a study-set row on the PDF route (source_dataset == "pdf_extraction") where the product
value is blank, our value is not, and our confidence is "high". Existing product values are never
replaced. All splits are used (the split is only an evaluation device).

Usage: python make_fills.py [--study-set ...] [--extraction ...] [--out-dir ...]
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

import pandas as pd

from build_study_set import FIELDS, KEY, OUT_DIR, write_csv_atomic

PDF_ROUTE = "pdf_extraction"
CONTEXT = ["file_path", "run_code", "source_file"]  # product context carried into the fills, where present
TURNOVER = "turnover_gross_operating_revenue"
TURNOVER_WORDS = ("turnover", "tumover", "turmover", "tarnover", "turriover", "tumnover", "urnover",
                  "revenue", "incomereceivable")
BARE_INCOME = {"income", "incomes", "grossincome", "incomereceived", "incomeandgrants"}
SENTENCE = re.compile(r"for the (?:year|period)|in the year|under review", re.I)


def label_kind(raw: str) -> str:
    """What a turnover fill's figure was labelled, from its raw text (see README, Fills)."""
    raw = raw.lstrip()
    table = raw.startswith("|")
    label = re.sub(r"[^a-z]", "", (raw.split("|")[1] if table else raw[:60]).lower())
    if "tradingincome" in label and "totalincome" not in label:  # a component since Round 9d
        return "component"
    if any(w in label for w in TURNOVER_WORDS) or "sales" in label.replace("salesandadministrative", ""):
        return "turnover"
    if "totalincome" in label or "incomingresources" in label or label in BARE_INCOME:
        return "income_total"
    if table:
        return "section_total" if label in ("", "total", "totals") else "component"
    return "sentence" if SENTENCE.search(raw) else "plain_line"


def read(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def join(study: pd.DataFrame, ext: pd.DataFrame) -> pd.DataFrame:
    """Study rows with their extraction row; fails on duplicate extraction keys or missing study rows."""
    dups = ext.duplicated(KEY, keep=False)
    if dups.any():
        raise SystemExit(f"extraction has {int(dups.sum()):,} rows on duplicated keys, e.g.\n"
                         f"{ext.loc[dups, KEY].head().to_string(index=False)}")
    d = study.merge(ext, on=KEY, how="left", indicator=True)
    missing = d["_merge"] == "left_only"
    if missing.any():
        raise SystemExit(f"{int(missing.sum()):,} study rows missing from the extraction, e.g.\n"
                         f"{d.loc[missing, KEY].head().to_string(index=False)}")
    return d.drop(columns="_merge")


def col(d: pd.DataFrame, name: str) -> pd.Series:
    """Column as strings, or blanks when the file does not have it."""
    return d[name] if name in d else pd.Series("", index=d.index)


def fill_mask(d: pd.DataFrame, f: str) -> pd.Series:
    return ((d["source_dataset"] == PDF_ROUTE) & (d[f"cur_{f}"] == "") & (d[f] != "")
            & (col(d, f"{f}_confidence") == "high"))


def make_fills(d: pd.DataFrame) -> pd.DataFrame:
    """Long format: one row per filled cell."""
    context = [c for c in CONTEXT if c in d]
    parts = []
    for f in FIELDS:
        g = d[fill_mask(d, f)]
        raw = col(g, f"{f}_raw")
        parts.append(pd.DataFrame({
            "uid": g["uid"], "coyno": g["coyno"], "year_end_date": g["year_end_date"], "field": f,
            "value": g[f], "status": col(g, f"{f}_status"), "layout": col(g, "layout"),
            "raw": raw, "label_kind": raw.map(label_kind) if f == TURNOVER else "", **{c: g[c] for c in context}}))
    out = pd.concat(parts, ignore_index=True)
    return out.sort_values(KEY + ["field"]).reset_index(drop=True)


def summarise(d: pd.DataFrame, fills: pd.DataFrame) -> pd.DataFrame:
    """Per field, on PDF-route rows: blanks, fills and product coverage before and after;
    then turnover fills per label_kind (other columns blank)."""
    pdf = d["source_dataset"] == PDF_ROUTE
    n = int(pdf.sum())
    rows = []
    for f in FIELDS:
        blank = pdf & (d[f"cur_{f}"] == "")
        filled = int(fill_mask(d, f).sum())
        rows.append({"field": f, "label_kind": "", "n_pdf_rows": n, "n_product_blank": int(blank.sum()),
                     "n_fills": filled,
                     "coverage_before": round((n - blank.sum()) / n, 4) if n else 0.0,
                     "coverage_after": round((n - blank.sum() + filled) / n, 4) if n else 0.0})
    kinds = fills.loc[fills["field"] == TURNOVER, "label_kind"].value_counts().sort_index()
    rows += [{"field": TURNOVER, "label_kind": k, "n_pdf_rows": "", "n_product_blank": "", "n_fills": int(v),
              "coverage_before": "", "coverage_after": ""} for k, v in kinds.items()]
    return pd.DataFrame(rows)


def main() -> None:
    ap = argparse.ArgumentParser(description="Propose high-confidence fills for blank PDF-route product cells.")
    ap.add_argument("--study-set", type=Path, default=OUT_DIR / "study_set.csv")
    ap.add_argument("--extraction", type=Path, default=OUT_DIR / "extraction.csv")
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR)
    a = ap.parse_args()

    d = join(read(a.study_set), read(a.extraction))
    fills = make_fills(d)
    summary = summarise(d, fills)
    a.out_dir.mkdir(parents=True, exist_ok=True)
    write_csv_atomic(fills, a.out_dir / "proposed_fills.csv")
    write_csv_atomic(summary, a.out_dir / "proposed_fills_summary.csv")
    print(f"{len(fills):,} proposed fills on {len(fills.drop_duplicates(KEY)):,} company-years")
    print(summary.to_string(index=False), flush=True)


if __name__ == "__main__":
    main()
