# FCA society financials from modern annual returns (AR30)

Standalone enhancement (not part of the builder). Builds a dataset of the six figures in
**section 4.2** of the modern FCA annual return (AR30), plus the financial year-end, for
co-operative and community benefit societies on the Mutuals Public Register (`GB-MPR-` uids) that
are on the Spine: **one return per society per financial year**. Reads the local Braw corpus
markdown (no network). Regex only: no PDFs, no language model.

The classifier and the extractors for the older AR30 (Release 3, July 2014), the working men's
club return (AR41) and the credit union returns are kept and their documents counted in the run
summary, but only modern AR30 returns go into the dataset.

## Run

    python find_fca_financials.py --limit 50     # trial: a reproducible random sample (seed 42) of Spine-society documents
    python find_fca_financials.py                # full run: every GB-MPR document of a Spine society, all years
    python find_fca_financials.py --index small_index.csv   # repeat check on a hand-picked set of documents

Steps: (1) read the GB-MPR rows of the corpus index (all years); (2) keep societies on the Spine,
before any markdown is read; (3) optional `--limit` sample; (4) read and classify each document;
(5) keep modern AR30 returns; (6) set each return's year-end; (7) keep one return per society per
year-end. The run summary records the count after each step.

Inputs and defaults:

- `--corpus-dir` the local corpus markdown folder (default `D:\braw-corpus\markdown`). Files are
  read as UTF-8 text, with unreadable bytes replaced.
- `--index` the corpus index CSV (default `<corpus-dir>/corpus_index.csv`). Columns `file_path`
  (relative to the corpus folder), `jurisdiction`, `charity_number` (the society number with its
  suffix, kept exactly: 4026 and 4026R are different societies) and `year_end_date` (the date in
  the file name). Only `jurisdiction == GB-MPR` rows are used. A smaller CSV with the same columns
  can be passed for a repeat check.
- `--spine-dir` the Spine release folder (default
  `C:\Users\diarm\Dropbox\cso-spine\code\release-v1.3.2-Oct2026`). Only uid columns are read:
  - `TSCS_spine.spine.csv` `uid`: a society whose `GB-MPR-{number}` is a main Spine record has
    that as its Spine uid.
  - `TSCS_spine.matches.csv` `uid`, `orgA_uid`, `orgB_uid`: any other society is given the main
    Spine uid (`uid`) of the match rows where it appears as `orgA_uid` or `orgB_uid`. If it is
    matched to several main records, the first in sort order is taken and the society counted
    (`societies_with_several_spine_uids`).
  - `TSCS_spine.supplementary.csv` `uid`: the secondary GB-MPR records, counted only
    (`supplementary_societies`, and how many have no match row and so drop out).
- `--baseline-dir` the PDF pipeline's v4 build audit (default
  `D:\fca-annual-reports\archive\v4-baseline-20260727\build-audit-20260727`). The comparison runs
  whenever the folder exists and is skipped otherwise.
- `--out-dir` (default `./output`).

Tests: `pytest test_find_fca_financials.py test_benchmark_coops_uk.py`.

## Year-end and one return per year

Neither the date written on the form ("2.1 What date did the financial year covered by these
accounts end?") nor the date in the file name is reliable alone: forms carry typos (7580 says
2021 for a 2022 return) and some file-name dates are filing dates (4694: 2025-02-28 for a year
ended 31 March 2024). So each return's `year_end` is chosen as follows (`year_end_source` in
brackets); "near" means at most 7 days apart:

`accounts_year_end` is the date most often written in the document (the attached accounts) as
"year ended" / "period ended" / "year ending" followed by a date ("30 June 2022", "30th June 2022",
"30/06/2022"; any case, markup ignored).

1. no form date read (mostly scanned returns): a file-name date on the last day of a month and
   not in the future is kept (`filename+accounts` if the accounts date is near it, else
   `filename`), because the accounts' most frequent date can be the comparative (prior) year
   (7722). Any other file-name date (e.g. 2021-08-15) is a filing date, so the accounts date is
   used if found (`accounts`), else the file-name date (`filename`);
