"""Rules-based extraction of five current-year figures from the OCR'd markdown accounts of
Community Interest Companies, for every row of the evaluation set (output/study_set.csv).

No language model: plain line rules. Pipe-table rows and plain lines are matched by their label
squashed to lowercase letters ("Netcurrentassets", "NET CURRENT ASSETS" and "Net current
assets/(liabilities)" all read alike); every field takes the first qualifying match in document
order. The three balance-sheet figures are checked against current assets - creditors = net
current assets: a match makes them high confidence, a few OCR misreadings are repaired when exactly
one repair balances, and one missing figure is derived from the other two. Optionally
(--cic34-cut on) everything from the CIC34 community interest report onward is ignored.

Usage: python find_cic_financials.py [--study-set output/study_set.csv] [--split dev|test|all]
       [--limit N] [--seed 42] [--workers N] [--cic34-cut on|off] [--out output/extraction.csv]
"""
from __future__ import annotations

import argparse
import itertools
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
BREAKDOWN_MAX = 5_000  # a staff-breakdown total above this is money, not people
RAW_LEN = 200
EMP_WINDOW = 15  # lines after an employees heading in which a staff breakdown's total row is read
FOLLOWS_WINDOW = 6  # lines after an employees label without a number in which a bare count is read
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
# Companies House online-filing template: colon-terminated labels ("Total currentassets:")
TEMPLATE = re.compile(r"total\s*current\s*assets\s*[:;]|net\s*current\s*assets\s*\(\s*liabilities\s*\)\s*[:;]"
                      r"|total\s*net\s*assets\s*\(\s*liabilities\s*\)\s*[:;]", re.I)


def squash(s: str) -> str:
    return re.sub(r"[^a-z]", "", s.lower())


def layout_of(text: str) -> str:
    return "online_template" if TEMPLATE.search(text) else "other"


def is_cic34_start(line: str) -> bool:
    return bool(CIC34_HEADING.match(line) or CIC34_PART1.match(line)
                or (not line.lstrip().startswith("|") and len(line) < 80 and CIC34_TITLE.fullmatch(squash(line))))


def is_data_line(line: str) -> bool:
    """A balance-sheet line with a number, or a table row with two number cells or a money-shaped
    number (not a contents row like "|Balance sheet|4|")."""
    if not re.search(r"\d", line):
        return False
    if BS_LINE.search(line):
        return True
    s = line.strip()
    cells = (s[1:-1] if s.endswith("|") else s[1:]).split("|")
    return s.startswith("|") and (sum(bool(re.search(r"\d", c)) for c in cells[1:]) >= 2
                                  or bool(re.search(r"\d,\d{3}|\(\s*\d", s)))


def accounts_lines(text: str, cut: bool = False) -> list[str]:
    """Lines of the document, picture text opened up (<br> = new line). With cut, everything from
    the first CIC34 heading after the first figures line is dropped (a contents entry naming the
    report on page 1 does not cut)."""
    lines = PICTURE.sub("\n", text.replace("**", "")).splitlines()
    if not cut:
        return lines
    first = next((i for i, line in enumerate(lines) if is_data_line(line)), -1)
    end = next((i for i in range(first + 1, len(lines)) if is_cic34_start(lines[i])), len(lines))
    return lines[:end]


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
O_ZERO = re.compile(r"[£\s]*[Oo0]+[\s.]*")  # "O", "OO": letter O read for zero
JUNK_O = re.compile(r"[£\s]*[Oo]+[\s.]*")  # letter-only O cell: a nil reading, or noise before two numbers
L_FOR_ONE = re.compile(r"(?<![A-Za-z])[lI](?=[\d,])|(?<=[\d,])[lI](?![A-Za-z])")  # "l6" -> 16, not words
NOTE_IN_CELL = re.compile(r"(?:[1-9]|[1-3]\d|40)\s+(?=\(\s*\d|\d{1,3},\d{3})")  # "7 (5,590)": note 7
SPACED = re.compile(r"(?<![\d,.])([1-9]\d{0,2})((?: \d{3})+)(?![\d,.])")  # "71 761": space for a comma
NIL_WORD = re.compile(r"[\s:;£=-]*(?:nil|none)\b", re.I)
NOTE_REF = re.compile(r"\s*(?:[1-9]|[1-3]\d|40)\s*")
BIG = re.compile(r"\d[,.]\d{3}|\(\s*\d|\d{3}")  # a money-shaped number: grouped, bracketed or 3+ digits
TRAILING_O = re.compile(r"\s([Oo0]+)\s*$")  # "Total currentassets: O"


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


