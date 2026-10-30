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

Pure Python rules, no language model. Per document: the text from the CIC34 community interest
report onward is dropped (a heading, a line that is only the report title, or the Regulator's
"PART 1 - GENERAL DESCRIPTION", counted only after the first balance-sheet line). Table rows and
plain lines are matched by their label squashed to lowercase letters; the first labelled row with
a value wins. This year's figure is the first number after the label and notes column (the last
when the year heading runs prior year first). Brackets, even split across cells, mean negative;
`-`, `nil` and 0 are status `nil`. Creditors are given as a positive amount; net current
liabilities are negative. An unlabelled row just above the creditors row is read as total current
assets. Current assets - creditors = net current assets decides confidence: a match is `high`, a
single missing figure is `derived`, a mismatch leaves all three `review`. Turnover and employees
are `high` when found by an explicit label.