2. form date near the file-name date: the form date (`form`);
3. otherwise the accounts decide. If the accounts date is near the form date:
   the form date (`form+accounts`); if near the file-name date: the file-name date
   (`filename+accounts`); if there is none or it is near neither: the file-name date
   (`filename_unconfirmed`).

Three flags mark doubtful dates: the form date differs from the
file-name date (`year_end_disagrees`), the file-name date is 1 January (`filename_date_placeholder`;
1 January is rarely a real year-end and usually stands in for an unknown date), and the file-name
date is after the run date (`filename_date_future`).

A society's returns, taken in `year_end` order, belong to the same financial year until one has a
`year_end` more than 31 days after the previous return's (`SAME_YEAR_DAYS`): a resubmission,
two returns whose form dates agree, or near-identical dates such as 2025-03-30 and 2025-03-31,
or 2023-12-31 and 2024-01-31. When a financial year has several returns, one is kept (with its
own `year_end`), chosen in this order: confidence `high` over
`review`; then most of the six fields with status `parsed`, `nil` or `not_applicable`; then the
latest file-name date; then `doc_id`. `n_returns_for_year` says how many there were, and every
dropped return is listed in `fca_ar30_duplicates_dropped.csv`.

## Checks on the final dataset

Run after one return per year is chosen; nothing is dropped.

- **Gaps.** `days_since_previous_return` is the days between this row's `year_end` and the same
  society's previous `year_end` in the dataset (blank for its first row). `short_gap` is True
  when that is under 300 days: a possible wrong year-end, or a genuine short accounting period.
- **Implausible values.** A `parsed` value becomes status `review` (the value is kept) when it is
  above a ceiling (members 10,000,000; employees 100,000; turnover £20bn; assets £50bn; share
  capital £5bn; share interest rate 20%; `CEILINGS` in the script), or when it is above 0 and
  more than 100 times, or less than 1/100 of, the median of the same society's other rows for that
  field (parsed and above 0, at least 3 of them). Such fields are listed in `implausible_fields`
  and the row's `confidence` becomes `review`. Both rules use the values as extracted, before any
  are flagged.

## Forms

Each document is classified; only `ar30_modern` goes into the dataset. `ar30_2014`, `ar41` and
`cu_cy_return` are still extracted (and `credit_union` gives the year-end only) but only counted
in the run summary; the sections on those forms below describe the extractors. Checked in this
order:

- `ar30_modern`: title "Annual Return (AR30) form" (OCR `AR3O`, `AR30O`, and "(AR30O) for" with
  the "m" lost, accepted) or, when OCR lost the title page, the paper page footer "Mutuals Annual
  Return (AR3) ... Release N"; and "4.2 Based on the accounts" (OCR `4,2`, `4:2`, `Basedon`,
  `@Ccounts`, every word doubled as in 7404 accepted) or, when OCR lost that heading, "Section 4 -
  Financial information" (the block then starts there, 4681R) or "4.3 What Standard" (no block:
  all fields `missing`, e.g. 4406, 8272R). When OCR garbled the title (`(ARSO)`, `(AR30)]`,
  `(AR3$) fcrFm`), the "4.2 Based on the accounts" heading alone is enough, provided the document
  has no 2014-form marker (below) and no "Members at end of year" row (AR41 row A, 2014 row D).
  Either way, no AR41 title "Annual Return (AR41)" or AR41 paper footer. A bare "AR41" elsewhere
  does not count: it also matches account codes ("AR 412", "AR 41,809") and prose about the AR41
  (9663R, 7443, 32248R).
- `ar30_2014`: the older AR30, Release 3, July 2014 ("4.2 Has your society ...", OCR `4,2`
  accepted, or the page footer "AR 30 – registered societies (F) Release 3 July 2014"; the footer
  catches returns whose "4.2" is garbled, e.g. 4161, 7192).
- `ar41` (`AR41` or `AR 41`).
- `ar5`: the Friendly Societies Act 1974 return of specially authorised and benevolent societies
  (`A.R.5` / `A. R. 5A`, OCR `FORM AR.5`, `FORM AR.S`, `FORM ARS`, `FORMARS`; or, when the form
  number is lost, the printed header "a SPECIALLY AUTHORISED SOCIETY"). Classification only:
  nothing is extracted.
