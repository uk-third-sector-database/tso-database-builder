"""Rules-based extraction of five current-year figures from the OCR'd markdown accounts of
Community Interest Companies, for every row of the evaluation set (output/study_set.csv).

No language model: plain line rules. Each document is cut where the CIC34 community interest
report starts; pipe-table rows and plain lines are then matched by their label squashed to
lowercase letters ("Netcurrentassets", "NET CURRENT ASSETS" and "Net current assets/(liabilities)"
all read alike). The first labelled row with a value wins. The three balance-sheet figures are
checked against current assets - creditors = net current assets: a match makes them high
confidence, one missing figure is derived from the other two.

Usage: python find_cic_financials.py [--study-set output/study_set.csv] [--split dev|test|all]
       [--limit N] [--seed 42] [--workers N] [--out output/extraction.csv]
"""
from __future__ import annotations

import argparse
import os
import re
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd

from build_study_set import EMPLOYEES, FIELDS, KEY, OUT_DIR, write_csv_atomic

TURNOVER, CA, CR, NCA = FIELDS[:4]
BALANCE = (CA, CR, NCA)
MONEY_MAX = 1e10
EMP_MAX = 100_000
RAW_LEN = 200
EMP_WINDOW = 15  # lines after an employees heading in which a staff breakdown's total row is read
PROGRESS_EVERY = 10_000
SEED = 42

# ---------- text preparation ----------
PICTURE = re.compile(r"<!--\s*(?:Start|End) of picture text\s*-->|<br\s*/?>", re.I)
BS_LINE = re.compile(r"net\s*current|current\s*(?:assets|liabilities)|w[il]th[il]n\s*one\s*year", re.I)
CIC34_HEADING = re.compile(r"\s*#{1,6}.*?(?:community\s*interest\s*(?:company\s*)?(?:annual\s*)?report"
                           r"|\bcic\s*-?\s*34\b)", re.I)
CIC34_PART1 = re.compile(r"\W*part\W{0,3}1\W{0,6}general\s*description", re.I)  # Regulator's template
CIC34_TITLE = re.compile(r"(?:cic)?communityinterest(?:company)?(?:annual)?report")  # a line that is only the title
SEPARATOR = re.compile(r"\|[\s:|-]*-[\s:|-]*")


def squash(s: str) -> str:
    return re.sub(r"[^a-z]", "", s.lower())


def is_cic34_start(line: str) -> bool:
    return bool(CIC34_HEADING.match(line) or CIC34_PART1.match(line)
                or (len(line) < 80 and CIC34_TITLE.fullmatch(squash(line))))


def accounts_lines(text: str) -> list[str]:
    """Lines of the accounts part: picture text opened up (<br> = new line), and everything from
    the first CIC34 heading after the first balance-sheet line dropped (a contents list naming the
    report on page 1 does not cut). With no balance-sheet line the first CIC34 heading cuts."""
    lines = PICTURE.sub("\n", text.replace("**", "")).splitlines()
    bs = next((i for i, line in enumerate(lines) if BS_LINE.search(line)), -1)
    cut = next((i for i in range(bs + 1, len(lines)) if is_cic34_start(lines[i])), len(lines))
    return lines[:cut]


# ---------- numbers ----------
MONTH = (r"(?:january|february|march|april|may|june|july|august|september|october|november|december"
         r"|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\b")
DATE = re.compile(r"\b\d{1,2}[./]\d{1,2}[./](\d{4}|\d{2})\b"  # 31.12.18
                  r"|\b\d{1,2}(?:st|nd|rd|th)?\s+" + MONTH + r"\.?,?\s+(\d{4})", re.I)  # 30 June 2024
