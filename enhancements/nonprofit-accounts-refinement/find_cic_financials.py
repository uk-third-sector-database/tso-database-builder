"""Rules-based extraction of five current-year figures from the OCR'd markdown accounts of
Community Interest Companies, for every row of the evaluation set (output/study_set.csv).

No language model: plain line rules. Pipe-table rows and plain lines are matched by their label
squashed to lowercase letters ("Netcurrentassets", "NET CURRENT ASSETS" and "Net current
assets/(liabilities)" all read alike); every field takes the first qualifying match in document
order. The three balance-sheet figures are checked against current assets - creditors = net
current assets: a match makes them high confidence, a few OCR misreadings are repaired when exactly
one repair balances, and one missing figure is derived from the other two (current assets also
from its component rows when the identity confirms the sum). The whole document is read.

Usage: python find_cic_financials.py [--study-set output/study_set.csv] [--split dev|test|all]
       [--limit N] [--seed 42] [--workers N] [--out output/extraction.csv]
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
TO_WINDOW = 3  # lines after a plain "Turnover" heading line in which its value line is read
TO_HEAD_WINDOW = 3  # non-blank lines after a plain "Income" heading line in which a table opens its income rows
RUNON_CELL = 120  # a table label cell longer than this is a whole statement run into one cell: read as a plain line

# ---------- text preparation ----------
PICTURE = re.compile(r"<!--\s*(?:Start|End) of picture text\s*-->|<br\s*/?>", re.I)
SEPARATOR = re.compile(r"\|[\s:|-]*-[\s:|-]*")
# Companies House online-filing template: colon-terminated labels ("Total currentassets:")
TEMPLATE = re.compile(r"total\s*current\s*assets\s*[:;]|net\s*current\s*assets\s*\(\s*liabilities\s*\)\s*[:;]"
                      r"|total\s*net\s*assets\s*\(\s*liabilities\s*\)\s*[:;]", re.I)


def squash(s: str) -> str:
    return re.sub(r"[^a-z]", "", s.lower())


def layout_of(text: str) -> str:
    return "online_template" if TEMPLATE.search(text) else "other"


def doc_lines(text: str) -> list[str]:
    """Lines of the whole document, picture text opened up (<br> = new line)."""
    return PICTURE.sub("\n", text.replace("**", "")).splitlines()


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
PENCE = re.compile(r" (\d\d)(?![\d,%/])(?!" + MONTH_AFTER.pattern + ")", re.I)  # "4919 89": pence after one space
# "2021 £ 2,306", "2013 & 347,795", ". 2023 £ 53,740" (OCR marks before the year; not £, so "£ 2000 50" keeps its 2000)
MERGED_YEAR = re.compile(r"[^A-Za-z0-9(£-]*(19[89]\d|20[0-3]\d)(?:\s*[£&€e]\s*|\s+)(?=[(\d-])")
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
LABEL_NUMBER = re.compile(r"\s(\(?[§$]?\d[\d,.]*\)?)\s*$")  # "TURNOVER 12,524": this year merged into the label
FIVE = re.compile(r"(?<![^\s(])[§$](?=\d)")  # "§4,596", "$1,224": OCR for a leading 5
BRACKET_ONE = re.compile(r"(?<=\d)\](?!\d)")  # "43]": OCR for 431
THOUSANDS = re.compile(r"£['’]?000(?![\d,.])|£\s*['’]\s*000(?![\d,.])|£\s*k\b|£\s*thousands?\b", re.I)  # "£000", "£'000", "£k"
SPACED_000 = re.compile(r"£\s+000(?![\d,.])")  # "£ 000": a heading only beside a year or other headings, else a zero
# "rounded to the nearest £'000"; not "raised thousands of pounds" (CIC34 narrative)
DOC_THOUSANDS = re.compile(r"nearest\s*£\s*['’]?\s*000|nearest\s+thousand"
                           r"|(?:presented|stated|expressed|shown)\s+in\s+(?:£\s*['’]?\s*000|thousands)", re.I)
YEAR_HEAD = re.compile(r"\s*(?:19[89]\d|20[0-3]\d)\s*(?:£\s*['’]?\s*(?:000|k)?|no\.?)\s*", re.I)  # "2018 £", "2020 No."
POUND_YEAR = re.compile(r"\s*£?\s*(?:19[89]\d|20[0-3]\d)\s*")  # "£ 2008", "2008": a column heading, never a value (Round 9d)
# "18/19", "2019-20", "FY 2020/2021", "2020/21 £": a financial-year heading if the years run on (see fin_year; Round 10)
FIN_YEAR = re.compile(r"\s*(?:fy\s*)?((?:19|20)?\d\d)\s*[/–-]\s*((?:19|20)?\d\d)\s*£?\s*", re.I)
HEAD_VALUE = re.compile(r"£\s*(?!000[\s.]*$)(\(?\d[\d,. ]*\)?)[\s.]*$")  # "Year to 31 Oct 19 £ 395,398": a heading
#                    cell ending in its value; not "£ 000" (thousands)
# "199 £000", "8 £000", "1998 £ 000": a number then a trailing thousands mark is a heading, never a value (Round 9)
TAIL_000 = re.compile(r"\d\D*£\s*['’]?\s*(?:000|k)[\s.]*$", re.I)
# "Turnover/income - 413", "Turnover co . . - 904": this year a dash (after marks or up to 3 junk letters), then last year's
DASH_NIL = re.compile(r"[\s:;.,_£]*(?:[a-z]{1,3}[\s:;.,_£]*)?[-–—]\s+(?=\(?\d)", re.I)
NIL_TAIL = 30  # characters allowed after a plain-line dash or nil word for it to be high (Round 9)
MONEY_SHAPED = r"\(?\d{1,3}(?:,\d{3})+(?:\.\d\d)?\)?|\(?\d{3,}(?:\.\d\d)?\)?"  # "98,854", "(1,234)", "25539.23"
NUMBER_LINE = re.compile(r"#*\s*£?\s*(" + MONEY_SHAPED + r")(?:\s+£?\s*(?:" + MONEY_SHAPED + r"))?\s*")  # "98,854 79,898"
TO_STOP = re.compile(r"cost|expens|expenditure|charge|payment|wage|salar|depreciation|purchase|overhead|feespaid"
                     r"|feepaid|interestpayable|tax|gross|profit|loss|surplus|deficit")  # rows ending the income rows
#                    under a "Turnover" heading (squashed label, anywhere); a label starting "Receipts" ends them too
CASH_BALANCE = re.compile(r"bankbalance|broughtforward|cashatbank|openingbalance|balanceatstart")  # a balance row
#                    among those income rows: skipped, the rows go on (Round 7d)
# anywhere in a document, makes a bare "Income ... Expenditure" plain line a cash account: review (Round 9d)
OPENING_BALANCE = re.compile(r"openingbalance|openingbankbalance|broughtforward|balanceatstart")  # "balance brought fwd" too
EXPENDITURE_WORD = re.compile(r"expenditure|expenses|costs|outgoings")  # beside a bare "Income" figure (Round 7c)
NARRATIVE_LETTERS = 40  # more letters than this after a plain-line turnover, before any digit: a report sentence
FUND_LETTERS = 2  # letters allowed between fund-column numbers on a plain line


def heading_only(cells: list[str], start: int) -> bool:
    """Value cells all blank, £, notes, or year / date headings: a section heading row, not a row
    with a blank, nil or note-only value. A heading cell ending in its value ("Year to 31 May 21 £
    12,088") is a value."""
    return all(not c.strip() or re.fullmatch(r"[\s£]*", c) or YEAR_HEAD.fullmatch(c) or POUND_YEAR.fullmatch(c)
               or fin_year(c) or (PERIOD_CELL.search(c) and not cell_value(c)[1])
               or squash(c) in ("note", "notes") for c in cells[start:])
PERIOD_CELL = re.compile(r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
                         r"|year\s*ended|period\s*ended|year\s*to\b|\b\d{1,2}/\d{1,2}/\d{2,4}\b", re.I)


def heading_value(s: str) -> str | None:
    """The money-shaped number after a trailing £ in a year or period heading cell ("Period from 1 Aug 15
    to 31 Mar 16 £ 268,434"), else None."""
    m = HEAD_VALUE.search(s)
    return m.group(1) if m and BIG.search(m.group(1)) else None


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
    """Drop a merged year heading ("2021 £ 2,306", ". 2023 £ 53,740") and a note number before the value
    ("7 (5,590)"), read § or $ before a digit as 5, l/I between digits and ] after digits as 1, and
    join space-separated thousands ("71 761")."""
    s = FIVE.sub("5", THOUSANDS.sub(" ", cell).strip())
    m = MERGED_YEAR.match(s)
    if m:
        s = s[m.end():]
    s = L_FOR_ONE.sub("1", s)
    if "(" not in s:  # "(1,234]" is a misread closing bracket, not a 1
        s = BRACKET_ONE.sub("1", s)
    m = NOTE_IN_CELL.match(s)
    if m:
        s = s[m.end():]
    return SPACED.sub(lambda g: g.group(1) + g.group(2).replace(" ", ""), s)


def cell_value(cell: str, money: bool = True) -> tuple[float | None, str]:
    """(value, status) of a table cell; status parsed, nil, or "" for no value. Stray OCR marks
    around digits are ignored. A year, date or period heading ending in £ and a money-shaped number
    gives that number."""
    # a column heading ("2018 £", "199 £000", "£ 2008", "20/21"), never a value
    if YEAR_HEAD.fullmatch(cell) or TAIL_000.search(cell) or POUND_YEAR.fullmatch(cell) or fin_year(cell):
        return None, ""
    s = clean_cell(cell)
    t = heading_value(s) if PERIOD_CELL.search(s) or DATE.search(s) else None
    if t is not None:  # "Year to 31 Oct 19 £ 395,398", "31.05.14 £ 162,067": this year's value after its heading
        s = t
    elif not s or PERIOD_CELL.search(s):  # "Year Ended 31 March2018", "31/03/2019": a heading, not a value
        return None, ""
    if NIL_CELL.fullmatch(s) or O_ZERO.fullmatch(s):
        return 0.0, "nil"
    if s in ("l", "I"):  # a lone 1 read as a letter ("|Debtors||l|")
        return 1.0, "parsed"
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


def fin_year(cell: str) -> int | None:
    """Year a financial-year heading cell ends ("18/19" = 2019, "2019-20" = 2020, "FY 2020/2021" = 2021): two years,
    the second the first plus one (Round 10). Not a fraction or date ("1/2", "31/3", "12/2020")."""
    m = FIN_YEAR.fullmatch(cell)
    if not m:
        return None
    a, b = (int(y) if len(y) == 4 else int(y) + (1900 if int(y) > 50 else 2000) for y in m.groups())
    return b if b == a + 1 and YEAR.fullmatch(str(b)) else None


def cell_year(cell: str) -> int | None:
    """Year of a column heading cell ("2023", "2022 £", "31.12.18 £", "13 months to 30 June 2024", "20/21")."""
    fy = fin_year(cell)
    if fy:
        return fy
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
        c = SPACED_000.sub("", THOUSANDS.sub("", cells[i]))  # "2025 £000" is a 2025 heading
        if not re.search(r"\d", c):
            continue
        # "Year Ended 30/06/16 £ 133,123": a value row, not a heading; "£ 2008" alone is a heading (Round 9d)
        if heading_value(c) and not POUND_YEAR.fullmatch(c):
            return None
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


def scan(seg: str, money: bool, max_letters: int | None) -> tuple[float, str, str, int, int] | None:
    """First usable number in the text after a label: skips years, dates, percentages, note
    references, numbers joined to a letter on either side ("1s", OCR for "is"; "A788", OCR for 1788)
    and (for counts) £ amounts; gives up once more than max_letters letters pass. Money: a dash then a
    number ("Turnover - 413") is this year's nil, two digits after one space are pence ("4919 89"), and
    a k after a £ amount is thousands ("£216k" = 216,000).
    Returns (value, status, the number as written ("" for a dash or nil word), letters passed before it,
    position in seg just after it)."""
    d = DASH_NIL.match(seg) if money else None
    if d:
        return 0.0, "nil", "", sum(ch.isalpha() for ch in d.group()), d.end()
    first = TOKEN.search(seg)
    head = seg[:first.start()] if first else seg
    nil = NIL_WORD.match(seg)
    if nil or (not money and re.search(r"\b(?:nil|none|zero)\b", head, re.I)):
        return 0.0, "nil", "", 0, nil.end() if nil else 0  # "... was NIL"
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
        start, end = m.start() + len(tok) - len(tok.lstrip()), m.start() + len(tok.rstrip())  # the number, no spaces
        kilo = re.match(r" ?k\b", seg[end:], re.I) if money and before.rstrip().endswith("£") else None
        if (after[:1] in ("%", "/") or MONTH_AFTER.match(after) or MONTH_BEFORE.search(before)
                or "note" in before[-6:] or (seg[end:][:1].isalpha() and not kilo)
                or (start and seg[start - 1].isalpha())):
            continue
        if YEAR.fullmatch(core) and not before.rstrip().endswith("£"):
            continue
        if not money and "£" in before[-3:]:
            continue
        if money and NOTE_REF.fullmatch(core) and "(" not in tok and TOKEN.search(seg, pos):
            continue
        v = to_number(tok, money)
        if v is None:
            continue
        if kilo:  # "Turnover reached £216k" = 216,000 (Round 9)
            return v * 1000, "nil" if v == 0 else "parsed", tok.rstrip() + kilo.group(), letters, end + kilo.end()
        p = PENCE.match(seg, end) if money and not re.search(r"[.)]", tok) else None
        if p:  # "21,818 53" = 21,818.53; not "643 291" or "12,345 67,890"
            v, tok = to_number(tok.strip() + "." + p.group(1)) or v, tok.rstrip() + p.group()
        return v, "nil" if v == 0 else "parsed", tok, letters, p.end() if p else end
    return None


# ---------- labels ----------
NOTES_AFFIX = re.compile(r"^notes?|notes?$")
# "Turnover" and its OCR spellings (squashed): tumover, turmover, tarnover, turriover, tumnover, urnover (T lost)
TURNOVER_WORD = r"(?:t(?:u(?:rn|m|rm|rri|mn)|arn)over|urnover)"
TURNOVER_RE = re.compile(TURNOVER_WORD)  # the word alone ("##### Turnover"), or at the start of two merged labels
TO_INCOME = re.compile(TURNOVER_WORD + r"|revenue|sales|income|fees|grant|donat|subscription|contract|service"
                       r"|trading|funding|commission")  # an income row's label under a "Turnover" heading
# Round 8 (income statements with no Turnover row). A plain heading line that opens the next table's income rows
INCOME_HEADING = re.compile(r"incomes?|revenue|" + TURNOVER_WORD + r"|incomingresources|ordinaryincomeexpense")
# a value-less or year-heading row naming the statement (squashed label starts with it) opens the income rows below
STATEMENT_HEAD = re.compile(r"incomestatement|profitandloss|incomeandexpenditure|statementofincome|incomeexpenditure")
INCOME_PART = r"donations?|grants?|fees|subscriptions?|sales|(?:project)?funding|interest|trading|services?|contracts?"
INCOME_GLUED = re.compile(r"incomes?(?=" + INCOME_PART + r")")  # "|INCOME Donations|10,000|": heading + first row
# an income or component row's label (searched); any other valued row cancels income rows opened by a statement name
# or a plain income heading line ("|AuditExemptionStatement |8|" on a contents page; Round 9b)
INCOME_ROW = re.compile(TO_INCOME.pattern + r"|" + INCOME_PART)
# balance-sheet reserves totals (squashed label starts with one): never an income total, they cancel the income rows
RESERVE_TOTALS = ("totalfunds", "totalreserves", "totalequity", "totalnetassets", "capitalandreserves",
                  "shareholdersfunds", "membersfunds", "totalcapital")
# a fund subtotal ("Total Restncted Income", OCR for Restricted): never the turnover, at most a component row (Round 9d)
FUND_SUBTOTAL = re.compile(r"restricted|restncted|designated|endowment")  # "unrestricted" too
# a row starting the reserves part of a balance sheet: no statement name below it opens income rows (Round 9b)
RESERVES_HEAD = re.compile(r"(?:total)?netassets|capitalandreserves")
# a lone income row starting a table, the turnover when a stop row follows it (no "interest": a finance-costs note)
SOLE_INCOME = re.compile(r"donations?|grants?|fees|subscriptions?|sales|(?:project)?funding|trading|services?"
                         r"|contracts?|grantsandfunds|donationsandgrantsreceived|fundingreceived|grantincome|grantsreceived")
# "|income Expenditure|104,031 (113,920)|": an income label merged with the next, both values in one cell
MERGED_HEAD = re.compile(TURNOVER_WORD + r"|(?:total)?income(?!tax|from|funds?|statement|reserve"
                         r"|(?:and)?expenditure(?:account|reserve))|revenue(?!reserve|account)|sales")
# the rest of a merged label: a cost / expense label straight after the income word is the next row ("Cost of sales")
NEXT_LABEL = re.compile(TO_STOP.pattern + r"|administrative")
# ...but these words further on make it one expense or creditor label that starts with an income word ("Sales,
# General and Administrative Expenses", "Income received in advance"; Round 9)
ONE_LABEL = re.compile(NEXT_LABEL.pattern + r"|deferred|advance|payable|accrued")
ROW_LABELS = {  # fullmatch on the squashed table label
    TURNOVER: re.compile(r"(?:total)?(?:" + TURNOVER_WORD + r"(?:revenue|sales|income|[a-z]{0,2})"  # "Turnover an"
                         r"|revenue(?:income)?|sales(?:income|revenue|" + TURNOVER_WORD + r")?"
                         r"|income(?:receivable|received)?|feesreceived|incomingresources|grossincome"
                         r"|incomeandgrants)(?:total)?"),
    CA: re.compile(r"(?:total)?currentassets?(?:total)?"),
    CR: re.compile(r"(?:creditors?|amounts?|falling)[a-z]{0,30}?w[il]th[il]n(?:one)?years?[a-z]{0,6}"
                   r"|creditors?[a-z]{0,20}?lessthan(?:one)?years?[a-z]{0,6}"  # "CREDITORS LESS THAN 1 YEAR"
                   r"|(?:total)?currentliabilities"),
    NCA: re.compile(r"(?:total)?netcurrent(?:assets?|liabilit(?:y|ies))+[a-z]{0,6}"),
}
TEXT_LABELS = {  # search in a squashed plain line (flattened statements)
    TURNOVER: re.compile(r"^(?:notes?|ye|yearended|yearto|periodended|asat)?"  # line start or heading words
                         r"(?P<lab>(?:total)?(?:" + TURNOVER_WORD  # not policy lines ("Turnover is recognised")
                         + r"(?!isrecogn|ismeasured|isstated|isderived|represents|comprises|arises|policy)"
                         r"(?:revenue|sales|income)?|revenue(?!account|reserve|rights|recogn|policy|support)"
                         r"|salesincome|sales|feesreceived|incomingresources|grossincome|incomeandgrants"
                         r"|income(?!funds?|tax|statement|from|andexpenditure|expenditure(?:account|reserve))))"),
    CA: re.compile(r"(?<!net)(?:total)?currentassets"),
    CR: re.compile(r"creditors?[a-z]{0,25}?w[il]th[il]n(?:one)?years?|creditors?[a-z]{0,20}?lessthan(?:one)?years?"
                   r"|(?<!net)(?<!less)currentliabilities"),
    NCA: re.compile(r"netcurrent(?:assets|liabilities)(?:assets|liabilities)?"),
}
TEXT_HIGH = re.compile(r"(?:total)?(?:" + TURNOVER_WORD + r"|income|revenue)|sales(?:income)?"
                       r"|totalincomingresources")  # plain-line turnover labels that can be high (rule J)
TEXT_MAX_LETTERS = 8  # letters allowed between a label and its number on a plain line
# a total income label anywhere on a plain line, "otal" with its T lost to OCR (Round 8 rule 5); not bare "income"
TOTAL_ANYWHERE = re.compile(r"(?P<lab>t?otal(?:income|" + TURNOVER_WORD + r"|revenue|sales|incomingresources))")
# a directors'-report sentence: "Sales turnover in the year under review was £13,707" (Round 8 rule 6). The verb sits
# right before the number, so policy text ("Turnover is recognised ...") and thresholds ("... threshold of £85,000") fail.
# Round 9: the turnover word is the subject, not the object ("... was included in the turnover ... of £750"), no part
# or share of it ("Turnover also includes grant income of £30,480"), and "£216k" is 216,000. Round 9d: always review
# (a hand check found it 60% right: "our sales turnover was £5,825" beside agency commission, report vs accounts)
REPORT_TURNOVER = re.compile(r"\b(?<!staff )(?<!stock )(?<!in the )(?<!to the )(?<!of the )(?<!in )(?<!to )(?<!of )"
                             r"(?:sales\s+)?" + TURNOVER_WORD
                             + r"(?!\s*(?:is\s+recogn|is\s+measured|represents|comprises|arises|policy))"
                             r"(?:(?!threshold|limit|exce|below|above|\b(?:includ(?:e|es|ed|ing)|attributable|proportion"
                             r"|share|part|element|portion)\b).){0,60}?"
                             r"\b(?P<verb>was|were|of|amounted\s+to|totall?ed|reached)[^\w£]{0,3}(?P<pound>£)?\s?(?P<num>"
                             + MONEY_SHAPED + r")(?P<k>\s?k\b)?(?!\s*%)")
# Round 9c: audit-exemption conditions ("- Having a turnover of £632,000 or less") are not the company's turnover.
# "of" is the verb only after a word saying the company had it, within the sentence's last 40 characters
REPORT_OF_SUBJECT = re.compile(r"\b(?:achieved|generated|recorded|reported|had|has|with|made|delivered|produced|saw"
                               r"|total)\b")
# a limit within 40 characters after the number ("more than" covers "not more than", "exceed" covers "exceeding")
REPORT_LIMIT = re.compile(r"\bor\s+(?:less|more|under|over)\b|(?:less|more)\s+than|exceed|threshold|limit|exempt"
                          r"|qualif|small\s+compan|micro|criteria|conditions")
# a list item stating a s.477 / s.382 condition: "-", "•", "*", "(a)", "a)" or "i." then having / has / with
CONDITION_ITEM = re.compile(r"\s*(?:[-•*]|\(?[a-z0-9]{1,4}\)|(?:[a-z]|[ivx]+|\d{1,2})\.)\s*(?:having|has|with)\b"
                            r".{0,40}?" + TURNOVER_WORD)
EMP_STEM = r"(?:(?<!un)(?:em|ern|en)ploy[a-z]{0,4})"  # employees, employed, OCR "employces", "ernployees"
EMP_LABEL = re.compile(r"(?:average|avg)[a-z]{0,12}?numberof[a-z]{0,8}?(?:" + EMP_STEM + r"|staff|persons)"
                       r"|numberof[a-z]{0,8}?(?:" + EMP_STEM + r"|staff)|staffnumbers|averageheadcount")
COUNT_FIRST = re.compile(r"\b(?:were|was|had|employed|employs|employing)\s+(\d{1,5}(?:\.5)?)\s+"
                         r"(?:(?:full|part)[- ]time\s+|paid\s+)?(?:employees|members\s+of\s+staff|staff)\b", re.I)
NO_EMP = re.compile(r"\bno\s+(?:paid\s+)?(?:employees|staff)\b"
                    r"|\b(?:did|does|do)\s+not\s+(?:have|employ)\s+any\s+(?:paid\s+)?(?:employees|staff)\b", re.I)
COUNT_SHAPED = re.compile(r"\W*(\d{1,5}(?:\.5)?)\s*\(\s*(?:19|20)\d\d\s*[:;\-–]\s*\d{1,5}(?:\.5)?\s*\)\W*")  # "7 (2022: 7) ;"
LABEL_COUNT = re.compile(r"([A-Za-z][A-Za-z ,.'&/()-]{0,39}?)\s+(\d{1,5}(?:\.5)?)(?:\s+\d{1,5}(?:\.5)?)?\W*")  # "Total 1 1"
TAIL_TOTAL = re.compile(r"\b(?:total|number|average)\s+(\d{1,5}(?:\.5)?)(?:\s+\d{1,5}(?:\.5)?)?\W*$", re.I)  # "... Total 90 91"
TOTAL_WORD = re.compile(r"\s*(?:total|average|number)", re.I)
STAFF_COSTS = re.compile(r"wage|salar|nationalinsurance|socialsecurity|pension|remuner")


def lookahead_count(s: str) -> tuple[float, bool] | None:
    """(count, is_total) on a line after an employees label that had none: "7 (2022: 7)", a short
    label and one or two counts ("Employees 2", "Total 1 1"), or a flattened line ending in
    "Total 90 91". Total, average and number labels are totals; other labels are categories.
    Never a bare number, "-6-" or "Page 6"."""
    m = COUNT_SHAPED.fullmatch(s)
    if m:
        n, total = m.group(1), True
    else:
        m = LABEL_COUNT.fullmatch(s)
        if m and not re.search(r"page|note", m.group(1), re.I):
            n, total = m.group(2), bool(TOTAL_WORD.match(m.group(1)))
        else:
            m = TAIL_TOTAL.search(s)
            if not m:
                return None
            n, total = m.group(1), True
    v = float(n)
    return (v, total) if valid_emp(v) and v <= BREAKDOWN_MAX and not YEAR.fullmatch(n) else None


def liabilities_only(label: str) -> bool:
    return "liabilit" in label and "asset" not in label


def valid_emp(v: float) -> bool:
    return 0 <= v <= EMP_MAX and (v * 2).is_integer()


def label_index(cells: list[str]) -> int:
    """Label cell: the first, unless it is empty and the second holds a word ("||Debtors|...") or, when the second is
    a bare number (an account code), a later cell does ("||3200|Fee Income ASC|30488.99|"; Round 9d)."""
    if len(cells) > 2 and len(squash(cells[0])) < 2:
        second = squash(cells[1])
        if len(second) >= 4 and second not in ("note", "notes"):
            return 1
        if re.search(r"\d", cells[1]) and not second:
            return next((i for i in range(2, len(cells))
                         if len(squash(cells[i])) >= 4 and squash(cells[i]) not in ("note", "notes")), 0)
    return 0


def field_label(lab: str) -> str | None:
    return next((f for f, p in ROW_LABELS.items() if p.fullmatch(lab)), None)


def merged_turnover(lab: str, cells: list[str], start: int, v: float) -> bool:
    """Two labels merged into one cell with both values in one cell ("|Turnover Cost of sales|57745 (9576)|",
    "|income Expenditure|104,031 (113,920)|"): the label starts with Turnover, income, total income, revenue
    or sales and this year's cell (the one whose first number is v) holds two or
    more numbers. The first is the turnover; a year at the start of the cell ("2013 £ 347,795") is not a number,
    nor are pence after a space ("£1,438 94" is one number). The rest of the label must be a second label, not
    the rest of one expense or creditor label ("Income received in advance"; Round 9)."""
    m = MERGED_HEAD.match(lab)  # Turnover, (total) income, revenue or sales first (Round 8 rule 4)
    if not m or FUND_SUBTOTAL.search(lab) or (ONE_LABEL.search(lab[m.end():]) and not NEXT_LABEL.match(lab[m.end():])):
        return False
    for c in cells[start:]:
        toks = TOKEN.findall(clean_cell(c))
        if toks and YEAR.fullmatch(toks[0].strip("() ")):
            toks = toks[1:]
        if len(toks) == 2 and re.fullmatch(r"\s*\d\d\s*", toks[1]):
            toks = toks[:1]  # "£1,438 94", "4,194 00": pounds and pence (Round 9)
        if len(toks) >= 2 and to_number(toks[0]) == v:
            return True
    return False


# ---------- table rows ----------
def new_table() -> dict:
    return {"notes": None, "notes_ncells": 0, "years": [], "prior_first": False, "ncells": 0, "rows": [],
            "carry": "", "opened_by": "", "reserves": False}


def open_section(table: dict, rows: list | None = None, opened_by: str = "") -> None:
    """Start collecting this table's income rows (see table_row and finish_turnover). opened_by "implicit": a lone
    income row at the top of a table with no heading (Round 8 rule 8); only a stop row (the row is the turnover),
    a total or more income rows may follow it, and it is dropped if the table ends first. "statement" (a row naming
    the statement) and "income_line" (a plain income heading line above the table): a valued row that is not an
    income row cancels them, and a "statement" section takes a total only after an income row (Round 9b)."""
    table["to_section"], table["opened_by"] = rows or [], opened_by


def section_head(lab: str, table: dict) -> str:
    """What a heading row opening income rows is: "turnover" (a Turnover label), "statement" (a statement name,
    Round 8 rule 2; not inside the reserves part of a balance sheet, Round 9b), else ""."""
    if field_label(lab) == TURNOVER:
        return "turnover"
    return "statement" if STATEMENT_HEAD.match(lab) and not table["reserves"] else ""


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
    money-shaped number is a note reference. A junk nil marker ("_") before two numbers is noise, and
    so is a letter-O cell just before a cell holding two numbers ("|o|55,199 2957|").
    On template current-assets / net-current-assets rows (glue_row: these carry no notes) a single
    digit in the notes position is the value's split leading digit ("2|0,140" = 20,140); the
    unglued reading is kept as the alternative. Elsewhere the notes cell is a real note.

    The Notes column applies only to rows with as many cells as its heading row, and not when that
    cell holds a money-shaped number (the columns have slipped: "|7 (1,151,207)||(451,375)|")."""
    notes = table["notes"]
    if notes is not None and (len(cells) != table["notes_ncells"]
                              or (notes < len(cells) and BIG.search(clean_cell(cells[notes])))):
        notes = None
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
    elif (len(nums) >= 2 and JUNK_O.fullmatch(cells[nums[0][0]]) and nums[1][0] == nums[0][0] + 1
          and len(TOKEN.findall(clean_cell(cells[nums[1][0]]))) >= 2):  # "|B|o|55,199 2957|": the o is noise
        nums.pop(0)
    if money and not table["prior_first"] and len(nums) >= 3:  # fund columns: the first k add up to the next
        for k in range(2, len(nums)):
            if abs(sum(n[1] for n in nums[:k]) - nums[k][1]) <= 1:
                nums = nums[k:]  # this year's total across funds; last year's columns follow
                break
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
        if val is None and (lab == "" or lab.startswith("creditor")) and skipped < 2:
            skipped += 1
            continue
        return (val, raw) if val is not None and lab in ("", "total", "creditors") else None
    return None


def take(ctx: dict, field: str, v: float, status: str, raw: str, conf: str = "review", alt: float | None = None) -> None:
    ctx["found"][field] = {"value": v, "status": status, "confidence": conf, "raw": raw.strip()[:RAW_LEN], "alt": alt}


def wanted(ctx: dict, f: str) -> bool:
    return f not in ctx["found"] and not (f == CA and ctx["ca_closed"])


def cost_table(table: dict) -> bool:
    """£ or staff-cost words in the table, counted from the employees heading row when the table has
    one (staff costs above it in the same table do not count)."""
    return any("£" in raw or STAFF_COSTS.search(squash(raw)) for _, _, raw in table["rows"][table.get("emp_from", 0):])


def start_emp_section(table: dict, ctx: dict) -> None:
    """An employees heading row with no count (rows[-1]): a new section of the table starts there."""
    table["emp_from"], table["emp"] = len(table["rows"]) - 1, []
    ctx["pending"], ctx["follows"] = EMP_WINDOW, FOLLOWS_WINDOW


def current_assets_block(ctx: dict, field: str | None, lab: str, val: tuple | None) -> None:
    """Collect this year's values of the labelled rows under the first "Current assets" heading row
    (no value), up to the creditors or net current assets row: (sum, ended at net current assets).
    Used only when no current-assets total is found and the identity confirms the sum."""
    blk = ctx["ca_block"]
    if blk is None:
        if field == CA and val is None and CA not in ctx["found"]:
            ctx["ca_block"] = []
    elif isinstance(blk, list):
        if field in (CR, NCA) or lab.startswith("creditor"):
            ctx["ca_block"] = (sum(blk), field == NCA) if blk else "done"
        elif val is not None and lab and not lab.startswith("total"):
            blk.append(val[0])


def creditors_block(ctx: dict, field: str | None, lab: str, val: tuple | None) -> None:
    """Same for a value-less creditors-within-one-year heading row ("CREDITORS LESS THAN 1 YEAR"):
    the sum of its labelled component rows, up to an unlabelled, total, net or field row."""
    blk = ctx["cr_block"]
    if blk is None:
        if field == CR and val is None and CR not in ctx["found"]:
            ctx["cr_block"] = []
    elif isinstance(blk, list):
        if field or lab == "" or lab.startswith(("total", "net")):
            ctx["cr_block"] = float(sum(blk)) if blk else "done"
        elif val is not None:
            blk.append(abs(val[0]))


def is_total_label(lab: str) -> bool:
    return lab == "" or lab.startswith(("total", "average", "number"))


def near(a: float, b: float) -> bool:
    return abs(a - b) <= max(1.0, 0.01 * abs(b))


def glued_total(cells: list[str], start: int, v: float) -> float | None:
    """The total's value with a lone digit in the cell before it glued on ("||1|18,297|" = 118,297)."""
    for j in range(start + 1, len(cells)):
        cv, st = cell_value(cells[j])
        if st and cv == v:
            return glue(cells[j - 1], cells[j]) if re.fullmatch(r"\s*\d\s*", cells[j - 1]) else None
    return None


def checked_total(v: float, status: str, cats: list[float], cells: list[str], start: int,
                  scale: int) -> tuple[float, str, str]:
    """A total row against the category rows above it (one or more; a single row must equal it too, Round 9b):
    within 1% -> high; else, if a split leading digit glued on makes it match -> that (review); else the total
    as read (review). No category rows: review."""
    if not cats:
        return v, status, "review"
    if near(v, sum(cats)):
        return v, status, "high"
    g = glued_total(cells, start, v / scale)
    if g is not None and near(g * scale, sum(cats)):
        return g * scale, "parsed", "review"
    return v, status, "review"


def breakdown_row(table: dict, ctx: dict, lab: str, cells: list[str], start: int, s: str) -> None:
    """A row of a staff-numbers table under an employees label: a total / average / number /
    unlabelled row is the count (high when labelled average, or when two or more category rows
    above it sum to it within 1%); category rows are summed when the table ends (finish_breakdown).
    Money-shaped counts (comma-grouped, over 5,000) spoil the table."""
    ev = row_value(cells, start, table, money=False)
    if ev is None:
        return
    rec = table.setdefault("emp", [])
    ok = valid_emp(ev[0]) and ev[0] <= BREAKDOWN_MAX and not re.search(r"\d,\d{3}", s)
    if is_total_label(lab):
        if ok and not cost_table(table):
            cats = [r[0] for r in rec if r]
            v, st, conf = checked_total(ev[0], ev[1], cats if None not in rec else [], cells, start, 1)
            take(ctx, EMPLOYEES, v, st, s, "high" if lab.startswith("average") else conf)
        return
    rec.append((ev[0], s) if ok else None)


def finish_breakdown(table: dict, ctx: dict) -> None:
    """At the end of a table under an employees label: with no total row, the sum of the category
    counts (review). A staff-costs or remuneration table is skipped and the look-ahead stays open."""
    rec = table.get("emp")
    if not rec or cost_table(table):
        return
    ctx["pending"] = ctx["follows"] = 0  # the counts table has been read
    if EMPLOYEES not in ctx["found"] and None not in rec:
        v = sum(r[0] for r in rec)
        take(ctx, EMPLOYEES, v, "nil" if v == 0 else "parsed", rec[0][1])


def flush_count_lines(ctx: dict) -> None:
    """End of a run of "Label N" lines under an employees label: their sum (review)."""
    lines, ctx["emp_lines"] = ctx["emp_lines"], []
    if lines and EMPLOYEES not in ctx["found"]:
        v = sum(v for v, _ in lines)
        take(ctx, EMPLOYEES, v, "nil" if v == 0 else "parsed", lines[0][1])


def thousands_row(cells: list[str], start: int, lab: str) -> bool:
    """A heading row saying the money columns are in £'000: "£000", "£'000", "£k", "£ thousands"
    anywhere; the spaced "£ 000" only in a cell with a year, or when every other value cell is a £ /
    year / notes heading (an unlabelled row of "£ 000" cells too). "|Fixed assets|£ 000|£ 0 00|" is
    a zero value, not a heading."""
    vals = cells[start:]
    if any(THOUSANDS.search(c) for c in vals):
        return True
    spaced = [c for c in vals if SPACED_000.search(c)]
    if not spaced:
        return False
    if any(YEAR.search(c) for c in spaced):
        return True
    others = [c for c in vals if c.strip() and not SPACED_000.search(c)]
    if not others:
        return lab == ""
    return all(re.fullmatch(r"\s*(?:£|(?:19[89]\d|20[0-3]\d)\s*£?|notes?)\s*", c, re.I) for c in others)


def table_row(s: str, table: dict, ctx: dict) -> None:
    if ctx["emp_lines"]:
        flush_count_lines(ctx)
    cells = (s[1:-1] if s.endswith("|") and len(s) > 1 else s[1:]).split("|")
    li = label_index(cells)
    if len(cells[li]) > RUNON_CELL:  # a whole statement in the label cell ("... TURNOVER . . 181,38] 54,568 Cost of ...")
        text_line(BRACKET_ONE.sub("1", cells[li]).strip(), ctx)
        return
    m = TRAILING_O.search(cells[li])
    if m and field_label(NOTES_AFFIX.sub("", squash(cells[li][:m.start()]))):  # "Total currentassets: O|O|"
        nil = [] if re.search(r"\d", "".join(cells[li + 1:])) else [m.group(1)]  # "|Turnover a OO|363.64|": noise
        cells = cells[:li] + [cells[li][:m.start()]] + nil + cells[li + 1:]
    m = LABEL_NUMBER.search(cells[li])
    if m and BIG.search(m.group(1)) and not YEAR.fullmatch(m.group(1).strip("()")) and not DATE.search(m.group(1)):
        head = squash(cells[li][:m.start()])
        if field_label(NOTES_AFFIX.sub("", head)) or EMP_LABEL.search(head):  # "|TURNOVER 12,524|2,852|"
            cells = cells[:li] + [cells[li][:m.start()], m.group(1)] + cells[li + 1:]
    start = li + 1
    label = squash(cells[li])
    lab = NOTES_AFFIX.sub("", label)
    carry, table["carry"] = table["carry"], ""
    if carry and lab and not field_label(lab) and field_label(carry + lab):  # label split over two rows
        label = lab = carry + lab  # "Creditors: amounts falling due" + "within one year"
    if RESERVES_HEAD.match(lab):  # "|Total Net Assets||0|165.00|": the reserves part of a balance sheet (Round 9b)
        table["reserves"] = True
    for i in range(start, len(cells)):
        if squash(cells[i]) in ("note", "notes") and not re.search(r"\d", cells[i]):
            table["notes"], table["notes_ncells"] = i, len(cells)

    years = header_years(cells, start)
    if not field_label(lab):  # the unit of this table's money columns, from its heading rows
        if thousands_row(cells, start, lab):
            table["thousands"] = True
        elif "£" in s and (years or not re.search(r"\d", s)):
            table["pounds"] = True
    if years and (len({y for _, y in years}) > 1 or not field_label(lab)):
        set_years(table, years, len(cells), ctx["year"])
        if table.get("emp"):  # a heading row ends an employees section
            finish_breakdown(table, ctx)
            table["emp"] = []
        table["rows"].append(("hdr", None, s))
        if EMP_LABEL.search(label):
            start_emp_section(table, ctx)
        elif wanted(ctx, TURNOVER) and (kind := section_head(lab, table)):
            open_section(table, opened_by=kind)  # "|TURNOVER|Note|2015 £|2014 £|", "|Income Statement|2023|2022|"
        return
    merged = merged_years(cells, start)
    if merged:
        set_years(table, merged, len(cells), ctx["year"])
    digit_cells = [(i, c) for i, c in enumerate(cells[start:], start) if re.search(r"\d", c)]
    head_years = [(i, y) for i, c in digit_cells if HEAD_VALUE.search(c) and (y := cell_year(c))]
    if digit_cells and len(head_years) == len(digit_cells):  # "|Income|Year to 30 June 2016 £ 5686.41|30 June 2017 £ ...|"
        set_years(table, head_years, len(cells), ctx["year"])
    field = field_label(lab)
    val = row_value(cells, start, table, glue_row=ctx["template"] and field in (CA, NCA))
    if field is None and val is not None and merged_turnover(lab, cells, start, val[0]):
        field = TURNOVER  # "|Turnover Cost of sales|57745 (9576)|": the first number
    raw = s
    if table.get("thousands") or (ctx["doc_thousands"] and not table.get("pounds")):  # accounts in £'000
        raw = s + " [x1000]"
        if val is not None:
            val = (val[0] * 1000, val[1], val[2] * 1000 if val[2] is not None else None)
    table["rows"].append((lab, val, raw))
    if val is None and lab and not field:
        table["carry"] = lab
    current_assets_block(ctx, field, lab, val)
    creditors_block(ctx, field, lab, val)

    if EMPLOYEES not in ctx["found"]:
        if EMP_LABEL.search(label) and "remuner" not in label:
            ev = row_value(cells, start, table, money=False)
            if ev and valid_emp(ev[0]):
                take(ctx, EMPLOYEES, ev[0], ev[1], s, "high")
            else:
                start_emp_section(table, ctx)
        elif ctx["pending"] > 0 or ctx["follows"] > 0:
            breakdown_row(table, ctx, lab, cells, start, s)

    sec = table.get("to_section")  # income rows under a value-less "Turnover" heading
    if sec is not None:
        if TURNOVER in ctx["found"]:
            table["to_section"] = None
        elif CASH_BALANCE.search(lab) or label in ("note", "notes"):  # "Opening Balance" between income rows: not
            return  # income, not their end; "|Notes|313 16 £|31315 £|": a notes-column heading row (Round 9)
        elif lab.startswith(RESERVE_TOTALS):  # "|TotalFunds:||0|165.00|": a balance sheet's reserves, never the
            table["to_section"] = None  # income total (Round 9b)
        elif (TO_STOP.search(lab) or lab.endswith("ofsales") or field in BALANCE  # "ostofsales": C lost
              or lab.startswith(("receipts", "totalreceipts")) or lab == "receipt"):  # a cash statement, not "Gate receipts"
            finish_turnover(table, ctx)
        elif val is not None:
            if (lab == "" or lab.startswith("total")) and not FUND_SUBTOTAL.search(lab):  # a fund subtotal: a component
                if val[1] == "nil" and (not sec or sum(r[0] for r in sec) != 0):
                    return  # "||=||": a nil mark before any income row (Round 9) or under non-zero ones (Round 9b)
                if sec or table["opened_by"] != "statement":
                    v, st, conf = checked_total(val[0], val[1], [r[0] for r in sec], cells, start,
                                                1000 if raw.endswith("[x1000]") else 1)
                    take(ctx, TURNOVER, v, st, raw, conf if sec else "high")
                    table["to_section"] = None
                    return
                table["to_section"] = None  # a total straight under a statement name, no income row read (Round 9b)
            elif field == TURNOVER and TURNOVER_RE.search(lab):  # "|Turnover|58,941|" under "Profit and loss account":
                table["to_section"] = None  # the turnover itself, taken below, not one row of a sum (Round 8 rule 2)
            elif table["opened_by"] == "implicit" and not SOLE_INCOME.fullmatch(lab):
                table["to_section"] = None  # a lone income row followed by some other row: not an income table
            elif (table["opened_by"] in ("statement", "income_line") and field != TURNOVER
                  and not INCOME_ROW.search(lab)):  # "|AuditExemptionStatement |8|" under a contents-page
                table["to_section"] = None  # "Income and Expenditure Statement": not an income table (Round 9b)
            else:
                sec.append((val[0], val[1], raw, lab))
                return
    elif ((kind := section_head(lab, table)) and val is None and wanted(ctx, TURNOVER)
          and heading_only(cells, start)):
        open_section(table, opened_by=kind)  # not "|Income|1||0|": a note number and a blank this-year cell
    elif field is None and val is not None and wanted(ctx, TURNOVER):
        g = INCOME_GLUED.match(lab)
        if g:  # "|INCOME Donations||10,000|": the heading glued to the first income row (Round 8 rule 3)
            open_section(table, [(val[0], val[1], raw, lab[g.end():])])
        elif SOLE_INCOME.fullmatch(lab) and all(r[0] == "hdr" or r[:2] == ("", None) for r in table["rows"][:-1]):
            open_section(table, [(val[0], val[1], raw, lab)], "implicit")  # "|Grants|79,306|" first (rule 8)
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
                (cv, cst, calt), sub_raw = sub
                take(ctx, CA, cv, cst, sub_raw, alt=calt)
        ctx["ca_closed"] = True
        v, alt = abs(v), abs(alt) if alt is not None else None
    if field == NCA and liabilities_only(lab) and v > 0:
        v, alt = -v, -alt if alt is not None else None
    take(ctx, field, v, status, raw, "high" if field == TURNOVER else "review", alt)


def finish_turnover(table: dict, ctx: dict) -> None:
    """End of the income rows under a "Turnover" or "Income" heading (a heading row, a statement name such as
    "Income Statement", a plain "INCOME" line above the table, or none: Round 8) with no total row: one row is the
    turnover (high when its label is blank, a total or an income word, else review); several are
    summed (review)."""
    sec, table["to_section"] = table.get("to_section"), None
    if not sec or TURNOVER in ctx["found"]:
        return
    if len(sec) == 1:
        lab = sec[0][3]
        if FUND_SUBTOTAL.search(lab):
            return  # a lone restricted / unrestricted fund row is never the turnover (Round 9d)
        income = not lab or lab.startswith("total") or TO_INCOME.search(lab)
        take(ctx, TURNOVER, sec[0][0], sec[0][1], sec[0][2], "high" if income else "review")
    else:
        v = sum(r[0] for r in sec)
        take(ctx, TURNOVER, v, "nil" if v == 0 else "parsed", sec[0][2])


# ---------- plain lines ----------
def in_thousands(ctx: dict, v: float, s: str) -> tuple[float, str]:
    """A plain-line money value and its raw line, scaled by 1000 and tagged when the document says its
    figures are in £'000 (as table rows are)."""
    if not ctx["doc_thousands"]:
        return v, s
    return v * 1000, s.strip()[:RAW_LEN - 8] + " [x1000]"


def text_line(s: str, ctx: dict) -> None:
    low = s.lower()
    found = ctx["found"]
    ctx["to_head"] = 0 if re.search(r"\d", s) else max(0, ctx["to_head"] - 1)  # see the "#### INCOME" heading below
    if ctx["to_next"]:  # the first line after a plain "Turnover" heading: only one or two money-shaped numbers
        ctx["to_next"] = 0
        m = NUMBER_LINE.fullmatch(s)
        v = to_number(m.group(1)) if m and not YEAR.search(s) and wanted(ctx, TURNOVER) else None
        if v is not None:
            v, raw = in_thousands(ctx, v, s)
            take(ctx, TURNOVER, v, "parsed", raw, "high")
            return
    r = lookahead_count(s) if EMPLOYEES not in found and ctx["follows"] > 0 else None
    if r:
        v, is_total = r
        if is_total:
            ctx["emp_lines"] = []
            take(ctx, EMPLOYEES, v, "nil" if v == 0 else "parsed", s)
        else:
            ctx["emp_lines"].append((v, s))  # a category line: summed when the run ends
        return
    if ctx["emp_lines"]:
        flush_count_lines(ctx)
    if not re.search(r"\d|nil|none", low):
        if wanted(ctx, TURNOVER) and TURNOVER_RE.fullmatch(squash(s)):  # "##### Turnover": value on a later line
            ctx["to_next"] = TO_WINDOW
        if wanted(ctx, TURNOVER) and INCOME_HEADING.fullmatch(squash(s)):  # "#### INCOME": a table starting within
            ctx["to_head"] = TO_HEAD_WINDOW  # the next three non-blank lines holds the income rows (Round 8 rule 1)
        if EMPLOYEES not in found:
            if NO_EMP.search(s):
                take(ctx, EMPLOYEES, 0.0, "nil", s)
            elif ("employ" in low or "staff" in low or "ploy" in low) and EMP_LABEL.search(squash(s)):
                ctx["pending"], ctx["follows"] = EMP_WINDOW, FOLLOWS_WINDOW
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
        if not m and f == TURNOVER:  # "Miscellaneous Income 130.00 Total income 130 00": a total later on the line
            m = TOTAL_ANYWHERE.search(sq)
        if not m:
            continue
        end = idx[m.end() - 1] + 1
        r = scan(s[end:end + 80], money=True, max_letters=TEXT_MAX_LETTERS)
        if r is None:
            continue
        v, status, tok, letters, pos = r
        pos += end  # in s, just after this year's number
        if tok:  # fund columns: "TOTAL INCOME £10,588 46 £15,171 00 £25,769 46" = unrestricted, restricted, total
            r2 = scan(s[pos:], money=True, max_letters=FUND_LETTERS)
            r3 = scan(s[pos + r2[4]:], money=True, max_letters=FUND_LETTERS) if r2 else None
            if r2 and r3 and near(v + r2[0], r3[0]):
                v, status, pos = r3[0], r3[1], pos + r2[4] + r3[4]
        if f == CR:
            v = abs(v)
            ctx["ca_closed"] = True
        if f == NCA and liabilities_only(m.group()) and v > 0:
            v = -v
        v, raw = in_thousands(ctx, v, s)
        # high: a plain income label (Turnover, Income, Sales, ...), then a money-shaped number with only
        # punctuation, £ or spaces between ("Income of £3,358" is review), or a dash / nil word at most
        # two junk letters on ("Turnover co . . - 904"). Bare "Income" also needs an expenditure word after
        # the number ("Income £699 Expenses £375"); a report sentence after the number makes it review.
        lab = m.group("lab") if f == TURNOVER else ""
        lab = "t" + lab if lab.startswith("otal") else lab  # "otal income": T lost
        tight = f == TURNOVER and TEXT_HIGH.fullmatch(lab) and (
            letters <= 2 if not tok else letters == 0 and BIG.search(tok))
        if tight and lab == "income" and not EXPENDITURE_WORD.search(low[pos:]):
            tight = False
        if tight and not tok and (len(TOKEN.findall(s[pos:])) > 1 or len(s[pos:].strip()) > NIL_TAIL):
            tight = False  # a dash or nil word on a long garbled line: more than last year's figure follows (Round 9)
        if tight and sum(ch.isalpha() for ch in re.split(r"\d", s[pos:], maxsplit=1)[0]) > NARRATIVE_LETTERS:
            tight = False
        take(ctx, f, v, status, raw, "high" if tight else "review")
        if f == TURNOVER:
            ctx["bare_income"] = lab == "income"  # see the opening-balance check in extract (Round 9d)

    if not wanted(ctx, TURNOVER) or CONDITION_ITEM.match(low):
        return
    for m in REPORT_TURNOVER.finditer(low):  # "Sales turnover in the year under review was £13,707"
        if YEAR.fullmatch(m.group("num").strip("()")) or REPORT_LIMIT.search(low[m.end():m.end() + 40]):
            continue
        before = re.split(r"[.!?;:]\s", low[max(0, m.start() - 40):m.start()])[-1]  # this sentence only (Round 9c)
        if m.group("verb") == "of" and not REPORT_OF_SUBJECT.search(before):
            continue
        v = to_number(m.group("num"))
        if v is not None:
            if m.group("pound") and m.group("k"):
                v *= 1000  # "turnover reached £216k" = 216,000 (Round 9)
            v, raw = in_thousands(ctx, v, s)
            take(ctx, TURNOVER, v, "nil" if v == 0 else "parsed", raw)  # review (Round 9d)
        break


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


def candidates(r: dict, field: str, template: bool) -> list[float]:
    """Default reading first, then the repairs: on the online template only, the other glue
    reading and the leading digit read as 1; for net current assets, the opposite sign."""
    out = [r["value"]]
    extra = ([r["alt"], lead_one(r["value"])] if template else []) + ([-r["value"]] if field == NCA else [])
    for c in extra:
        if c is not None and all(abs(c - o) > 0.5 for o in out):
            out.append(c)
    return out


def derived(v: float, conf: str) -> dict:
    return {"value": v, "status": "derived", "confidence": conf,
            "raw": "derived: current assets - creditors = net current assets", "alt": None}


def from_components(found: dict, block, cr_block=None) -> bool:
    """Current assets and/or creditors as the sum of their component rows, when no total was found,
    accepted only when net current assets confirms it. Current assets: sum - creditors = net current
    assets (all high: two parsed figures confirm it); with creditors also from components (both
    derived, review); or, with no creditors row in the block, sum = net current assets (creditors 0,
    both derived, review). Creditors alone: current assets - sum = net current assets (review)."""
    if NCA not in found:
        return False
    n = found[NCA]["value"]
    cr_sum = cr_block if isinstance(cr_block, float) else None
    if CA not in found and isinstance(block, tuple):
        total, ended_at_nca = block
        if CR in found and balances(total, found[CR]["value"], n):
            found[CA] = derived(total, "high")
            found[CR]["confidence"] = found[NCA]["confidence"] = "high"
            return True
        if CR not in found and cr_sum is not None and balances(total, cr_sum, n):
            found[CA], found[CR] = derived(total, "review"), derived(cr_sum, "review")
            return True
        if CR not in found and ended_at_nca and balances(total, 0, n):
            found[CA], found[CR] = derived(total, "review"), derived(0.0, "review")
            return True
    if CR not in found and CA in found and cr_sum is not None and balances(found[CA]["value"], cr_sum, n):
        found[CR] = derived(cr_sum, "review")
        return True
    return False


def reconcile(found: dict, template: bool = False, block=None, cr_block=None) -> None:
    """current assets - creditors = net current assets. Component sums first (see
    from_components). All three present: the combination of candidate readings that balances with
    the fewest changes wins if it is the only one; changed figures are review, unchanged high. No
    balancing or a tie: defaults kept, all review. Exactly two present: derive the third (review)."""
    if from_components(found, block, cr_block):
        return
    got = {f: found[f] for f in BALANCE if f in found}
    if len(got) == 3:
        cands = {f: candidates(got[f], f, template) for f in BALANCE}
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
        found[missing] = derived(max(v, 0.0) if missing != NCA else v, "review")


def extract(text: str, year_end: str = "") -> dict[str, dict]:
    """field -> {value, status, confidence, raw} for the fields found in one document."""
    ctx: dict = {"found": {}, "pending": 0, "follows": 0, "ca_closed": False, "ca_block": None,
                 "cr_block": None, "emp_lines": [], "to_next": 0, "to_head": 0, "bare_income": False,
                 "doc_thousands": bool(DOC_THOUSANDS.search(text)),
                 "year": int(year_end[:4]) if year_end[:4].isdigit() else None,
                 "template": layout_of(text) == "online_template"}
    table = None
    for line in doc_lines(text):
        s = line.strip()
        ctx["pending"] = max(0, ctx["pending"] - 1)
        if s:  # blank lines do not use up the employees look-ahead
            ctx["follows"] = max(0, ctx["follows"] - 1)
        if s.startswith("|"):
            ctx["to_next"] = 0  # a table ends a plain "Turnover" heading's look-ahead
            if SEPARATOR.fullmatch(s):
                continue
            if table is None:
                table = new_table()
                if ctx["to_head"] and wanted(ctx, TURNOVER):  # "#### INCOME" just above: its income rows
                    open_section(table, opened_by="income_line")
                ctx["to_head"] = 0
            table_row(s, table, ctx)
        else:
            if table is not None:
                end_table(table, ctx)
            table = None
            if s:
                text_line(s, ctx)
            else:
                ctx["to_next"] = max(0, ctx["to_next"] - 1)
    if table is not None:
        end_table(table, ctx)
    flush_count_lines(ctx)
    reconcile(ctx["found"], ctx["template"], ctx["ca_block"], ctx["cr_block"])
    t = ctx["found"].get(TURNOVER)
    if t and ctx["bare_income"] and OPENING_BALANCE.search(squash(text)):
        t["confidence"] = "review"  # "Income £15503.13 Expenditure £13869.34" in a cash account (Round 9d)
    if t and (0 < abs(t["value"]) < 100 or t["value"] < 0):
        t["confidence"] = "review"  # small or negative turnover: usually a note number, date or pence
    return ctx["found"]


def end_table(table: dict, ctx: dict) -> None:
    """Blocks still open when their table ends are abandoned; a staff breakdown and the income rows
    under a "Turnover" heading are summed."""
    for key in ("ca_block", "cr_block"):
        if isinstance(ctx[key], list):
            ctx[key] = "done"
    finish_breakdown(table, ctx)
    if table["opened_by"] == "implicit":
        table["to_section"] = None  # a lone income row with no stop row after it: not taken (Round 8 rule 8)
    finish_turnover(table, ctx)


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


def extract_file(task: tuple[str, str, str]) -> dict[str, str]:
    """Worker: one study-set row -> one output row (all not_found if the file cannot be read)."""
    coyno, year_end, path = task
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    return {"coyno": coyno, "year_end_date": year_end, "layout": layout_of(text),
            **output_row(extract(text, year_end))}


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
    n_missing = sum(not os.path.exists(t[2]) for t in tasks)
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
        print("\nLayout\n" + out["layout"].value_counts().to_string(), flush=True)
        conf = pd.concat({f: pd.crosstab(out["layout"], out[f"{f}_confidence"].replace("", "none"))
                          for f in FIELDS}, names=["field", "layout"]).fillna(0).astype(int)
        print(f"\nRows by layout x confidence ({a.split})\n" + conf.to_string(), flush=True)
    print(f"\nwritten: {a.out}", flush=True)


if __name__ == "__main__":
    main()
