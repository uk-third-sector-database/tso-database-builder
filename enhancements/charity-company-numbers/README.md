# Company numbers from charity accounts (NI, Scotland, England and Wales)

Standalone enhancement (not part of the builder). For every charity on the Spine that has no
charity-to-company link, it reads the text of the charity's **latest** annual accounts, picks out
anything that looks like a Companies House number, looks each number up on the Companies House
public data API, and scores each (charity, number) pair.

One script, `find_company_numbers.py`, replaces the two near-identical scripts that used to live in
`../ni-company-numbers/` and `../sc-company-numbers/` (merged 2026-12-03). Those folders keep their
READMEs (the detailed NI and Scottish rules), original outputs and caches.

## Run

    python find_company_numbers.py --jurisdiction ni  --suffix _v132
    python find_company_numbers.py --jurisdiction sc  --suffix _v132
    python find_company_numbers.py --jurisdiction chc            # England and Wales
    python find_company_numbers.py --jurisdiction chc --limit 1500   # trial; downloads nothing
    python -m pytest -q test_find_company_numbers.py             # 38 checks, no network

(Python: `C:/Users/diarm/.venvs/tso-spine/Scripts/python.exe`; needs only pandas.)

Options: `--release-dir` (default `code/release-v1.3.2-Oct2026`), `--work-dir` (default: see table),
`--out-dir` (default `./output`), `--suffix` (added to output file names), `--limit N`,
`--no-download` (chc: use only documents already on disk), `--legacy-matches` (matches file with the
original 8 columns only, for comparing with the old runs), `--ch-keys` (project `.env`, line
`COH_API_KEYS=...`), `--api-keys` (corpus API key file, "prod" entry), `--corpus-root`
(`D:/braw-corpus/markdown`). Keys are never printed or logged.

All runs are resumable: documents and Companies House answers are cached as files, so a re-run
only requests what is missing.

## What differs between the three registers

Everything that differs is in the "Per-jurisdiction" sections of the script and the `JURISDICTIONS`
settings table; the Companies House client, key handling, safe file writes, name and postcode
cleaning, trading-subsidiary check, Spine look-ups, scoring skeleton and outputs exist once.

| | `ni` | `sc` | `chc` |
|---|---|---|---|
| Spine uids / links | `GB-NIC-`, `ccni` | `GB-SC-`, `OSCR` | `GB-CHC-`, `ccew` |
| Number pattern | `NI` + 5-6 digits, `R0` + 6 | `SC` + 6 (OCR letter O allowed) | 8 digits; 6-7 digits (leading zeros dropped); `SC`/`NI`/`OC` + 6 |
| Keyword rule | any company word in the 100 characters before, or the only number in the document | nearest keyword before the number is a company word (or number is not `SC0...`) | nearest keyword before the number must be a company word, otherwise the mention is not a candidate at all |
| Documents | corpus API (catalogue by year) | local folder of OSCR accounts | local corpus copy, plus corpus API for charities with no local copy |
| Default `--work-dir` | `../ni-company-numbers/work` | `../sc-company-numbers/work` | `./work` |

### England and Wales (`chc`) in detail

- **Targets**: `GB-CHC-` rows of `TSCS_spine.spine.csv` with no `ccew` -> `CH` row in
  `TSCS_spine.matches.csv`: **272,145** in v1.3.2.
- **Documents**: the latest year end per charity in `D:/braw-corpus/markdown/corpus_index.csv`
  (read-only). For targets with no local document, the corpus API's yearly catalogue (28 requests,
  cached to `work/catalogue_gb_chc.csv`) shows which of them have any accounts; for each of those the
  script asks `GET /catalogue/charity/GB-CHC/{number}`, takes the last entry and downloads
  `GET /accounts/GB-CHC/{number}/{year_end}?format=raw` to `work/docs/GB-CHC/`. Paced at one request
  per 0.55 s (under 120 a minute); a 429 answer waits for its Retry-After.
- **Numbers**: 8 bare digits also describes bank account numbers, so a mention only counts when a
  company word ("company", "registered number", "registered in England", "limited by guarantee",
  "Companies House", ...) is the nearest keyword in the 100 characters before it. Charity words
  ("charity number", "registered charity", "charity registration number", ...) and other words
  ("account number", "sort code", "VAT", "tel", ...) compete; ties go to the charity word. For
  numbers written with all 8 digits or a prefix other than `SC0`, charity words are ignored (such a
  number cannot be a charity number). Figures with thousands separators, decimals and
  space-separated digit runs (phone numbers) are not matched.
- **Scoring**: the same as NI/SC (below), plus two England-and-Wales rules: partnership types
  (`llp`, `limited-partnership`, `scottish-partnership`) are capped at medium, and a would-be high
  whose company name contains TRUSTEE(S) or NOMINEE(S) that the charity name lacks goes to review
  (a corporate trustee is a separate body, e.g. Hollybank Trust / HOLLYBANK TRUSTEES LIMITED).

## Scoring (all registers)

Every candidate number is looked up on Companies House (except, for `sc` and `chc`, the charity's
own number). Then:

- **low**: not on the register; already linked to another charity of the same register
  (`linked_to_other_charity`); already folded into a different Spine organisation (`folded_into`);
  or the charity's own number.
- **high**: on the register, specific (the keyword rule above), name similarity >= 0.85, and no
  trading-subsidiary word (TRADING, ENTERPRISES, SERVICES in the company name only).