YEAR = re.compile(r"\b(?:19[89]\d|20[0-3]\d)\b")
MONTH_WORD = re.compile(r"\b" + MONTH, re.I)
MONTH_AFTER = re.compile(r"\s*(?:st|nd|rd|th)?\s*" + MONTH, re.I)  # "31 March": the 31 is a day
MONTH_BEFORE = re.compile(MONTH + r"\.?\s*$", re.I)
TOKEN = re.compile(r"\(?\s*-?\d(?:[\d,.]*\d)?\s*\)?")  # "( 6,848 )", "9,249)", "-81", "2989.49"
MERGED_YEAR = re.compile(r"\s*(19[89]\d|20[0-3]\d)(?:\s*£\s*|\s+)(?=[(\d-])")  # "2021 £ 2,306"
NIL_CELL = re.compile(r"[£\s]*(?:[-–—_=~]+|nil|none)[\s.]*", re.I)
NIL_WORD = re.compile(r"[\s:;£=-]*(?:nil|none)\b", re.I)
NOTE_REF = re.compile(r"\s*(?:[1-9]|[1-3]\d|40)\s*")


def to_number(tok: str, money: bool = True) -> float | None:
    """One number token. Brackets, even unmatched ("9,249)" when the "(" sits in the cell before),
    or an attached minus make it negative. Money only: "1.380" (dot misread for a comma) = 1380."""
    t = tok.replace(" ", "")
    neg = t.startswith(("(", "-")) or t.endswith(")")
    t = t.strip("()-")
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?", t):
        v = float(t.replace(",", ""))
    elif money and re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", t):
        v = float(re.sub(r"[.,]", "", t))
    else:
        return None  # "97,477107,388", "31.12.18", "1,23"
    v = -v if neg and v else v
    return v if abs(v) < MONEY_MAX else None


def cell_value(cell: str, money: bool = True) -> tuple[float | None, str]:
    """(value, status) of a table cell; status parsed, nil, or "" for no value. A leading year
    merged into the cell ("2021 £ 2,306") is dropped; stray OCR marks around digits are ignored."""
    s = cell.strip()
    m = MERGED_YEAR.match(s)
    if m:
        s = s[m.end():]
    if not s:
        return None, ""
    if NIL_CELL.fullmatch(s):
        return 0.0, "nil"
    m = TOKEN.search(s)
    v = to_number(m.group(), money) if m else None
    if v is None:
        return None, ""
    return v, "nil" if v == 0 else "parsed"


def cell_year(cell: str) -> int | None:
    """Year of a column heading cell ("2023", "2022 £", "31.12.18 £", "13 months to 30 June 2024")."""
    m = DATE.search(cell)
    if m:
        y = m.group(1) or m.group(2)
        return int(y) if len(y) == 4 else int(y) + (1900 if int(y) > 50 else 2000)
    m = YEAR.search(cell)
    if m and not re.search(r"\d", cell[:m.start()] + cell[m.end():]):
        return int(m.group())
    return None


def header_years(cells: list[str], start: int) -> list[tuple[int, int]] | None:
    """(cell index, year) when every cell holding digits is a year heading, else None."""
    out = []
    for i in range(start, len(cells)):
        c = cells[i]
        if not re.search(r"\d", c):
            continue
        y = cell_year(c)
        if y is None:
            if MONTH_WORD.search(c) and "," not in c:  # "31 October" above "2024"
                continue
            return None
        out.append((i, y))
    return out or None


def merged_years(cells: list[str], start: int) -> list[tuple[int, int]] | None:
    """(cell index, year) when every cell holding digits starts with a merged year heading."""
    out = []
    for i in range(start, len(cells)):
        if re.search(r"\d", cells[i]):
            m = MERGED_YEAR.match(cells[i])
            if not m:
                return None
            out.append((i, int(m.group(1))))
    return out or None


