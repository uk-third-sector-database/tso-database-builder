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

### Round 8 (income statements)

Turnover from income-and-expenditure layouts with no Turnover row. Owner definition: the statement's
total income counts; a sole income line is the total; cash receipts statements do not count. Most
rules open the existing income-rows mechanism (component rows collected, a total or unlabelled row
checked against their sum, a cost / expenditure / profit row ending them: one row `high` when its
label is an income word, several summed `review`). (1) A plain line that is only an income heading
(`#### INCOME`, Incomes, Revenue, Turnover, Incoming resources, Ordinary income/expense; no digits)
opens the income rows of a table starting within the next three non-blank lines; a plain line with
digits cancels it. (2) A year-heading or value-less row naming the statement (Income statement,
Profit and loss (account), Income and expenditure (account), Statement of income, Income
expenditure) opens the income rows below it (`|Income Statement|2023|2022|` + `|Grants and
Funds|32440|`, then Expenditure = 32,440 `high`). Inside open income rows a row labelled with the
word Turnover (`|Turnover|58,941|` under `Profit and loss account`) is the turnover itself (`high`)
and closes them, not one row of a sum. (3) An income heading glued to the first income row
(`|INCOME Donations|10,000|`, `|Income Fees|690|`: income followed by donations, grants, fees,
subscriptions, sales, (project) funding, interest, trading, services or contracts) opens the income
rows with that row as the first. (4) A merged label with both values in one cell may start with
income, total income, revenue or sales as well as Turnover (`|income Expenditure|104,031
(113,920)|` = 104,031 `high`); not income tax / from / funds / statement / reserve or an income and
expenditure account or reserve. (5) On a plain line, when no turnover label starts the line, a total
income / turnover / revenue / sales / incoming resources label anywhere on it counts, also with the
T lost (`Profit & Loss otal income £2,201 79)` = 2,201.79); confidence as rule J. Not bare income.
(6) A directors'-report sentence: (sales) turnover, then within 60 characters was / were / of /
amounted to / totalled / reached, at most three marks, an optional £ and a money-shaped number
(`Sales turnover in the year under review was £13,707`) = `high`. Not staff or stock turnover, not
policy text (is recognised / measured, represents, comprises, arises, policy), not a year or a
percentage, and not when threshold, limit, exceed, below or above comes between (`below the VAT
threshold of £85,000`). (7) Table labels sales revenue, sales turnover, total turnover, income
receivable / received, total income received, revenue income and trading income are turnover;
income statement, income and expenditure account, income funds, deferred / accrued income, other
(operating) income, investment income and interest income are not. (8) A table whose first value
row (after year and £ heading rows only) is a lone income row (donations, grants, fees,
subscriptions, sales, (project) funding, trading, services, contracts, grants and funds, donations
and grants received, funding received, grant income, grants received; not interest) followed
straight away by a cost / expenditure row: that row is the turnover (`|Grants|79,306|` then
`|Projects expenditure|` = 79,306 `high`). More income rows after it are collected as usual; any
other row, or the table ending first, drops it.

`score.py` also writes `score_by_layout.csv` (agreement split by `layout`) when the extraction file
has a `layout` column. Agreement rows carry `n_high` / `exact_rate_high` (rows where our value is
`high` confidence) and the versus-product rows repeat their counts as `high_*` for those rows.

### Round 9 (validation fixes)

Fixes for wrong `high` turnovers found when validating Round 8 on the dev split. (1) A merged-label cell
holding a number then exactly two digits is pounds and pence, one number, so it does not make a merged
label (`|Sales, General and Administrative Expenses|£1,438 94|`, `|Income received in advance| 4,194
00|||72796|||` give no turnover). The rest of a merged label must also be a second label: it may start with
a cost / expense word (`Cost of sales`, `Administrative Expenses`, `Expenditure`), but a cost, expense,
administrative, deferred, advance, payable or accrued word further on makes it one expense or creditor label
that starts with an income word. Neither label matched the turnover table labels already (those must match
in full; only the Turnover word takes two stray letters), so no change there. (2) Inside open income rows a
row whose label is Note / Notes is a notes-column heading row: skipped, neither a total nor an income row
(`|Notes|313 16 £|31315 £|` after a plain `Income` heading). (3) A cell holding a number then a thousands
mark (`199 £000`, `8 £000`, `1998 £ 000`, `£k`) is a heading, not a value; the row still marks the table as
£'000. A lone `£ 000` stays a zero (Round 6). (4) An unlabelled or total row with a nil value before any
income row (`|Income|||` then `||=||`) is skipped and the income rows stay open. (5) Directors'-report
sentence (Round 8 rule 6): not when include(s / d / ing), attributable, proportion, share, part, element or
portion comes between the turnover word and the number (`Turnover also includes grant income of £30,480`);
not when the turnover word follows "in (the)", "to (the)" or "of (the)", so it must be the subject (`... was
included in the tumover for the year`); and a k after a £ amount is thousands, here and on plain lines
(`Turnover reached £216k` = 216,000). (6) A plain-line dash or nil word is `high` only when at most one
number and at most 30 characters follow it (`Turnover - 2,997` stays `high`; a garbled run-on line with
`Total income - 7,590 6,060 Expenditure ...` is `review`).

