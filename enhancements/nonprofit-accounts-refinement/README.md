# CIC accounts refinement: evaluation set, scorer and extractor

Standalone enhancement (not part of the builder). Groundwork for a rules-based (regex, no language
model) extractor that reads the OCR'd markdown accounts of Community Interest Companies in the
local Braw corpus and extracts five figures: `turnover_gross_operating_revenue`, `current_assets`,
`creditors_due_within_one_year`, `net_current_assets_liabilities`,
`average_number_employees_during_period`. Three scripts: the evaluation set
(`build_study_set.py`), the scorer (`score.py`) and the extractor (`find_cic_financials.py`).

## Run

Dependencies are the builder's own (`../../requirements.txt`, pandas), run through uv:

    uv run --with-requirements ../../requirements.txt python build_study_set.py
    uv run --with-requirements ../../requirements.txt python score.py EXTRACTION.csv            # dev split
    uv run --with-requirements ../../requirements.txt python score.py EXTRACTION.csv --split test   # final check only
    uv run --with-requirements ../../test-requirements.txt pytest test_score.py

Extractor (writes `output/extraction.csv`; `--split dev|test|all`, default all; `--limit N --seed S`
for a random sample; `--workers N`, default CPUs - 1), then score it:

    uv run --with-requirements ../../requirements.txt python find_cic_financials.py --split dev --limit 2000
    uv run --with-requirements ../../requirements.txt python find_cic_financials.py
    uv run --with-requirements ../../requirements.txt python score.py output/extraction.csv
    uv run --with-requirements ../../test-requirements.txt pytest test_find_cic_financials.py

## Inputs (all read-only, each a command-line option)

- `--spine-zip` Spine release (default `data/output/tcss-spine-Jul2026.zip`, member
  `TSCS_spine.spine.csv`): CICs are `cso_type == CIC`, uid `GB-COH-<company number>`.
- `--corpus-dir` / `--index` the local corpus (default `D:\braw-corpus\markdown` and its
  `corpus_index.csv`): `jurisdiction == GB-COH` rows; `charity_number` holds the company number.
- `--product-zip` the nonprofit accounts product (default `tcss-nonprofit-accounts-Aug2026.zip`,
  member `cso-spine-nonprofit-company-accounts-combined-2026-08-18-spine-v1.3.csv`): rows with
  `csotype == CIC`, read in chunks.
- `--corrections` hand-checked CIC figures
  (`findata-cic-corrections-20261013-133924.csv`). Rows where the reviewers disagreed or the
  figures do not add up are dropped (a blank `adds_up` is kept). `final_current_liabilities` is
  creditors due within one year. No turnover. Where two kept rows for a company-year give
  different values for a field, that field is left blank.

## Outputs (`output/`)

- `study_set.csv`: one row per CIC company-year in both the corpus and the product (company
  number + corpus year-end = product `period_end`). Columns: `uid`, `coyno`, `year_end_date`,
  `file_path` (absolute), `split`, product context (`source_dataset`, `file_type`, `run_code`,
  `from_prior_year`), `dup_key`, and per field `cur_<field>` (the product value now),
  `xbrl_<field>` (truth from XBRL) and `corr_<field>` (truth from corrections, four fields).
  - `xbrl_<field>` is the product value only on an XBRL row not carried from a prior year, with
    the field neither filled from the PDF route (`financial_cell_sources`) nor back-filled from
    another year (`prior_backfilled_fields`). Otherwise blank.
  - `dup_key` is True where the product has more than one CIC row for that company-year. The study
    set keeps the first; these rows are never scored.
- `score_summary.csv` (`score_summary_test.csv` for the test split): one row per field and truth
  source (`xbrl`, `corr`) with `n_truth`, `n_filled`, `coverage`, `n_exact` / `exact_rate`
  (money within £1; employees equal after rounding), `n_near` / `near_rate` (within 1% or 1),
  `n_sign_error` (right size, wrong sign) and `match_rate_filled` (exact among rows we filled);
  plus one `versus_product` row per field on PDF-route product rows: values we add where the
  product is blank (and how many of those are right, where a truth value exists), and, where both
  have a value and disagree, whether ours, the product's or neither matches the truth (correction
  first, else XBRL).