def scan(seg: str, money: bool, max_letters: int | None) -> tuple[float, str] | None:
    """First usable number in the text after a label: skips years, dates, percentages, note
    references and (for counts) £ amounts; gives up once more than max_letters letters pass."""
    first = TOKEN.search(seg)
    head = seg[:first.start()] if first else seg
    if NIL_WORD.match(seg) or (not money and re.search(r"\b(?:nil|none|zero)\b", head, re.I)):
        return 0.0, "nil"  # "... was NIL"
    letters, pos = 0, 0
    for m in TOKEN.finditer(seg):
        letters += sum(ch.isalpha() for ch in seg[pos:m.start()])
        pos = m.end()
        if max_letters is not None and letters > max_letters:
            return None
        tok = m.group()
        core = tok.strip("() ").lstrip("-")
        before = seg[max(0, m.start() - 12):m.start()].lower()
        after = seg[m.end():m.end() + 12]
        if (after[:1] in ("%", "/") or MONTH_AFTER.match(after) or MONTH_BEFORE.search(before)
                or "note" in before[-6:]):
            continue
        if YEAR.fullmatch(core) and not before.rstrip().endswith("£"):
            continue
        if not money and "£" in before[-3:]:
            continue
        if money and NOTE_REF.fullmatch(core) and "(" not in tok and TOKEN.search(seg, pos):
            continue
        v = to_number(tok, money)
        if v is not None:
            return v, "nil" if v == 0 else "parsed"
    return None


# ---------- labels ----------
NOTES_AFFIX = re.compile(r"^notes?|notes?$")
ROW_LABELS = {  # fullmatch on the squashed table label
    TURNOVER: re.compile(r"(?:total)?(?:turnover|revenue|sales|income)(?:total)?"),
    CA: re.compile(r"(?:total)?currentassets?(?:total)?"),
    CR: re.compile(r"(?:creditors?|amounts?|falling)[a-z]{0,30}?w[il]th[il]n(?:one)?years?[a-z]{0,6}"
                   r"|(?:total)?currentliabilities"),
    NCA: re.compile(r"(?:total)?netcurrent(?:assets?|liabilit(?:y|ies))+[a-z]{0,6}"),
}
TEXT_LABELS = {  # search in a squashed plain line (flattened statements)
    TURNOVER: re.compile(r"^(?:total)?(?:turnover|revenue|sales|income)"),  # line start only, not prose
    CA: re.compile(r"(?<!net)(?:total)?currentassets"),
    CR: re.compile(r"creditors?[a-z]{0,25}?w[il]th[il]n(?:one)?years?|(?<!net)(?<!less)currentliabilities"),
    NCA: re.compile(r"netcurrent(?:assets|liabilities)(?:assets|liabilities)?"),
}
TEXT_MAX_LETTERS = 8  # letters allowed between a label and its number on a plain line
EMP_LABEL = re.compile(r"(?:average|avg)[a-z]{0,12}?numberof[a-z]{0,8}?(?:employees|staff|persons)"
                       r"|numberof[a-z]{0,8}?(?:employees|staff)|staffnumbers|averageheadcount")
COUNT_FIRST = re.compile(r"\b(?:were|was|had|employed|employs|employing)\s+(\d{1,5}(?:\.5)?)\s+"
                         r"(?:(?:full|part)[- ]time\s+|paid\s+)?(?:employees|members\s+of\s+staff|staff)\b", re.I)
NO_EMP = re.compile(r"\bno\s+(?:paid\s+)?(?:employees|staff)\b"
                    r"|\b(?:did|does|do)\s+not\s+(?:have|employ)\s+any\s+(?:paid\s+)?(?:employees|staff)\b", re.I)


def liabilities_only(label: str) -> bool:
    return "liabilit" in label and "asset" not in label


def valid_emp(v: float) -> bool:
    return 0 <= v <= EMP_MAX and (v * 2).is_integer()


def label_index(cells: list[str]) -> int:
    """Label cell: the first, unless it is empty and the second holds a word ("||Debtors|...")."""
    if len(cells) > 2 and len(squash(cells[0])) < 2:
        second = squash(cells[1])
        if len(second) >= 4 and second not in ("note", "notes"):
            return 1
    return 0


# ---------- table rows ----------
def new_table() -> dict:
    return {"notes": None, "years": [], "prior_first": False, "ncells": 0, "rows": []}


def set_years(table: dict, years: list[tuple[int, int]], ncells: int) -> None:
    ys = [y for _, y in years]
    table.update(years=years, ncells=ncells, prior_first=len(set(ys)) > 1 and ys[0] < ys[-1])