- `cu_cy_return`: "Annual return (CY) for credit unions" (not the "Annual return (CY) - Auditor's
  statement").
- `credit_union`: "credit union" in the first 3,000 characters (the cover page; usually the
  "Credit Union Accounts form"). Building and friendly societies that mention a credit union only
  deeper in their accounts (108B, 355B, 159B, 11BNI, 218F, 223F) are `other`.
- `other`.

## Credit unions

**Annual return (CY).** Each row reads "label | value | row code" (e.g. `||Total assets||4,225,676|C16|`).
A field's value is the number written just before its row code; scans may glue the code to the
value (`5,981,493.01C16`), and if OCR misread the code (`Att` for A11) the number right after the
row's label is used instead. When a document holds a web-form copy (bold "**Return Details:**"
header) that copy is read, and `layout` is `online`; otherwise the first copy is read and `layout`
is `scanned` (scanned printouts of the web form, and the 2018 spreadsheet template, e.g. 182C).
Year-end from "Return End Date: dd/mm/yyyy" when present, else blank.

| Output field | CY row | Meaning |
|---|---|---|
| `number_of_members` | A2 "Number of members at the financial year end" | count |
| `number_of_employees` | A11 "Total number of staff" | count |
| `assets` | C16 "Total assets" | £ |
| `turnover` | J13 "Total income" | £; total income, not a sales figure |
| `share_capital` | G1 "Members' share balances (total)" | £; members' savings, which a credit union holds as withdrawable share capital |
| `highest_rate_interest_paid_on_shares` | L5 "Rate of dividend" | %; the dividend rate paid on shares, not an interest rate |

`cu_totals_check` uses the return's own sums: C16 - D12 = E1 (total assets less total liabilities
= net assets) and J13 - K18 = L1 (total income less total expenditure = profit before tax), each
tested only when all three figures read. `pass` if every tested sum holds exactly, `fail` if one
does not, blank if neither can be read. Confidence is `high` only for `online` returns with
`pass` and every field `parsed`/`nil`; everything else is `review`. A dividend rate under 1
written without `%` (e.g. `0.5`, `0.01`) goes to `review` under the general value rules, as it
could be a fraction or a percentage.

**Credit union accounts form.** The cover page asks only "1. On what date did the financial year
in these accounts end?"; that date fills `year_end_on_form`. The form asks for no figures (the
accounts are attached), so all six fields are `not_on_form` and `confidence` is blank. Figures in
the attached accounts are not read.

## Layout

Layout, judged on the text up to the end of the first block (4.2 on the modern form, 2.1 on the
2014 form):

- `online`: the web form (no "(if any)" labels and no paper page footer
  "Mutuals Annual Return (AR3) ... Release N" or "Release 3 July 2014"). The 2014 form is paper
  only, so it is never `online`.
- `filled`: the PDF form typed into on a computer. Its tick boxes come through as `☒`/`☐`, and
  none of the OCR signs below appear.
- `scanned`: a paper form read by OCR (text recognition from an image). Signs: page-1 bullets read
  as `- e this form`, the footer bullet read as `@`, `®`, `©` or `e` (`FCA @ Mutuals ...`), or
  `fca.org.uk` read as `fca.orq.uk`. A paper form with neither tick boxes nor OCR signs is also
  treated as scanned.

On the 91 paper returns in the 12 Oct 2026 sample the two signs never overlapped: 14 filled (tick
boxes, no OCR signs; e.g. 5106R, 7550, 7670), 73 scanned by bullets/footer and 4 (2025 returns
from a newer OCR, e.g. 1040RS) by `fca.orq.uk` alone; none fell to the default.

AR41 uses its own signs (the AR30 ones do not fit: the web form also says "(if any)"):

- `online`: no paper footer "Mutuals AR41 Working Men's Club (F) ... Release N" (OCR `AR 41`,
  `AR 44`, `Workina` accepted) and the web form's guidance "Enter '0' where applicable" (paper
  forms say "Enter 'NIL'"). The title "Annual Return (AR41) form" is not used: Release 2/3 paper
  forms carry it too (1023W).