def clean_cell(cell: str) -> str:
    """Drop a merged year heading ("2021 £ 2,306") and a note number before the value ("7 (5,590)"),
    read l/I between digits as 1, and join space-separated thousands ("71 761")."""
    s = cell.strip()
    m = MERGED_YEAR.match(s)
    if m:
        s = s[m.end():]
    s = L_FOR_ONE.sub("1", s)
    m = NOTE_IN_CELL.match(s)
    if m:
        s = s[m.end():]
    return SPACED.sub(lambda g: g.group(1) + g.group(2).replace(" ", ""), s)


def cell_value(cell: str, money: bool = True) -> tuple[float | None, str]:
    """(value, status) of a table cell; status parsed, nil, or "" for no value. Stray OCR marks
    around digits are ignored."""
    s = clean_cell(cell)
    if not s:
        return None, ""
    if NIL_CELL.fullmatch(s) or O_ZERO.fullmatch(s):
        return 0.0, "nil"
    m = TOKEN.search(s)
    v = to_number(m.group(), money) if m else None
    if v is None:
        return None, ""
    return v, "nil" if v == 0 else "parsed"


def glue(digit_cell: str, value_cell: str) -> float | None:
    """A one- or two-digit cell read as the leading digits of the next cell ("2|0,140" = 20,140)."""
    m = TOKEN.search(clean_cell(value_cell))
    if not m:
        return None
    tok = m.group().replace(" ", "")
    v = to_number(digit_cell.strip() + tok.strip("()-"))
    if v is None:
        return None
    return -v if tok.startswith(("(", "-")) or tok.endswith(")") else v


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
EMP_STEM = r"(?:(?<!un)(?:em|ern|en)ploy[a-z]{0,4})"  # employees, employed, OCR "employces", "ernployees"
EMP_LABEL = re.compile(r"(?:average|avg)[a-z]{0,12}?numberof[a-z]{0,8}?(?:" + EMP_STEM + r"|staff|persons)"
                       r"|numberof[a-z]{0,8}?(?:" + EMP_STEM + r"|staff)|staffnumbers|averageheadcount")
COUNT_FIRST = re.compile(r"\b(?:were|was|had|employed|employs|employing)\s+(\d{1,5}(?:\.5)?)\s+"
                         r"(?:(?:full|part)[- ]time\s+|paid\s+)?(?:employees|members\s+of\s+staff|staff)\b", re.I)
NO_EMP = re.compile(r"\bno\s+(?:paid\s+)?(?:employees|staff)\b"
                    r"|\b(?:did|does|do)\s+not\s+(?:have|employ)\s+any\s+(?:paid\s+)?(?:employees|staff)\b", re.I)
BARE_COUNT = re.compile(r"\W*(\d{1,5}(?:\.5)?)(?![.\d])\s*(?:\([^)]*\)?)?\W*")  # "7 (2022: 7) ;"
STAFF_COSTS = re.compile(r"wage|salar|nationalinsurance|socialsecurity|pension")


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


def field_label(lab: str) -> str | None:
    return next((f for f, p in ROW_LABELS.items() if p.fullmatch(lab)), None)


# ---------- table rows ----------
def new_table() -> dict:
    return {"notes": None, "years": [], "prior_first": False, "ncells": 0, "rows": []}


def set_years(table: dict, years: list[tuple[int, int]], ncells: int, year_end: int | None) -> None:
    """Prior year first when the year-end year is the last heading year; without a usable
    year-end year, when the headings rise by at most two years (OCR "2027" for 2021 is not)."""
    ys = [y for _, y in years]
    if year_end in ys:
        prior_first = ys[-1] == year_end and ys[0] != year_end
    else:
        prior_first = ys[0] < ys[-1] <= ys[0] + 2
    table.update(years=years, ncells=ncells, prior_first=prior_first)


def row_value(cells: list[str], start: int, table: dict, money: bool = True,
              glue_row: bool = False) -> tuple[float, str, float | None] | None:
    """(current-year value, status, alternative reading) of a table row.

    This year is the first number after the label and notes (the last when the year heading runs
    prior year first). Without a notes heading, a bare 1-40 right after the label followed by a
    money-shaped number is a note reference. A junk nil marker ("_") before two numbers is noise.
    On template current-assets / net-current-assets rows (glue_row: these carry no notes) a single
    digit in the notes position is the value's split leading digit ("2|0,140" = 20,140); the
    unglued reading is kept as the alternative. Elsewhere the notes cell is a real note."""
    notes = table["notes"]
    nums = []
    for i in range(start, len(cells)):
        if i != notes:
            v, st = cell_value(cells[i], money)
            if st:
                nums.append((i, v, st))
    if not nums:
        return None
    split_i = notes
    if (money and notes is None and len(nums) >= 2 and nums[0][0] == start and NOTE_REF.fullmatch(cells[start])
            and BIG.search(cells[nums[1][0]])):
        split_i = nums.pop(0)[0]
    if (not table["prior_first"] and len(nums) >= 3 and nums[0][2] == "nil"
            and (NIL_CELL.fullmatch(cells[nums[0][0]].strip()) or JUNK_O.fullmatch(cells[nums[0][0]]))):
        nums.pop(0)
    i, v, st = nums[-1] if table["prior_first"] else nums[0]
    ys = table["years"]
    if not table["prior_first"] and len(ys) == 2 and len(cells) == table["ncells"] and i >= ys[1][0]:
        return None  # this year's cell is blank; the number is last year's
    alt = None
    if glue_row and split_i is not None and i == split_i + 1 and re.fullmatch(r"\s*\d\s*", cells[split_i]):
        g = glue(cells[split_i], cells[i])
        if g is not None:
            v, alt, st = g, v, "nil" if g == 0 else "parsed"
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