- **review**: as high but fails the subsidiary (or, chc, trustee) check; or name differs and the
  postcode is the same.
- **medium**: on the register, otherwise weaker. A charity with more than one high has all of them
  moved to medium.

`implication`: **dedup** = the company already has its own Spine row, so linking merges two Spine
rows; **enrich** = the company is not on the Spine, so linking only adds a company number.

Company status and dates are recorded (`ch_status`, `ch_incorporation_date`, `ch_dissolution_date`,
`charity_registerdate`, `charity_removeddate`) and summarised in `date_flag` ("company dissolved
before charity registered" / "company incorporated after charity removed"). As in the original
NI/SC scoring, status and dates do **not** change the tier; no high row in any of the three runs
carries a date flag.

## Outputs (`output/`)

- `{ni,sc,chc}_company_number_matches{suffix}.csv` - high-confidence rows in
  `TSCS_spine.matches.csv` layout (`match_type = "companyid - accounts regex"`) plus
  `charity_number` and `company_number`, so the build can key on numbers rather than uids.
  For chc, `orgA_id_in_source` is `{number}-0`, as the release writes CCEW main records.
- `{..}_review{suffix}.csv` - the review and medium tiers, all evidence columns.
- `{..}_company_number_candidates{suffix}.csv` - every (charity, number), all tiers.
- `{..}_run_summary{suffix}.json` - counts and timings.

## Run log, 2026-12-03

**Regression check** (new script vs the original outputs, Spine v1.3.1, cached documents and
Companies House answers, 0 new requests):

    python find_company_numbers.py --jurisdiction ni --release-dir <release-v1.3.1-Sep2026> --legacy-matches --out-dir <scratch>
    python find_company_numbers.py --jurisdiction sc --release-dir <release-v1.3.1-Sep2026> --legacy-matches --out-dir <scratch>

| | md5 of matches file | result |
|---|---|---|
| ni | 7a48cf39657e7c2962c16a7bbc81ed77 | identical to `../ni-company-numbers/output/ni_company_number_matches.csv` |
| sc | baeaf4ecd6389d1efa0a9a16342adcfe | identical to `../sc-company-numbers/output/sc_company_number_matches.csv` |

The candidates files are also identical on every original column (two columns added at the end:
`charity_registerdate`, `date_flag`). Repeated after the last code change: same md5s.

**Runs against Spine v1.3.2** (about 35 s each for ni and sc, all from cache):

| | targets | with a document | candidate rows | high (dedup / enrich) | review (dedup / enrich) | medium (dedup / enrich) | low |
|---|---|---|---|---|---|---|---|
| ni `_v132` | 6,271 | 5,062 | 299 | 152 (148 / 4) | 19 (17 / 2) | 36 (8 / 28) | 92 |
| sc `_v132` | 41,037 | 3,781 | 3,633 | 100 (90 / 10) | 16 (1 / 15) | 43 (2 / 41) | 3,474 |
| chc | 272,145 | 58,595 | 7,028 | 1,959 (1,619 / 340) | 771 (206 / 565) | 1,093 (156 / 937) | 3,205 |

- ni and sc: the v1.3.2 results are the same rows as v1.3.1 (the unlinked NI and Scottish charities
  did not change between the two releases); the new files only add the two number columns.
- chc documents: 57,027 targets had a local document; 1,568 more had accounts on the corpus API and
  were all downloaded (0 failures); 213,550 targets have no accounts anywhere (mostly removed or
  small charities). 5,850 documents contained at least one candidate number.
- chc Companies House: 4,443 distinct numbers looked up, 0 outstanding failures, 4,322 candidate
  rows on the register.
- chc high tier: 1,522 of the 1,959 are removed charities and 1,482 of the companies are dissolved
  (pairs the charity register no longer carries a company number for). 1,928 have name similarity
  >= 0.95. Low tier: 2,196 own charity number, 510 not on the register, about 500 already linked or
  folded elsewhere.
- chc timings: first run 41 min (documents 1,779 s, of which about 29 min downloading; reading
  58,595 documents 397 s; Companies House 277 s; scoring 14 s). Completion run 9 min (reading 234 s,
  1,105 remaining lookups 286 s).

**Problem met, and the fix.** The first chc run made Companies House lookups 8 at a time (about 15
a second across the 12 keys). After 3,240 lookups Companies House refused every request from this
machine (HTTP 403) for several minutes, although each key was inside its own limit; 1,105 lookups
failed. Lookups are now one at a time, at most 4 a second, and the run stops asking as soon as a
403 arrives. The refusal lifted within about 5 minutes and a re-run completed the 1,105 lookups.

**Known limits**

- For 7,784 chc targets the corpus API holds a newer document than the local corpus copy. As
  specified, the local copy is used whenever one exists, so for these the document read is the
  latest *local* one, not the latest overall.
- The keyword rule is positional. Layouts such as "Company number / Charity number" on one line
  with both numbers on the next can misread which is which; the own-number and name checks catch
  most of these.
- The review tier for chc is mostly trading subsidiaries, corporate trustees and connected
  companies at the charity's address; the medium tier is mostly accountants, examiners and
  corporate trustees (useful as a list of mentioned companies, not as links).
- Not type-checked: pyright is not installed in the project environment (the script compiles and
  the 38 checks pass).
- Nothing is committed.