def row_value(cells: list[str], start: int, table: dict, money: bool = True) -> tuple[float, str, float | None] | None:
    """(current-year value, status, alternative) of a table row. The first number after the label
    and notes is this year (the last when the year heading runs prior year first). A small integer
    right after the label with more numbers following is a note reference. The alternative glues a
    one- or two-digit note cell onto the value ("2|9,220" = 29,220), used only if it balances."""
    nums = []
    for i in range(start, len(cells)):
        if i != table["notes"]:
            v, st = cell_value(cells[i], money)
            if st:
                nums.append((i, v, st))
    if not nums:
        return None
    note_i = table["notes"]
    if (money and note_i is None and len(nums) >= 2 and len(nums) > max(len(table["years"]), 1)
            and NOTE_REF.fullmatch(cells[nums[0][0]])):
        note_i = nums.pop(0)[0]
    i, v, st = nums[-1] if table["prior_first"] else nums[0]
    ys = table["years"]
    if not table["prior_first"] and len(ys) >= 2 and len(cells) == table["ncells"] and i >= ys[1][0]:
        return None  # this year's cell is blank; the number is last year's
    alt = None
    if money and note_i is not None and i == note_i + 1 and re.fullmatch(r"\s*\d{1,2}\s*", cells[note_i]) \
            and v.is_integer():
        alt = float(cells[note_i].strip() + str(int(abs(v)))) * (1 if v >= 0 else -1)
    return v, st, alt


def subtotal(rows: list[tuple]) -> tuple | None:
    """Unlabelled current-assets total just above the creditors row (rows[-1]), stepping over at most
    two empty "Creditors" heading rows; a "Creditors" heading carrying a number is that total too."""
    skipped = 0
    for lab, val, raw in reversed(rows[:-1]):
        if lab == "hdr":
            return None
        if val is None and lab in ("", "creditors") and skipped < 2:
            skipped += 1
            continue
        return (val, raw) if val is not None and lab in ("", "total", "creditors") else None
    return None


def take(ctx: dict, field: str, v: float, status: str, raw: str, conf: str = "review", alt: float | None = None) -> None:
    ctx["found"][field] = {"value": v, "status": status, "confidence": conf, "raw": raw.strip()[:RAW_LEN], "alt": alt}


def wanted(ctx: dict, f: str) -> bool:
    return f not in ctx["found"] and not (f == CA and ctx["ca_closed"])


def table_row(s: str, table: dict, ctx: dict) -> None:
    cells = (s[1:-1] if s.endswith("|") and len(s) > 1 else s[1:]).split("|")
    li = label_index(cells)
    start = li + 1
    label = squash(cells[li])
    lab = NOTES_AFFIX.sub("", label)
    for i in range(start, len(cells)):
        if squash(cells[i]) in ("note", "notes") and not re.search(r"\d", cells[i]):
            table["notes"] = i

    years = header_years(cells, start)
    if years and (len({y for _, y in years}) > 1 or not any(p.fullmatch(lab) for p in ROW_LABELS.values())):
        set_years(table, years, len(cells))
        table["rows"].append(("hdr", None, s))
        if EMP_LABEL.search(label):
            ctx["pending"] = EMP_WINDOW
        return
    merged = merged_years(cells, start)
    if merged:
        set_years(table, merged, len(cells))
    val = row_value(cells, start, table)
    table["rows"].append((lab, val, s))

    if EMPLOYEES not in ctx["found"] and "remuner" not in label:
        is_emp = bool(EMP_LABEL.search(label))
        if is_emp or (ctx["pending"] > 0 and (lab == "" or lab.startswith("total"))):
            ev = row_value(cells, start, table, money=False)
            if ev and valid_emp(ev[0]):
                take(ctx, EMPLOYEES, ev[0], ev[1], s, "high" if is_emp else "review")
            elif is_emp:
                ctx["pending"] = EMP_WINDOW
    if val is None:
        return
    v, status, alt = val
    for f, pat in ROW_LABELS.items():
        if not wanted(ctx, f) or not pat.fullmatch(lab):
            continue
        if f == CR:
            if lab.startswith(("amount", "falling")):  # bare "Amounts falling due ...": needs a Creditors heading above
                prev = next((r[0] for r in reversed(table["rows"][:-1]) if r[0] not in ("", "hdr")), "")
                if not prev.startswith("creditor"):
                    continue
            if CA not in ctx["found"]:
                sub = subtotal(table["rows"])
                if sub:
                    (cv, cst, calt), raw = sub
                    take(ctx, CA, cv, cst, raw, alt=calt)
            ctx["ca_closed"] = True
            v, alt = abs(v), abs(alt) if alt is not None else None
        if f == NCA and liabilities_only(lab) and v > 0:
            v, alt = -v, -alt if alt is not None else None
        take(ctx, f, v, status, s, "high" if f == TURNOVER else "review", alt)
        return