- `errors/<field>.csv` (dev only): every missed or mismatched row with its truth source, truth
  value, our value, status, confidence, product value, error type and `<field>_raw` if the
  extraction file has it, for reading by hand.

The extraction CSV needs `coyno` (8 characters, zero-padded, as text) and `year_end_date`
(YYYY-MM-DD), and per field `<field>`; `<field>_status`, `<field>_confidence` and `<field>_raw`
are optional.

## Dev and test

The split is fixed per company (sha256 of the company number; 20% test), so all years of a
company sit on one side. Build and tune the extractor on dev only. Score test once, with
`--split test`, when the extractor is final; no error lists are written for test.

## Extractor rules (`find_cic_financials.py`)

Pure Python rules, no language model. The whole document is read; table rows and plain lines are
matched by their label squashed to lowercase letters, and every field takes the first qualifying
match in document order. A value-less row whose label is cut short joins the next row's label
("Creditors: amounts falling due" + "within one year"). This year's figure is the first number
after the label and notes column (the last when the year heading runs prior year first: the
year-end year is the last heading year). The notes column applies only to rows with as many cells
as its heading row, and not when that cell holds a money-shaped number. Brackets, even split
across cells, mean negative; `-`, `nil`, 0 and a letter `O` are status `nil`; `l` between digits
(or alone) is 1; "71 761" is 71,761; a note number sharing the value's cell ("7 (5,590)") or
standing alone just after the label before a money-shaped number is skipped. Creditors are given as
a positive amount; net current liabilities are negative. An unlabelled row just above the
creditors row is read as total current assets.

`layout` in the output is `online_template` for the Companies House online-filing template
(colon-ended labels such as `Total currentassets:`), else `other`. On that template's current
assets and net current assets rows, which carry no note numbers, a lone digit before the value is
its split leading digit (`|2|0,140|` = 20,140).

Current assets - creditors = net current assets decides confidence. With no current-assets total,
the labelled rows under the "Current assets" heading are summed and used (status `derived`) only
if the sum balances: with creditors and net current assets (all three `high`), or, with no
creditors row, equal to net current assets (creditors 0, both `derived`, `review`). Otherwise each
figure has a few other readings: net current assets the opposite sign, and on the online template
only the other split-digit reading and a leading 2/4/7 read as 1. The combination that balances
with the fewest changes is used if it is the only one: changed figures `review`, the rest `high`.
No balance or a tie keeps the first readings, all `review`. A single missing figure is `derived`
(`review`). Turnover and employees are `high` when found by an explicit label. After an employees
label with no number, the next six non-blank lines may give the count, but only as `7 (2022: 7)`,
a short label and count (`Employees 2`, `Total 1 1`) or a table row; never a bare number or page
number.

Round 7 (turnover coverage). (A) OCR spellings of Turnover count as Turnover (`Tumover`,
`Turmover`, `Tarnover`, `Turriover`, `Tumnover`, `urnover`), and a table label may carry up to two
stray letters (`Turnover an`) but not a longer word (`Turnover analysis`). (B) Turnover/revenue,
Turnover sales, Turnover/income, sales income, fees received, (total) incoming resources, gross
income, income and grants and total revenue are turnover labels; a plain line starting "Income
from", "Income funds", "Income tax", "Income statement" or "Income and expenditure" is not. No
receipts, grants or donations labels. (C) A table label that starts with Turnover merged with the next
label, with both values in this year's cell (`|Turnover Cost of sales|57745 (9576)|`), gives the
first number (`high`). (D) A cell holding a year, date or period heading that ends in £ and a
money-shaped number (`Year to 31 Oct 19 £ 395,398`) gives that number, for every field. (E) A
year-heading row labelled Turnover opens the income rows below it, so a single row under it is the
turnover (`high`). (F) A plain line that is only the word Turnover, followed within three lines by
a line of only one or two money-shaped numbers, gives the first number (`high`); any other line in
between cancels it. (G) On a plain line the turnover label may follow the heading words Notes, YE,
Year ended, Year to, Period ended or As at, nothing else. (H) A dash then a number straight after a
plain-line label (`Turnover/income - 413`) is this year's nil. (I) A number joined to a letter
(`1s`, OCR for "is") is not a value. (J) A plain-line turnover is `high` when the label is the word
Turnover alone, the number is money-shaped and at most two letters lie between them; otherwise
`review`. Small or negative turnover is still `review`. (K) A zero total over zero category rows
counts as matching, so it is `high` (the 1-unit tolerance already did this; no code change).