Round 9b (Round 8 rule 2, the statement-name heading, opened income rows in the wrong places). (1) A contents
page (`Income and Expenditure Statement`, then `|AuditExemptionStatement |8|` and `||=||`) gave a nil turnover at
`high`. (a) In income rows opened by a statement name or by a plain income heading line, a row with a value whose
label is not blank, not a total and not an income word (Turnover labels, revenue, sales, income, fees, grants,
donations, subscriptions, contracts, services, trading, funding, commission, interest) cancels them, as for the
lone-income-row tables of Round 8 rule 8. (b) A total over a single income row is `high` only when it equals that
row (within 1%), otherwise `review`; this also applies to staff-number tables with one category row. (c) A total or
unlabelled row with a nil value is skipped, and the rows stay open, while the income rows above it add up to more
than zero (the Round 9 rule already skipped it before any income row). (2) Balance-sheet reserves (`|Total Net
Assets||0|165.00|`, `|Profit and Loss Account||||`, `|TotalFunds:||0|165.00|`) gave 165. (a) A row whose label
starts total funds, total reserves, total equity, total net assets, capital and reserves, shareholders' funds,
members' funds or total capital is never an income total: it cancels open income rows (so "Total funds raised"
would too). (b) Income rows opened by a statement name take a total row only after at least one income row; a total
straight below the name cancels them (a total labelled as turnover, such as `Total income`, is still taken as
itself). (c) Once a table has a row labelled (total) net assets or capital and reserves, a statement name below it
(`Profit and loss account` as a reserve) opens nothing.