# ---------- plain lines ----------
def text_line(s: str, ctx: dict) -> None:
    low = s.lower()
    found = ctx["found"]
    if not re.search(r"\d|nil|none", low):
        if EMPLOYEES not in found:
            if NO_EMP.search(s):
                take(ctx, EMPLOYEES, 0.0, "nil", s)
            elif ("employ" in low or "staff" in low) and EMP_LABEL.search(squash(s)):
                ctx["pending"] = EMP_WINDOW
        return
    idx = [i for i, ch in enumerate(low) if "a" <= ch <= "z"]
    sq = "".join(low[i] for i in idx)

    if EMPLOYEES not in found and "remuner" not in low:
        m = EMP_LABEL.search(sq)
        r = scan(s[idx[m.end() - 1] + 1:][:200], money=False, max_letters=None) if m else None
        if r and valid_emp(r[0]):
            take(ctx, EMPLOYEES, r[0], r[1], s, "high")
        else:
            if m:
                ctx["pending"] = EMP_WINDOW
            c = COUNT_FIRST.search(s)
            if c and valid_emp(float(c.group(1))):
                v = float(c.group(1))
                take(ctx, EMPLOYEES, v, "nil" if v == 0 else "parsed", s)
            elif NO_EMP.search(s):
                take(ctx, EMPLOYEES, 0.0, "nil", s)

    for f, pat in TEXT_LABELS.items():
        if not wanted(ctx, f):
            continue
        m = pat.search(sq)
        if not m:
            continue
        end = idx[m.end() - 1] + 1
        r = scan(s[end:end + 80], money=True, max_letters=TEXT_MAX_LETTERS)
        if r is None:
            continue
        v, status = r
        if f == CR:
            v = abs(v)
            ctx["ca_closed"] = True
        if f == NCA and liabilities_only(m.group()) and v > 0:
            v = -v
        take(ctx, f, v, status, s)


# ---------- accounting identity ----------
def balances(a: float, c: float, n: float) -> bool:
    return abs(a - c - n) <= 1


def reconcile(found: dict) -> None:
    """current assets - creditors = net current assets. All three present: a match makes them
    high; else try one repair (a glued note digit, or the sign of net current assets) and mark the
    repaired figure review; else all review. Exactly two present: derive the third (review)."""
    got = {f: found[f] for f in BALANCE if f in found}
    if len(got) == 3:
        vals = {f: got[f]["value"] for f in BALANCE}
        tries = [(None, None)] + [(f, got[f]["alt"]) for f in BALANCE] + [(NCA, -vals[NCA] or None)]
        for f, alt in tries:
            if f is not None and alt is None:
                continue
            trial = {**vals, **({f: alt} if f else {})}
            if balances(trial[CA], trial[CR], trial[NCA]):
                for g in BALANCE:
                    got[g]["confidence"] = "high"
                if f:
                    got[f].update(value=alt, confidence="review")
                return
    elif len(got) == 2:
        missing = next(f for f in BALANCE if f not in got)
        v = {CA: lambda: found[NCA]["value"] + found[CR]["value"],
             CR: lambda: found[CA]["value"] - found[NCA]["value"],
             NCA: lambda: found[CA]["value"] - found[CR]["value"]}[missing]()
        if missing != NCA and v < -1:
            return  # negative current assets or creditors: the two figures do not fit
        found[missing] = {"value": max(v, 0.0) if missing != NCA else v, "status": "derived",
                          "confidence": "review", "raw": "derived: current assets - creditors = net current assets",
                          "alt": None}