def cost_table(table: dict) -> bool:
    return any("£" in raw or STAFF_COSTS.search(squash(raw)) for _, _, raw in table["rows"])


def table_row(s: str, table: dict, ctx: dict) -> None:
    cells = (s[1:-1] if s.endswith("|") and len(s) > 1 else s[1:]).split("|")
    li = label_index(cells)
    m = TRAILING_O.search(cells[li])
    if m and field_label(NOTES_AFFIX.sub("", squash(cells[li][:m.start()]))):  # "Total currentassets: O|O|"
        cells = cells[:li] + [cells[li][:m.start()], m.group(1)] + cells[li + 1:]
    start = li + 1
    label = squash(cells[li])
    lab = NOTES_AFFIX.sub("", label)
    for i in range(start, len(cells)):
        if squash(cells[i]) in ("note", "notes") and not re.search(r"\d", cells[i]):
            table["notes"] = i

    years = header_years(cells, start)
    if years and (len({y for _, y in years}) > 1 or not field_label(lab)):
        set_years(table, years, len(cells), ctx["year"])
        table["rows"].append(("hdr", None, s))
        if EMP_LABEL.search(label):
            ctx["pending"] = EMP_WINDOW
        return
    merged = merged_years(cells, start)
    if merged:
        set_years(table, merged, len(cells), ctx["year"])
    field = field_label(lab)
    val = row_value(cells, start, table, glue_row=ctx["template"] and field in (CA, NCA))
    table["rows"].append((lab, val, s))

    if EMPLOYEES not in ctx["found"] and "remuner" not in label:
        is_emp = bool(EMP_LABEL.search(label))
        if is_emp or (ctx["pending"] > 0 and (lab == "" or lab.startswith("total"))):
            ev = row_value(cells, start, table, money=False)
            ok = bool(ev) and valid_emp(ev[0])
            if ok and not is_emp:  # a breakdown total: not money, not a staff-costs table
                ok = ev[0] <= BREAKDOWN_MAX and not re.search(r"\d,\d{3}", s) and not cost_table(table)
            if ok:
                take(ctx, EMPLOYEES, ev[0], ev[1], s, "high" if is_emp else "review")
            elif is_emp:
                ctx["pending"], ctx["follows"] = EMP_WINDOW, FOLLOWS_WINDOW
    if val is None or field is None or not wanted(ctx, field):
        return
    v, status, alt = val
    if field == CR:
        if lab.startswith(("amount", "falling")):  # bare "Amounts falling due ...": needs a Creditors heading above
            prev = next((r[0] for r in reversed(table["rows"][:-1]) if r[0] not in ("", "hdr")), "")
            if not prev.startswith("creditor"):
                return
        if CA not in ctx["found"]:
            sub = subtotal(table["rows"])
            if sub:
                (cv, cst, calt), raw = sub
                take(ctx, CA, cv, cst, raw, alt=calt)
        ctx["ca_closed"] = True
        v, alt = abs(v), abs(alt) if alt is not None else None
    if field == NCA and liabilities_only(lab) and v > 0:
        v, alt = -v, -alt if alt is not None else None
    take(ctx, field, v, status, s, "high" if field == TURNOVER else "review", alt)


# ---------- plain lines ----------
def text_line(s: str, ctx: dict) -> None:
    low = s.lower()
    found = ctx["found"]
    if not re.search(r"\d|nil|none", low):
        if EMPLOYEES not in found:
            if NO_EMP.search(s):
                take(ctx, EMPLOYEES, 0.0, "nil", s)
            elif ("employ" in low or "staff" in low or "ploy" in low) and EMP_LABEL.search(squash(s)):
                ctx["pending"], ctx["follows"] = EMP_WINDOW, FOLLOWS_WINDOW
        return
    if EMPLOYEES not in found and ctx["follows"] > 0:
        b = BARE_COUNT.fullmatch(s)
        if b and valid_emp(float(b.group(1))) and float(b.group(1)) <= BREAKDOWN_MAX:
            v = float(b.group(1))
            take(ctx, EMPLOYEES, v, "nil" if v == 0 else "parsed", s)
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
                ctx["pending"], ctx["follows"] = EMP_WINDOW, FOLLOWS_WINDOW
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


