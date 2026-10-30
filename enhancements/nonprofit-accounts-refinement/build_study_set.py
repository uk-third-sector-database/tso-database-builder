"""Evaluation set for a regex extractor of five figures from CIC accounts in the local Braw corpus.

One row per CIC company-year that is both in the corpus index (GB-COH markdown) and in the
nonprofit accounts product (company number + corpus year_end_date == product period_end). Each row
carries the product's current values, XBRL truth values (product values read directly from
XBRL, nothing filled from PDFs or prior years) and hand-checked corrections where they exist, and
a dev/test split fixed per company.

Usage: python build_study_set.py [--spine-zip ...] [--index ...] [--product-zip ...] [--corrections ...] [--out-dir ...]
"""
from __future__ import annotations

import argparse
import hashlib
import os
import zipfile
from pathlib import Path

import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
SPINE_ZIP = Path(r"C:\Users\diarm\Dropbox\cso-spine\data\output\tcss-spine-Jul2026.zip")
SPINE_MEMBER = "TSCS_spine.spine.csv"
CORPUS_DIR = Path(r"D:\braw-corpus\markdown")
PRODUCT_ZIP = Path(r"C:\Users\diarm\Braw Data\DataAnalysis - TheDecelerator\data\financial-history"
                   r"\tcss-nonprofit-accounts-Aug2026.zip")
PRODUCT_MEMBER = "cso-spine-nonprofit-company-accounts-combined-2026-08-18-spine-v1.3.csv"
CORRECTIONS = Path(r"C:\Users\diarm\Dropbox\research-papers\social-care-cics\data\validation"
                   r"\findata-cic-corrections-20261013-133924.csv")
OUT_DIR = SCRIPT_DIR / "output"

COH = "GB-COH-"
TEST_SHARE = 20  # percent of companies in the test split
EMPLOYEES = "average_number_employees_during_period"
FIELDS = ["turnover_gross_operating_revenue", "current_assets", "creditors_due_within_one_year",
          "net_current_assets_liabilities", EMPLOYEES]
CORR_FIELDS = {  # field -> corrections column (no turnover in the corrections file)
    "current_assets": "final_current_assets",
    "creditors_due_within_one_year": "final_current_liabilities",
    "net_current_assets_liabilities": "final_net_current_assets_liabilities",
    EMPLOYEES: "final_average_number_employees_during_period",
}
CONTEXT = ["source_dataset", "file_type", "run_code", "from_prior_year"]
PRODUCT_COLS = (["uid", "coyno", "period_end", "source_file", "prior_backfilled_fields", "financial_cell_sources",
                 "csotype"] + CONTEXT + FIELDS)
KEY = ["coyno", "year_end_date"]


# ---------- atomic writes ----------
def write_csv_atomic(df: pd.DataFrame, path: Path) -> None:
    tmp = path.with_name(path.name + ".tmp")
    df.to_csv(tmp, index=False)
    os.replace(tmp, path)


# ---------- split ----------
def assign_split(coyno: str) -> str:
    """dev or test, fixed per company: the first 8 hex digits of sha256(company number) mod 100."""
    return "test" if int(hashlib.sha256(coyno.encode()).hexdigest()[:8], 16) % 100 < TEST_SHARE else "dev"


# ---------- inputs ----------
def read_zip_csv(path: Path, member: str, usecols: list[str], **kw) -> pd.DataFrame:
    with zipfile.ZipFile(path) as z, z.open(member) as f:
        return pd.read_csv(f, dtype=str, keep_default_na=False, usecols=usecols, **kw)


def load_cic_numbers(path: Path) -> set[str]:
    """Company numbers of Spine CICs (cso_type == CIC, uid GB-COH-<number>)."""
    sp = read_zip_csv(path, SPINE_MEMBER, ["uid", "cso_type"])
    uids = sp.loc[sp["cso_type"] == "CIC", "uid"]
    other = int((~uids.str.startswith(COH)).sum())
    print(f"spine: {len(uids):,} CIC uids ({other:,} not GB-COH, ignored)", flush=True)
    return {u[len(COH):] for u in uids if u.startswith(COH)}


def load_index(path: Path, cics: set[str], corpus_dir: Path) -> pd.DataFrame:
    """GB-COH corpus documents of Spine CICs; file_path made absolute."""
    idx = pd.read_csv(path, dtype=str, keep_default_na=False,
                      usecols=["file_path", "jurisdiction", "charity_number", "year_end_date"])
    idx = idx[(idx["jurisdiction"] == "GB-COH") & idx["charity_number"].isin(cics)]
    idx = idx.rename(columns={"charity_number": "coyno"}).drop_duplicates(KEY)
    idx["file_path"] = [str(corpus_dir / p) for p in idx["file_path"]]
    return idx[KEY + ["file_path"]]


def load_product(path: Path) -> pd.DataFrame:
    """CIC rows of the nonprofit accounts product, read in chunks (the CSV is ~830 MB)."""
    parts = []
    with zipfile.ZipFile(path) as z, z.open(PRODUCT_MEMBER) as f:
        for chunk in pd.read_csv(f, dtype=str, keep_default_na=False, usecols=PRODUCT_COLS, chunksize=200_000):
            parts.append(chunk[chunk["csotype"] == "CIC"])
    return pd.concat(parts, ignore_index=True).rename(columns={"period_end": "year_end_date"})


