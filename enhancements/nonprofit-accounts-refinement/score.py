"""Score an extraction CSV against the CIC evaluation set (output/study_set.csv).

The extraction CSV has coyno, year_end_date and, per field, <field> (the value), optionally
<field>_status, <field>_confidence and <field>_raw. Scores the dev split unless --split test is
given. Company-years on duplicated product keys are never scored.

Usage: python score.py EXTRACTION.csv [--study-set output/study_set.csv] [--split dev|test] [--out-dir output]
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path

import numpy as np
import pandas as pd

from build_study_set import CORR_FIELDS, EMPLOYEES, FIELDS, KEY, OUT_DIR, write_csv_atomic

SOURCES = ["xbrl", "corr"]


# ---------- matching ----------
def num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s, errors="coerce")


def exact(ours: pd.Series, truth: pd.Series, employees: bool) -> pd.Series:
    """Money: within 1. Employees: equal after rounding to a whole number (halves round up)."""
    if employees:
        return np.floor(ours + 0.5) == np.floor(truth + 0.5)
    return (ours - truth).abs() <= 1


def near(ours: pd.Series, truth: pd.Series) -> pd.Series:
    """Within 1% of the truth value, or within 1."""
    return (ours - truth).abs() <= np.maximum(1, 0.01 * truth.abs())


def rate(a: int, b: int) -> float:
    return round(a / b, 4) if b else math.nan


def field_metrics(ours: pd.Series, truth: pd.Series, employees: bool, high: pd.Series | None = None) -> dict:
    """Coverage, exact, near and sign errors on rows with a truth value; plus the exact rate among
    rows where our value has high confidence."""
    high = pd.Series(False, index=ours.index) if high is None else high
    t = truth.notna()
    filled = t & ours.notna()
    ex = t & exact(ours, truth, employees)
    sign = t & exact(-ours, truth, employees) & ~ex  # right magnitude, wrong sign
    n_t, n_f, n_ex = int(t.sum()), int(filled.sum()), int(ex.sum())
    n_near = int((t & near(ours, truth)).sum())
    n_high = int((filled & high).sum())
    return {"n_truth": n_t, "n_filled": n_f, "coverage": rate(n_f, n_t),
            "n_exact": n_ex, "exact_rate": rate(n_ex, n_t), "n_near": n_near, "near_rate": rate(n_near, n_t),
            "n_sign_error": int(sign.sum()), "match_rate_filled": rate(n_ex, n_f),
            "n_high": n_high, "exact_rate_high": rate(int((ex & high).sum()), n_high)}


def versus_product(ours: pd.Series, cur: pd.Series, truth: pd.Series, employees: bool,
                   high: pd.Series | None = None) -> dict:
    """versus_counts on all rows, then (prefixed high_) on rows where our value has high confidence."""
    high = pd.Series(False, index=ours.index) if high is None else high
    out = versus_counts(ours, cur, truth, employees)
    out.update({f"high_{k}": v for k, v in versus_counts(ours[high], cur[high], truth[high], employees).items()})
    return out


def versus_counts(ours: pd.Series, cur: pd.Series, truth: pd.Series, employees: bool) -> dict:
    """On PDF-route product rows: where we add a value the product lacks, and who is right when
    both have a value and disagree."""
    blank_fill = cur.isna() & ours.notna()
    disagree = cur.notna() & ours.notna() & ~exact(ours, cur, employees)
    judged = disagree & truth.notna()
    ours_ok = judged & exact(ours, truth, employees)
    prod_ok = judged & ~ours_ok & exact(cur, truth, employees)
    return {"n_rows": len(ours), "n_product_blank_we_fill": int(blank_fill.sum()),
            "n_blank_fill_with_truth": int((blank_fill & truth.notna()).sum()),
            "n_blank_fill_correct": int((blank_fill & exact(ours, truth, employees)).sum()),
            "n_disagree": int(disagree.sum()), "n_disagree_with_truth": int(judged.sum()),
            "n_ours_right": int(ours_ok.sum()), "n_product_right": int(prod_ok.sum()),
            "n_neither_right": int((judged & ~ours_ok & ~prod_ok).sum())}


def truth_of(d: pd.DataFrame, f: str) -> pd.Series:
    """Best truth for a field: the hand-checked correction, else the XBRL value."""
    corr = num(d[f"corr_{f}"]) if f in CORR_FIELDS else pd.Series(np.nan, index=d.index)
    return corr.fillna(num(d[f"xbrl_{f}"]))


# ---------- inputs ----------
def load_extraction(path: Path) -> pd.DataFrame:
    ext = pd.read_csv(path, dtype=str, keep_default_na=False)
    missing = [c for c in KEY if c not in ext]
    if missing:
        raise SystemExit(f"extraction file lacks {missing}")
    if ext.duplicated(KEY).any():
        raise SystemExit(f"extraction file has {int(ext.duplicated(KEY).sum())} repeated coyno + year_end_date rows")
    keep = [c for c in ext if c in KEY or c == "layout" or any(c == f or c.startswith(f + "_") for f in FIELDS)]
    ext = ext[keep]
    for f in FIELDS:
        if f not in ext:
            print(f"warning: no column {f} in the extraction file, scored as all blank", flush=True)
        for c in (f, f"{f}_status", f"{f}_confidence", f"{f}_raw"):
            if c not in ext:
                ext[c] = ""
    return ext


def join(study: pd.DataFrame, ext: pd.DataFrame, split: str) -> pd.DataFrame:
    s = study[(study["split"] == split) & (study["dup_key"] != "True")]
    d = s.merge(ext, on=KEY, how="left", indicator=True)
    print(f"{split}: {len(s):,} company-years scored, {int((d['_merge'] == 'left_only').sum()):,} "
          f"not in the extraction file (counted as missed)", flush=True)
    return d.drop(columns="_merge").fillna("")


# ---------- scoring ----------
def score(d: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    acc, vs = [], []
    pdf = d["source_dataset"] == "pdf_extraction"
    for f in FIELDS:
        ours, emp, high = num(d[f]), f == EMPLOYEES, d[f"{f}_confidence"] == "high"
        for src in SOURCES:
            if f"{src}_{f}" in d:
                acc.append({"field": f, "source": src, **field_metrics(ours, num(d[f"{src}_{f}"]), emp, high)})
        vs.append({"field": f, "source": "versus_product",
                   **versus_product(ours[pdf], num(d.loc[pdf, f"cur_{f}"]), truth_of(d[pdf], f), emp, high[pdf])})
    return pd.DataFrame(acc), pd.DataFrame(vs)


def errors(d: pd.DataFrame, f: str) -> pd.DataFrame:
    """Missed and mismatched rows for one field, one row per truth source."""
    ours, out = num(d[f]), []
    for src in SOURCES:
        if f"{src}_{f}" not in d:
            continue
        truth = num(d[f"{src}_{f}"])
        bad = truth.notna() & ~exact(ours, truth, f == EMPLOYEES)
        sign = exact(-ours, truth, f == EMPLOYEES)
        kind = np.where(ours.isna(), "missed", np.where(sign, "sign_error", "mismatch"))
        out.append(pd.DataFrame({
            "coyno": d["coyno"], "year_end_date": d["year_end_date"], "file_path": d["file_path"],
            "source_dataset": d["source_dataset"], "truth_source": src, "truth_value": d[f"{src}_{f}"],
            "our_value": d[f], "our_status": d[f"{f}_status"], "our_confidence": d[f"{f}_confidence"],
            "cur_product_value": d[f"cur_{f}"], "error_type": kind, "raw": d[f"{f}_raw"]})[bad])
    return pd.concat(out, ignore_index=True).sort_values(["error_type", "coyno", "year_end_date"])


def main() -> None:
    ap = argparse.ArgumentParser(description="Score an extraction CSV against the CIC evaluation set.")
    ap.add_argument("extraction", type=Path, help="extraction CSV (coyno, year_end_date, <field>[_status|_confidence|_raw])")
    ap.add_argument("--study-set", type=Path, default=OUT_DIR / "study_set.csv")
    ap.add_argument("--split", choices=["dev", "test"], default="dev",
                    help="dev (default); test only for the final, one-off check")
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR)
    a = ap.parse_args()

    study = pd.read_csv(a.study_set, dtype=str, keep_default_na=False)
    d = join(study, load_extraction(a.extraction), a.split)
    acc, vs = score(d)

    a.out_dir.mkdir(parents=True, exist_ok=True)
    name = "score_summary.csv" if a.split == "dev" else "score_summary_test.csv"
    write_csv_atomic(pd.concat([acc, vs], ignore_index=True).assign(split=a.split), a.out_dir / name)
    with pd.option_context("display.width", 200, "display.max_columns", None):
        print("\nAgreement with truth values\n" + acc.to_string(index=False))
        print("\nVersus current product (PDF-route rows; truth = correction, else XBRL)\n" + vs.to_string(index=False))
    if "layout" in d:  # agreement split by document layout, when the extraction file has one
        by = pd.concat([score(g)[0].assign(layout=lay or "not_extracted") for lay, g in d.groupby("layout")],
                       ignore_index=True)
        write_csv_atomic(by.assign(split=a.split), a.out_dir / ("score_by_layout.csv" if a.split == "dev"
                                                                else "score_by_layout_test.csv"))
        with pd.option_context("display.width", 200, "display.max_columns", None):
            print("\nAgreement with truth values by layout\n" + by.to_string(index=False))
    if a.split == "dev":
        (a.out_dir / "errors").mkdir(exist_ok=True)
        for f in FIELDS:
            write_csv_atomic(errors(d, f), a.out_dir / "errors" / f"{f}.csv")
        print(f"\nerror lists: {a.out_dir / 'errors'}", flush=True)


if __name__ == "__main__":
    main()