def lead_one(v: float) -> float | None:
    """The value with its leading digit read as 1 (the template's OCR reads 1 as 2, 4 or 7)."""
    if not float(v).is_integer():
        return None
    d = str(int(abs(v)))
    if len(d) < 2 or d[0] not in "247":
        return None
    return float("1" + d[1:]) * (1 if v >= 0 else -1)


def candidates(r: dict, field: str) -> list[float]:
    """Default reading first, then at most three repairs: the other glue reading, leading digit
    as 1, and (net current assets only) the opposite sign."""
    out = [r["value"]]
    extra = [r["alt"], lead_one(r["value"])] + ([-r["value"]] if field == NCA else [])
    for c in extra:
        if c is not None and all(abs(c - o) > 0.5 for o in out):
            out.append(c)
    return out


def reconcile(found: dict) -> None:
    """current assets - creditors = net current assets. All three present: the combination of
    candidate readings that balances with the fewest changes wins if it is the only one; changed
    figures are review, unchanged high. No balancing or a tie: defaults kept, all review. Exactly
    two present: derive the third (review)."""
    got = {f: found[f] for f in BALANCE if f in found}
    if len(got) == 3:
        cands = {f: candidates(got[f], f) for f in BALANCE}
        passing = [combo for combo in itertools.product(*(range(len(cands[f])) for f in BALANCE))
                   if balances(*(cands[f][i] for f, i in zip(BALANCE, combo)))]
        if passing:
            fewest = min(sum(i > 0 for i in p) for p in passing)
            best = [p for p in passing if sum(i > 0 for i in p) == fewest]
            if len(best) == 1:
                for f, i in zip(BALANCE, best[0]):
                    if i:
                        got[f].update(value=cands[f][i], confidence="review")
                    else:
                        got[f]["confidence"] = "high"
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


def extract(text: str, year_end: str = "", cut: bool = False) -> dict[str, dict]:
    """field -> {value, status, confidence, raw} for the fields found in one document."""
    ctx: dict = {"found": {}, "pending": 0, "follows": 0, "ca_closed": False,
                 "year": int(year_end[:4]) if year_end[:4].isdigit() else None,
                 "template": layout_of(text) == "online_template"}
    table = None
    for line in accounts_lines(text, cut):
        s = line.strip()
        ctx["pending"] = max(0, ctx["pending"] - 1)
        ctx["follows"] = max(0, ctx["follows"] - 1)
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


COLUMNS = KEY + ["layout"] + [c for f in FIELDS for c in (f, f"{f}_status", f"{f}_confidence", f"{f}_raw")]


def extract_file(task: tuple[str, str, str, bool]) -> dict[str, str]:
    """Worker: one study-set row -> one output row (all not_found if the file cannot be read)."""
    coyno, year_end, path, cut = task
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    return {"coyno": coyno, "year_end_date": year_end, "layout": layout_of(text),
            **output_row(extract(text, year_end, cut))}


def main() -> None:
    ap = argparse.ArgumentParser(description="Extract five current-year figures from CIC markdown accounts.")
    ap.add_argument("--study-set", type=Path, default=OUT_DIR / "study_set.csv")
    ap.add_argument("--split", choices=["dev", "test", "all"], default="all")
    ap.add_argument("--limit", type=int, default=None, help="random sample of N rows, for quick iterations")
    ap.add_argument("--seed", type=int, default=SEED, help="sample seed for --limit")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--cic34-cut", choices=["on", "off"], default="off",
                    help="on: ignore everything from the CIC34 community interest report onward")
    ap.add_argument("--out", type=Path, default=OUT_DIR / "extraction.csv")
    a = ap.parse_args()

    study = pd.read_csv(a.study_set, dtype=str, keep_default_na=False,
                        usecols=["coyno", "year_end_date", "file_path", "split"])
    if a.split != "all":
        study = study[study["split"] == a.split]
    study = study.drop_duplicates(KEY)
    if a.limit:
        study = study.sample(n=min(a.limit, len(study)), random_state=a.seed)
    cut = a.cic34_cut == "on"
    tasks = [(c, y, p, cut) for c, y, p in zip(study["coyno"].str.zfill(8), study["year_end_date"], study["file_path"])]
    n_missing = sum(not os.path.exists(t[2]) for t in tasks)
    print(f"{len(tasks):,} company-years ({a.split}), {n_missing:,} files missing, {a.workers} workers, "
          f"CIC34 cut {a.cic34_cut}", flush=True)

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
        print("\nLayout\n" + out["layout"].value_counts().to_string(), flush=True)
    print(f"\nwritten: {a.out}", flush=True)


if __name__ == "__main__":
    main()