Round 9c (Round 8 rule 6, the directors'-report sentence, took the audit-exemption bullet `- Having a turnover of
£632,000 or less` as a `high` turnover of 632,000 when the real income was 0): "of" counts as the verb only when
achieved, generated, recorded, reported, had, has, with, made, delivered, produced, saw or total comes in the 40
characters of the same sentence before the turnover word (`The company had a turnover of £5,000`; bare `turnover of
£X` gives nothing); a limit word within 40 characters after the number (or less / more / under / over, (not) more
than, less than, exceed(ing), threshold, limit, exempt, qualif-, small compan-, micro, criteria, conditions) drops
the match (`... its turnover of £1,200,000 does not exceed the threshold`); and a line that starts with a list marker
(-, •, *, (a), a), i.) then having / has / with and the turnover word (the s.477 / s.382 conditions) gives no
sentence turnover.

Round 9d (from a hand check of 100 new turnover fills). (1) A directors'-report sentence (Round 8 rule 6) is now
always `review`: it was right only 60% of the time (`our sales turnover was £5,825` where most revenue was agency
commission; report figures that disagree with the audited accounts). The value is still recorded. (2) Trading
income is a component, not turnover: `tradingincome` is no longer a turnover table label (Round 8 rule 7), so
`|Trading Income|£85,217||£85,217|£66,726|` joins the income rows and the later `|Total Income|...|£144,936|` row
gives 144,936. (3) An unlabelled row whose second cell is a bare number (an account code) and a later cell a word
label (4+ letters, not Note / Notes) takes that later cell as its label and only the cells after it as values
(`||3200|Fee Income ASC|30488.99|` = 30,488.99, not 3,200 as a section total). (4) A cell that is only a year,
with or without a £ before it (`£ 2008`), is a column heading, never a value, so `||£|£|£ 2008|£ 2007|` is a
year-heading row. (5) A label containing restricted, unrestricted, designated or endowment (and the OCR spelling
`restncted`) is never the turnover: not a section total, not a merged label, not a sole income row; it stays a
component row (`|Total Restncted Income|17,285 71|` then `|Total Income|31,246 95|` gives the Total Income row,
`review` since one component does not equal it). Table cells still drop pence after a space (31,246). Direct
table labels needed no change, as none of the turnover labels can contain these words. (6) A bare plain-line
`Income ... Expenditure` turnover (Round 7c rule 1) is `review` when the document has an opening balance, opening
bank balance, (balance) brought forward or balance at start anywhere (letters only, so across lines and cells
too): a cash account (`Income £15503.13 Expenditure £13869.34` beside `|OpeningBalance|£9450.06|`).

Round 10 (financial-year headings). A cell that is only a financial year, two years separated by `/`, `-` or `–`,
each two or four digits, the second the first plus one, with an optional `FY` before and `£` after (`2018/19`,
`18/19`, `2019-20`, `2020/2021`, `FY 20/21`, `FY2020/21`), is a year heading for the year it ends (the second part;
a two-digit year is 19xx above 50, else 20xx). It is never a value and counts as a heading cell, so
`||18/19|19/20|20/21|` is a year-heading row: with year-end 2021-03-31 the table runs prior year first and
`|Income Grant Funding|£24080|£24500|£49045|` gives 49,045 (`high`, then Expenditure ends the income rows), where it
gave the oldest column, 24,080. Fractions and dates do not qualify (`1/2`, `3/4`, `31/3`, `12/2020`). A financial
year merged with its value in one cell (`20/21 £ 2,306`) is not handled.

## Fills (v2, 2026-11-02)

Owner decision: our values only fill blanks in the existing product, never replace a product
value. A fill is a study-set row on the PDF route (`source_dataset == pdf_extraction`) whose product
value is blank, where our value is present with confidence `high`. All splits are used (the split
is only an evaluation device). `make_fills.py` stops if the extraction has duplicate company-years
or lacks any study-set row.

Results. `proposed_fills.csv` holds 64,690 fills on the PDF route: turnover 10,890, current assets
41,643, creditors 2,553, net current assets 1,221, employees 8,383. Turnover coverage on PDF-route
rows goes from 29.5% to 37.2% (v1: 36.0%, from 9,088 turnover fills). Turnover fills by
`label_kind`: income_total 5,218, turnover 3,661, section_total 1,219, component 607, plain_line
174, sentence 11. On the dev split after Round 9d, turnover is exact against XBRL truth 99.57% of
the time (`high` 99.84%); the test split, scored once, gives 99.38% (`high` 99.77%). The other
fields are unchanged from v1. A hand check (2026-11-02) of 100 turnover fills new since v1,
stratified by `label_kind` and re-scored after Round 9d: 82 of the 87 still rated `high` are right
(94%); income_total 19/20, section_total 20/20, plain_line 13/13, turnover 13/14, sentence 6/6, component 11/14.
Component fills (a sole income line taken as the total) are the weakest kind: in the wrong cases
the statement printed a larger total that OCR had displaced or merged. Users who want only
Turnover-labelled figures can filter on `label_kind`. Owner decision (2026-11-03): component fills are
kept in the fills file, flagged by `label_kind`, rather than dropped.

    uv run --with-requirements ../../requirements.txt python make_fills.py
    uv run --with-requirements ../../test-requirements.txt pytest test_make_fills.py

Writes `output/proposed_fills.csv` (one row per filled cell: `uid`, `coyno`, `year_end_date`,
`field`, `value`, `status`, `layout`, `raw`, `label_kind`, `file_path`, `run_code`) and
`output/proposed_fills_summary.csv` (per field, on PDF-route rows: rows, product blanks, fills and
product coverage before and after; then one row per turnover `label_kind` with its fill count,
other columns blank, `label_kind` blank on the per-field rows).

`label_kind` says what a turnover fill's figure was labelled (blank for the other four fields). It
is read from `raw`: for a table row (`|label|...|`) the label cell, for a plain line its first 60
characters, squashed to lowercase letters. The first that applies:

- `turnover`: a Turnover spelling (turnover, tumover, turmover, tarnover, turriover, tumnover,
  urnover), revenue, sales (not "sales and administrative") or income receivable.
- `income_total`: total income, (total) incoming resources, or a bare income label (income,
  incomes, gross income, income received, income and grants).
- `section_total`: a table row with no label or labelled just Total(s): the total row of an income
  section.
- `component`: trading income (not total income; a component since Round 9d), or any other table row
  (grants, donations, fees...): a sole income line taken as the total.
- `sentence`: a plain line saying "for the year", "for the period", "in the year" or "under
  review".
- `plain_line`: any other plain line.