Round 7b (turnover fixes from real misses). (1) OCR marks before a merged year heading in a cell
are ignored (`. 2023 £ 53,740` = 53,740; `. 2020 £ -` = nil), but not a £ (`£ 2000 50` keeps its
2000). (2) A number with a letter glued to its front is not a value (`A788`, OCR for 1788). (3) A
plain-line dash nil may follow dots, commas, semicolons, underscores or up to three junk letters
(`Turnover co . . - 904` = nil). (4) A letter-O cell just before a cell holding two numbers is
noise (`|o|55,199 2957|` = 55,199). (5) A table label cell over 120 characters is a whole
statement run into one cell and is read as a plain line (`181,38]` read as 181,381). (6)
Plain-line `Revenue` followed by account, reserve, rights, recognition, policy or support, and
Turnover followed by "is recognised / measured / stated / derived", represents, comprises, arises
or policy, are not turnover labels. (7) On plain lines two digits after one space are pence
(`Total Income 21,818 53` = 21,818.53), unless a digit, comma, % or / or a month follows. (8)-(9)
Rule J now covers Turnover, (total) income, (total) revenue, sales, sales income and total incoming
resources: `high` when only punctuation, £ or spaces lie between label and a money-shaped number
(so `Income of £3,358` and also `Turnover an 12,345` are `review`), or when this year is a dash or
nil word at most two junk letters on.

Round 7c (fixes from validating the 7b plain-line promotions: 8 wrong `high` turnovers in 51). (1)
A bare plain-line `Income` (no "total") is `high` only when an expenditure word (expenditure,
expenses, costs, outgoings) follows the number on the same line (`Income £699 Expenses £375 Total
Profit £324`); otherwise `review` (`Income 1,345 00 5000` was a component line). Total income,
total revenue, total incoming resources, turnover, revenue and sales keep the 7b rule. (2) A
plain-line turnover is `review` when more than 40 letters follow the number before the next digit
(a directors'-report sentence: `Total Income . £190,883 | We have continued ...`). (3) When the
document says its figures are in £'000, plain-line money values are scaled by 1000 and their raw
tagged ` [x1000]`, as table rows already were. (4) Fund columns on a plain line: when the next two
numbers follow this year's with at most two letters between, and the first two add up to the
third within 1% (as for table totals), the third is the value (`TOTAL INCOME £10,588 46 £15,171
00 £25,769 46` = 25,769.46; the OCR'd columns are £10 apart, so a £1 tolerance would miss it). (5)
Receipts, bank balance, brought forward, cash at bank, opening balance and balance at start rows
close the income rows under a value-less Income/Turnover heading, as cost and profit rows do.
Round 7d (rule 5 closed real income sections too early): a bank balance, brought forward, cash at
bank, opening balance or balance at start row is now skipped (not counted, the rows go on, so
`Opening Balance` no longer stops them before `Total Income`), and only a label starting
"Receipts" or "Total receipts" closes them as a cash statement (`Gate receipts & programme sales`
is an income row).

`score.py` also writes `score_by_layout.csv` (agreement split by `layout`) when the extraction file
has a `layout` column. Agreement rows carry `n_high` / `exact_rate_high` (rows where our value is
`high` confidence) and the versus-product rows repeat their counts as `high_*` for those rows.

## Fills (v1)

Owner decision: our values only fill blanks in the existing product, never replace a product
value. A fill is a study-set row on the PDF route (`source_dataset == pdf_extraction`) whose product
value is blank, where our value is present with confidence `high`. All splits are used (the split
is only an evaluation device). `make_fills.py` stops if the extraction has duplicate company-years
or lacks any study-set row.

    uv run --with-requirements ../../requirements.txt python make_fills.py
    uv run --with-requirements ../../test-requirements.txt pytest test_make_fills.py

Writes `output/proposed_fills.csv` (one row per filled cell: `uid`, `coyno`, `year_end_date`,
`field`, `value`, `status`, `layout`, `raw`, `file_path`, `run_code`) and
`output/proposed_fills_summary.csv` (per field, on PDF-route rows: rows, product blanks, fills and
product coverage before and after).