- `filled`: the paper footer, tick boxes and no OCR signs (e.g. 1038W).
- `scanned`: everything else, including paper forms whose footer was lost to OCR.

Grepping the 575 AR41 returns in the 3,000-document set gives 221 online, 9 filled and 345
scanned (228 of them Release 1). Some online returns are followed by a paper copy (831W, 1334W);
as for AR30, only the text up to the end of the first block counts.

## Method

The block runs from the first "4.2 Based on the accounts" to the next "4.3 What Standard"
(capped at 3,000 characters if that is missing). Markup, page footers and "Page N of N" are
removed, then each label is found in form order and its value is the text up to the next label.
Labels printed one under another with the values after them (e.g. 6365R) are filled in order.
A label whose table row ends in an empty cell (`|Number of employees (if any)||`) with nothing
before the next label is blank on the form and never takes the next row's value (829RS 2022 had
given employees the share capital, 48,800).

**2014 form.** The block runs from "2.1 You must enter the figures below" (or "2 Statistics" if
that is lost) to "2.2 Names of subsidiaries" (capped at 3,000 characters). Its lettered rows A-T
are split into lines (table rows, or picture-text lines at `<br>`); for each field below the row
is found by its label and the value is the rest of that row. The year-end comes from "1.2 Year end
date (dd/mm/yyyy)", written in boxes as `3 1 / 1 2 / 2 0 2 1`; anything else gives a blank.

| Output field | 2014 form row | Unit |
|---|---|---|
| `number_of_members` | D "Members at end of year" | count |
| `turnover` | E "Turnover for year" | £ |
| `assets` | J "Total assets (equal to amount in row O, below)" | £ |
| `share_capital` | L "Share capital" | £ |
| `number_of_employees` | not asked: blank, status `not_on_form` | |
| `highest_rate_interest_paid_on_shares` | not asked: blank, status `not_on_form` | |

Row O ("Total liabilities, share capital & reserves") is never read as share capital: a "share
capital" preceded by a comma or followed by "&" is skipped. A label found on more than one row
sends the field to `review`; a label not found gives `missing`. If a label's row holds no value,
the next line with text is used when it contains no letters (a value printed under its label).

**AR41 (working men's clubs).** Lettered rows A-L, of which four feed the output fields; no new
columns are added. Three versions:

- Release 2 (February 2019) and Release 3 (April 2024) paper forms, and the online web form: rows
  A-L under "4.2 Based on the accounts", ending at "5.1 Please select the audit option" or
  "Section 5". Year-end from "2.1 What date did the financial year ... end?" as for modern AR30.
- Release 1 (April 2013) paper form: rows A-K (no employees row) under "2.1 You must enter the
  figures below", ending at "3 The audit" / "3.1 Type of audit". Used when there is no 4.2 block.
  Year-end from "1.2 Year end date / Please enter year below", read as for the 2014 form; it is
  almost always OCR noise, so blank.
- A return with neither block (e.g. 1082W 2018, 588W 2021) gives `missing` for all four fields.

| Output field | AR41 row | Unit |
|---|---|---|
| `number_of_members` | A "Members at end of year" | count |
| `turnover` | B "Turnover for year" | £ |
| `assets` | G "Total assets (E+F) (equal to amount in K below)" | £ |
| `number_of_employees` | L "Number of employees (if any)"; Release 1: `not_on_form` | count |
| `share_capital` | not asked: `not_on_form` | |
| `highest_rate_interest_paid_on_shares` | not asked: `not_on_form` | |

Turnover caveat: the AR41 gives no guidance on what "Turnover for year" covers, so clubs may
define it differently from AR30 societies. Row C ("Total (of) income and expenditure (receipts
and payments added together)") is a different measure and is never read as turnover.

Paper forms (all releases) are read row by row, as for the 2014 form. The online form often
prints the labels apart from the values (e.g. 1001W: `7446 74603 22853 97456 10388 0 87068
97456` under the D-L labels). For online returns the numbers after the "Enter '0' where
applicable" line are therefore taken in order, after dropping picture text (which can repeat a
value, 1097W). They are used only if there are exactly 12 and the form's own totals hold:
G = K and E + F = G (`ar41_totals_check` = `pass`). Otherwise (`fail`) the rows are read by
label as for paper and the return cannot be `high`. Grepping gives 147 pass and 74 fail of the
221 online returns; fails include clubs whose own figures do not add up (1008W 2019: G 703,991,
K 704,021) and layouts with a different count of numbers.