def listed(cell: str) -> set[str]:
    return {x.strip() for x in cell.split(",") if x.strip()}


def xbrl_truth(p: pd.DataFrame) -> pd.DataFrame:
    """Product value only where it came straight from XBRL: an xbrl row, not carried from a prior
    year, and the field not filled from the PDF route or back-filled from another year."""
    base = (p["source_dataset"] == "xbrl") & (p["from_prior_year"].str.lower() != "true")
    out = pd.DataFrame(index=p.index)
    for f in FIELDS:
        own = pd.Series([f not in listed(a) and f not in listed(b)
                         for a, b in zip(p["financial_cell_sources"], p["prior_backfilled_fields"])],
                        index=p.index, dtype=bool)
        ok = base & own
        out[f"xbrl_{f}"] = p[f].where(ok, "")
    return out


def load_corrections(path: Path) -> pd.DataFrame:
    """Kept corrections (reviewers agreed, figures add up or not checked), one row per company-year.
    Where several kept rows give different values for a field, that field is left blank."""
    c = pd.read_csv(path, dtype=str, keep_default_na=False)
    flag = lambda col: c[col].str.strip().str.upper()
    kept = c[(flag("reviewers_disagreed") != "TRUE") & (flag("adds_up") != "FALSE")].copy()
    num = kept["company_number"].str.strip()
    kept["coyno"] = num.where(~num.str.isdigit(), num.str.zfill(8))
    kept["year_end_date"] = kept["period_end"].str.strip()
    cols = {src: f"corr_{f}" for f, src in CORR_FIELDS.items()}
    kept = kept[KEY + list(cols)].rename(columns=cols)
    out = kept.groupby(KEY, as_index=False).agg(
        lambda s: s[s != ""].iloc[0] if s[s != ""].nunique() == 1 else "")
    print(f"corrections: {len(c):,} rows, {len(kept):,} kept, {len(out):,} company-years", flush=True)
    return out


# ---------- build ----------
def build(index: pd.DataFrame, product: pd.DataFrame, corrections: pd.DataFrame) -> pd.DataFrame:
    n_rows = product.groupby(KEY)["uid"].transform("size")
    product = product.assign(dup_key=n_rows > 1)
    product = pd.concat([product, xbrl_truth(product)], axis=1).drop_duplicates(KEY)  # first row per key
    product = product.rename(columns={f: f"cur_{f}" for f in FIELDS})
    d = index.merge(product, on=KEY, how="inner").merge(corrections, on=KEY, how="left")
    d["split"] = d["coyno"].map(assign_split)
    cols = (["uid", "coyno", "year_end_date", "file_path", "split"] + CONTEXT + ["dup_key"]
            + [f"cur_{f}" for f in FIELDS] + [f"xbrl_{f}" for f in FIELDS] + [f"corr_{f}" for f in CORR_FIELDS])
    return d[cols].fillna("").sort_values(KEY).reset_index(drop=True)


def print_summary(d: pd.DataFrame) -> None:
    print(f"study set: {len(d):,} company-years, {d['coyno'].nunique():,} companies, "
          f"{int(d['dup_key'].sum()):,} on duplicated product keys (not scored)")
    print(d.groupby("split").agg(rows=("coyno", "size"), companies=("coyno", "nunique")).to_string())
    rows = [{"field": f, "source": src, **{s: int((g[f"{src}_{f}"] != "").sum()) for s, g in d.groupby("split")}}
            for src in ("xbrl", "corr") for f in FIELDS if f"{src}_{f}" in d]
    print("truth values per field and source (by split):")
    print(pd.DataFrame(rows).to_string(index=False), flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="Build the CIC accounts evaluation set (corpus x product).")
    ap.add_argument("--spine-zip", type=Path, default=SPINE_ZIP, help=f"Spine release zip (member {SPINE_MEMBER})")
    ap.add_argument("--corpus-dir", type=Path, default=CORPUS_DIR, help="folder holding the markdown and its index")
    ap.add_argument("--index", type=Path, default=None, help="corpus index CSV (default <corpus-dir>/corpus_index.csv)")
    ap.add_argument("--product-zip", type=Path, default=PRODUCT_ZIP, help=f"product zip (member {PRODUCT_MEMBER})")
    ap.add_argument("--corrections", type=Path, default=CORRECTIONS, help="hand-checked CIC corrections CSV")
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR)
    a = ap.parse_args()

    cics = load_cic_numbers(a.spine_zip)
    index = load_index(a.index or a.corpus_dir / "corpus_index.csv", cics, a.corpus_dir)
    print(f"corpus: {len(index):,} GB-COH documents of Spine CICs", flush=True)
    product = load_product(a.product_zip)
    print(f"product: {len(product):,} CIC rows", flush=True)
    d = build(index, product, load_corrections(a.corrections))

    a.out_dir.mkdir(parents=True, exist_ok=True)
    write_csv_atomic(d, a.out_dir / "study_set.csv")
    print_summary(d)


if __name__ == "__main__":
    main()