def extract(text: str) -> dict[str, dict]:
    """field -> {value, status, confidence, raw} for the fields found in one document."""
    ctx: dict = {"found": {}, "pending": 0, "ca_closed": False}
    table = None
    for line in accounts_lines(text):
        s = line.strip()
        ctx["pending"] = max(0, ctx["pending"] - 1)
        if s.startswith("|"):
            if SEPARATOR.fullmatch(s):
                continue
            table = table or new_table()
            table_row(s, table, ctx)
        else:
            table = None
            if s:
                text_line(s, ctx)
    reconcile(ctx["found"])
    return ctx["found"]


# ---------- output ----------
def fmt(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else f"{v:.2f}".rstrip("0").rstrip(".")


def output_row(found: dict[str, dict]) -> dict[str, str]:
    out = {}
    for f in FIELDS:
        r = found.get(f)
        out[f] = fmt(r["value"]) if r else ""
        out[f"{f}_status"] = r["status"] if r else "not_found"
        out[f"{f}_confidence"] = r["confidence"] if r else ""
        out[f"{f}_raw"] = r["raw"] if r else ""
    return out


COLUMNS = KEY + [c for f in FIELDS for c in (f, f"{f}_status", f"{f}_confidence", f"{f}_raw")]


def extract_file(task: tuple[str, str, str]) -> dict[str, str]:
    """Worker: one study-set row -> one output row (all not_found if the file cannot be read)."""
    coyno, year_end, path = task
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    return {"coyno": coyno, "year_end_date": year_end, **output_row(extract(text))}


def main() -> None:
    ap = argparse.ArgumentParser(description="Extract five current-year figures from CIC markdown accounts.")
    ap.add_argument("--study-set", type=Path, default=OUT_DIR / "study_set.csv")
    ap.add_argument("--split", choices=["dev", "test", "all"], default="all")
    ap.add_argument("--limit", type=int, default=None, help="random sample of N rows, for quick iterations")
    ap.add_argument("--seed", type=int, default=SEED, help="sample seed for --limit")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--out", type=Path, default=OUT_DIR / "extraction.csv")
    a = ap.parse_args()

    study = pd.read_csv(a.study_set, dtype=str, keep_default_na=False,
                        usecols=["coyno", "year_end_date", "file_path", "split"])
    if a.split != "all":
        study = study[study["split"] == a.split]
    study = study.drop_duplicates(KEY)
    if a.limit:
        study = study.sample(n=min(a.limit, len(study)), random_state=a.seed)
    tasks = list(zip(study["coyno"].str.zfill(8), study["year_end_date"], study["file_path"]))
    n_missing = sum(not os.path.exists(p) for _, _, p in tasks)
    print(f"{len(tasks):,} company-years ({a.split}), {n_missing:,} files missing, {a.workers} workers", flush=True)

    rows = []
    with ProcessPoolExecutor(max_workers=a.workers) as ex:
        for i, row in enumerate(ex.map(extract_file, tasks, chunksize=64), 1):
            rows.append(row)
            if i % PROGRESS_EVERY == 0:
                print(f"  {i:,} / {len(tasks):,}", flush=True)
    out = pd.DataFrame(rows, columns=COLUMNS)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    write_csv_atomic(out, a.out)
    status = pd.DataFrame({f: out[f"{f}_status"].value_counts() for f in FIELDS}).fillna(0).astype(int)
    with pd.option_context("display.width", 200, "display.max_columns", None):
        print("\nStatus counts\n" + status.to_string(), flush=True)
    print(f"\nwritten: {a.out}", flush=True)


if __name__ == "__main__":
    main()