Value rules (mirroring the PDF pipeline): £, commas and bold are removed; `N/A` -> `-9`
(`not_applicable`); `NIL`/`NONE` -> `0` (`nil`); a lone letter `O`/`oO` -> `0` (`nil`) on the
online form only, `review` on filled and scanned forms (no filled form in the sample used a letter
O for zero); anything else not cleanly numeric (spaces inside a number
such as `64, 205`, thousands groups that are not 3 digits such as `97,477107,388`, unbalanced brackets, more than 2 decimals on money, decimals on a count, a rate
over 100 or written with £, a digit before £ such as `1£179,522` where an AR41 box border was read
as a 1) -> `review` with the raw text kept; no value -> `missing`. A field the form does not ask
for -> `not_on_form` (2014 form and AR41; not counted as missing).

## Outputs (`output/`)

- `fca_ar30_financials.csv`: the dataset. Modern AR30 returns of Spine societies, one row per
  society per `year_end`, sorted by society number and `year_end`. Columns below.
- `fca_ar30_duplicates_dropped.csv`: one row per return dropped by the one-per-year rule:
  `society_number`, `year_end` (of the kept return), `kept_doc_id`, `dropped_doc_id`, `values_differ` (True if any of
  the six values differ between the kept and dropped return; blank equals blank) and
  `fields_differing` (those fields, `;`-separated).
- `baseline_comparison.csv`: one row per (return, field) the PDF pipeline parsed: our value and
  status, the baseline value and whether they agree to 2 decimal places. Matched on society
  number and our `year_end` against the baseline's document date; baseline restricted to modern,
  releasable returns.
- `run_summary.json`: `spine` (societies with a Spine uid, directly or through matches;
  supplementary societies; societies matched to several Spine uids), `steps` (GB-MPR index
  documents and societies, after the Spine filter, after `--limit`, files missing, documents
  read, by form type, modern AR30 rows, after one-per-year, duplicates dropped and how many of
  those differ in value), `plausibility` (implausible values flagged per field, rows demoted from
  `high`), then for the dataset: by layout, by confidence, by `year_end_source`, flag counts
  (including `short_gap`), `n_returns_for_year` counts and field status; plus agree / disagree / ours-missing
  per field against the baseline.

### Data dictionary: `fca_ar30_financials.csv`

| Column | Meaning |
|---|---|
| `uid` | Spine uid of the society: its own `GB-MPR-{number}` if it is a main Spine record, otherwise the main record it is matched to (e.g. a `GB-CHC-` charity) |
| `mpr_uid` | `GB-MPR-{society_number}`, the society's Mutuals Public Register uid |
| `society_number` | FCA society number with its register suffix (e.g. `7625R`, `2619RS`), from the corpus index |
| `doc_id` | `GB-MPR/{society_number}/{filename_year_end}`, identifies the return |
| `file_path` | the markdown file, relative to the corpus folder |
| `year_end` | financial year-end of the return (ISO date), chosen from the form, file-name and accounts dates (see Year-end and one return per year). With `society_number`, the row key |
| `year_end_source` | how `year_end` was chosen: `filename` (no form date, and a month-end file-name date or no accounts date), `accounts` (no form date; file-name date not a month end, or in the future), `form` (form within 7 days of file name), `form+accounts` / `filename+accounts` (the accounts date confirms that one; `filename+accounts` also when there is no form date), `filename_unconfirmed` (they disagree and the accounts confirm neither, or give no date) |
| `filename_year_end` | the date in the file name (corpus index `year_end_date`) |
| `year_end_on_form` | the date answered to the form's question 2.1, blank if it could not be read |
| `accounts_year_end` | the date most often written as "year/period ended/ending <date>" in the document (the attached accounts), blank if none found |
| `year_end_disagrees` | True if the form date was read and differs from the file-name date |
| `filename_date_placeholder` | True if the file-name date is 1 January (likely a stand-in date) |
| `filename_date_future` | True if the file-name date is after the run date |
| `n_returns_for_year` | number of modern AR30 returns found for this society's financial year (year_ends within 31 days of each other; 1 = no duplicates) |
| `days_since_previous_return` | days since the same society's previous `year_end` in the dataset; blank for its first row |
| `short_gap` | True if `days_since_previous_return` is under 300 |
| `layout` | `online` (web form), `filled` (PDF form typed into) or `scanned` (paper read by text recognition); see Layout |
| `number_of_members` | members at year-end (count) |
| `turnover` | turnover for the year (£) |
| `assets` | total assets (£) |
| `number_of_employees` | number of employees, if any (count) |
| `share_capital` | share capital (£) |
| `highest_rate_interest_paid_on_shares` | highest rate of interest paid on shares, if any (%) |
| `{field}_status` | for each of the six fields above: `parsed`, `nil` (written as NIL/NONE/zero, value 0), `not_applicable` (N/A, value -9, a missing-data code), `review` (text found but not a clean number, value blank; or a value that failed the plausibility check, value kept) or `missing` (nothing found; value blank) |
| `{field}_raw` | for each of the six fields: the text read from the form before cleaning |
| `implausible_fields` | `;`-separated fields whose parsed value failed the plausibility check (status set to `review`, value kept); blank if none |
| `confidence` | `high` (online or filled, every field `parsed`/`nil`/`not_applicable`, none implausible) or `review` (everything else, including all scanned returns) |

`form_type` is not a column: every row is `ar30_modern`. The AR41 and credit union totals checks
are not columns either, as they apply only to those forms.

## Confidence

- **high**: online or filled, every field `parsed`, `nil` or `not_applicable`, and no value
  flagged as implausible.
- **review**: every other return (all scanned returns, and online or filled returns with any field
  missing, in review or implausible).

(The extractors for the other forms also set confidence: the 2014 form and AR41 as above, with
`not_on_form` allowed and online AR41 needing `ar41_totals_check` = `pass`; the credit union CY
return when online with `cu_totals_check` = `pass`. These rows are not output.)

## Known limits

- Scanned paper returns are mostly OCR noise: labels go missing (e.g. 5420R, 4856), values come
  out as `Ce`, `jo`, `BB`, and the year-end date is unreadable. These stay `review`.
- When a label is lost to OCR its value is lost too (text before the first found label is ignored).
- The filled/scanned split rests on tick-box glyphs and a few OCR signs seen in this sample. A
  filled form whose tick boxes do not come through falls to `scanned` (safe: `review`); a scanned
  form showing tick boxes and none of the OCR signs would wrongly get `filled`. None seen so far.
- Filled forms that write a dash for nil (1032RS 2021: `-`) give `missing` and go to `review`.
- Only the first 4.2 block is read; documents holding a second copy (4253R) use the first.
- Modern AR30s whose 4.2 heading is lost (1229RS, 4406, 4428, 4681R, 8272R) are classified but
  mostly give `missing` or `review`: the figures went with the heading. 7404 (every word doubled)
  gives doubled values such as `£508,000 £508,000`, which go to `review`.
- A second copy of the 4.2 heading inside the block (829RS) is read as part of the preceding value,
  which then goes to `review`.
- Credit union CY scans: a value split over two lines (182C `2,034,399.1` / `4 G1`) gives the
  wrong number (`4`); scanned returns stay `review`.
- 2014 form: OCR often drops rows A-E (members, turnover) entirely.
- AR41: Release 1 returns are all scanned and OCR often drops rows A and B. Online returns that
  fail the totals check and put two rows on one line (1046W 2018: `**A. Members at end of year**
  300 **B. Turnover for year** 110416`) give `review` for those rows.
