# Regenerating the TSCS Organisation Register (Spine): Run Book

This document describes the complete process for regenerating the Third
Sector and Civil Society (TSCS) Organisation Register from scratch. It was
written in July 2026 after a full review of the pipeline, so that the Spine
can be rebuilt without relying on any one person's working knowledge.

Read this alongside:

- `README.md` — quick start.
- `tscs_database_builder.tex/pdf` — the technical appendix (method detail,
  source URLs, download dates used in past builds).
- The published guidance:
  https://uk-third-sector-database.github.io/guidance/tcss-organisation-register-guidance.html

**v1.4 (December 2026) readers:** the changes in that release — ten
linkage rules, the classification change, the publish filter, the faster
build and the partial-rebuild command — are described in one place, §7.
Open items for the next version are in §8.

## 1. How the pipeline fits together

```
raw register downloads            (step 0 — manual/scripted, see §3)
        |
  preprocess: stamp each file's snapshot date ("iteration"), concatenate
        |                         (steps 1–3)
  per-source handlers: one standardised "sub-spine" CSV per register
        |                         (step 4)
  build-spine: rule-based record linkage across registers
        |                         (step 5)
  check-spine + SIC codes + cso_type classification
        |                         (steps 6–8)
  seed-supplementary + suppress-echo-matches
        |                         (steps 9–10)
  TSCS_spine.{spine,supplementary,matches,SIC_codes}.csv
        |
  release gates: validate-release + population source alignment (§5)
```

All commands run **from the repo root**. Data lives in sibling folders
(outside the repo, so nothing large is ever committed):

- `../raw_data/` — one subfolder per source (see §3 for exact names).
- a **new, clean staging directory per build** — all intermediates and
  outputs of that run. The build script requires it not to exist yet.
- `../public_spine_data/` — holds exactly the four signed CSVs of the
  accepted release. **Never run a build in this folder.** Promote the four
  final CSVs into it only after a build passes every gate in §5, and
  re-hash them after copying.

The whole recipe is scripted in `spine_bash_script.sh` (run under Git Bash
on Windows). The standard invocation is:

```
./spine_bash_script.sh <prior_release_dir> <new_staging_dir> \
    <ccew_current.csv> <oscr_current.csv> <ccni_current.csv>
```

`<prior_release_dir>` holds the prior published supplementary and matches
CSVs (used by steps 9–10). The final three arguments are the explicitly
selected current charity-register snapshots for the population
source-alignment gate; when given these paths the script runs both release
validations automatically at the end of the build. The steps below explain
what each stage does and what can go wrong.

Since v1.4 the script runs everything after linking (steps 6–10 below, the
new publish filter and the two release checks) as one command,
`python cli.py post-build`, and a second script,
`rebuild_from_preprocessed.sh`, rebuilds from the prepared register files
without repeating steps 1–3 (§7.6–7.7). The step descriptions below still
hold: the individual commands exist and give the same result.

## 2. Environment

- Python **3.11** (python.org installer on Windows; `pyenv` targets in the
  Makefile are Unix-only).
- Create a virtual environment and install the pinned requirements:
  `requirements.txt` (core build) and `test-requirements.txt` (adds the test
  tooling). The old visualisation notebook and its optional requirements
  file live in `archive/visualise/` and are not part of the build:

  ```
  python -m venv .tso
  .tso\Scripts\python.exe -m pip install -r requirements.txt -r test-requirements.txt
  ```

- Activation is optional: call the environment's interpreter directly, e.g.
  `.tso/Scripts/python.exe cli.py validate-release <dir>`. This is what
  `spine_bash_script.sh` does by default (it uses `.tso/Scripts/python.exe`
  when present; set `PYTHON_BIN` to override), and it guarantees Windows
  operators are on the intended interpreter without shell activation.
- Run the test suite before a build: `.tso/Scripts/python.exe -m pytest`
  from the repo root. All tests should pass; investigate any failure before
  proceeding.
- On Windows, run `spine_bash_script.sh` under **Git Bash** (it uses bash
  redirection). PowerShell will not run it unmodified.
- The script is **fail-fast** (`set -Eeuo pipefail`): any failing step stops
  the build and leaves the partial staging directory in place for
  diagnosis. Do not release from a directory whose build did not print
  `SUCCESS`.
- On Windows, set `PYTHONUTF8=1` (e.g. `export PYTHONUTF8=1` in Git Bash)
  before running any build step. Parts of the pipeline write intermediate
  files as UTF-8 but read them back with the system default encoding, which
  on Windows is cp1252 — without UTF-8 mode, `process-source` fails with a
  `UnicodeDecodeError` on the first non-cp1252 character. The build script
  exports this automatically.
- The build script defaults `PYTHONHASHSEED=0` (override by exporting a
  different value, e.g. for cross-seed QA). This is defence in depth only:
  outputs are deterministic by construction and were verified byte-identical
  across seeds 0 and 1 (see §5).
- The script takes an atomic lock — the directory
  `../raw_data/.tscs-spine-build.lock` — before touching the shared raw-data
  folder, so two builds cannot preprocess it concurrently. **Stale-lock
  recovery:** if a build crashed and the lock remains, first verify no build
  or preprocess process is still running, then remove the empty lock
  directory and retry.

## 3. Step 0 — acquire the raw data

This is the least automated stage and the most common source of failure.
The snapshot date ("iteration") of every downloaded file is parsed **from
its filename**, so files must be named exactly as shown. Get a pattern
wrong and the file is silently skipped or its details lose the recency
contest.

### 3.1 Files that must be PRESERVED (or reconstructed)

**The design principle behind this section.** Every build REGENERATES the
current facts from raw register data, but some history is unrepeatable —
it came from snapshot files that no longer exist and records the registers
no longer publish. That history enters a build in exactly two ways: (a) as
reconstructed input files, rebuilt once from the most recent published
release and then kept permanently alongside fresh downloads (§3.1.1–§3.1.3
— data goes in through the front door and flows through the normal
matching rules), and (b) for historical name/address variants only, as the
seed-supplementary union with the previous release (§4 step 9 — output
rows carried forward directly, because a raw snapshot row can only hold
one name and one address). Anything in category (a) or (b) has "the
previous published release" as its effective provenance; the values
themselves are whatever v1.0 recorded, unaltered.

These inputs are irreplaceable or curated:

| File | Role | If lost |
|---|---|---|
| `../raw_data/ccew/ccew_spine_public.csv` | Historical CCEW base (2001–2023), built once by `archive/ccew_publicspine_prep.do` from private snapshots | Reconstruct from the published Spine — see §3.1.1 |
| `../raw_data/oscr/oscr_spine_public.csv` | Historical OSCR base (2012–2023), from `archive/oscr_publicspine_prep.do` | Reconstruct from the published Spine — see §3.1.1 |
| `../raw_data/ccni/ccni_spine.csv` | Historical CCNI base (April 2023), from `archive/ccni_spine_prep.do` | Reconstruct from the published Spine — see §3.1.1 |
| `../raw_data/CompaniesHouse/ch_adv_scrape.csv` | One-off 2022 advanced-search API scrape (github.com/uk-third-sector-database/ch_adv_scraper); the only source for companies dissolved before the bulk downloads began | Reconstruct from the published Spine — see §3.1.2 |
| `../raw_data/FTC_data/dkane_relationships_sameas.csv` | Find that Charity "same-as" lookup; supplies the majority of cross-register links and the charity-merger logic | Can be re-derived from David Kane's public Find that Charity data (findthatcharity.uk; drkane on GitHub — includes CCEW Register of Mergers). Document the derivation when refreshed |
| `co_ops/coops_bootstrap_2026_01.csv`, `SocialHousingEngland/registered_providers_bootstrap_Jan2026.csv`, `ScotHousingReg/social_landlords_bootstrap.to_Jan2026.csv`, `CareInspectScot/MDSF_data_bootstrap.Jan2026.csv` (all under `../raw_data/`) | Reconstructed lost-register history: organisations that left the co-op / housing / care registers before the July 2026 fresh downloads (their historical snapshots were lost); sole input source for 281 spine organisations and ~4,800 match-pair endpoints | Reconstruct from the published Spine — see §3.1.3 |

The build now **stops with an error** if the FTC or OSCR linkage files are
missing (pass `--allow-missing-linkage` to `build-spine` only if you
deliberately want a spine without them).

#### 3.1.1 Reconstructing the three charity base files from a published release

The original Stata-built base files were lost in 2026 and cannot be rebuilt
from public register downloads. The **standard way to seed them** is now to
reconstruct them from the most recent published Spine release, whose
spine + supplementary + matches files together carry almost all of the base
files' content. Future builds then equal "published Spine (as the carrier
of the 2001–2023 history) + fresh register downloads". From the repo root:

```
python cli.py bootstrap-base-files \
    <extracted>/TSCS_spine.spine.csv \
    <extracted>/TSCS_spine.supplementary.csv \
    <extracted>/TSCS_spine.matches.csv \
    -o ../raw_data
```

`<extracted>` is the unzipped published release (v1.0 = `tcss-spine-Mar2026.zip`).
`--as-of mm/yyyy` states the currency of the release's details (default
`01/2026`, correct for v1.0 which is the January 2026 build); change it if
reconstructing from a later release. Run this ONCE, then run
`process-charity-source` and the rest of the build as normal.

Validated against v1.0 (July 2026): 100.0000% of published organisations
are reproduced on all three registers, plus the organisations that were
merged into another during the original linkage (5,364 CCEW, 1,421 OSCR)
are recovered so the next build re-merges them identically; every date
difference falls into designed categories (regulator-own registration
dates preferred over a matched company's incorporation date; removals the
published spine suppressed are recovered). Full numbers and the
reconstruction rules are in the `spine/bootstrap_base_files.py` docstring.

**Permanently lost in reconstruction** (all filled with neutral values the
pipeline treats as "no special handling"):

- CCEW: the `cqc_reg` flag ("should also be CQC-registered"); the
  per-snapshot origin years of historical name/address/date variants; the
  linked-charity substructure (which `-1`/`-2` sub-charity a historical
  name belonged to — flattened to name variants of the parent charity).
- OSCR: the `name_origin` provenance text of historical names ("Known As",
  "Former Name", …); the `localauthority` column and the split address
  lines (the consolidated address string is carried instead); 2012-register
  linkage rows whose counterpart never entered the published spine.
- CCNI: name/address variants of organisations already removed in the
  published release (472 organisations — kept out so an arbitrary variant
  cannot become the primary name; their removal *dates* are kept, and the
  variants remain available in the published v1.0 supplementary file);
  company numbers where the published matches carry no link.

One behaviour to expect: until the first fresh CCNI download is added,
which of a CCNI organisation's recorded names becomes primary is arbitrary
(the CCNI step stamps all base rows with one shared snapshot date). It
resolves at the first `charitydetails_*` download, which any real build
includes.

#### 3.1.2 Reconstructing the 2022 Companies House scrape from a published release

The 2022 advanced-search scrape file is the pipeline's only source for
companies dissolved before the monthly bulk downloads began; without any
`ch_adv_scrape*.csv` present, a from-raw rebuild **silently drops those
companies**. If the original file is unavailable, reconstruct it from the
published release (same principle as §3.1.1). From the repo root:

```
python cli.py bootstrap-ch-scrape \
    <extracted>/TSCS_spine.spine.csv \
    <extracted>/TSCS_spine.supplementary.csv \
    <extracted>/TSCS_spine.matches.csv \
    <extracted>/TSCS_spine.SIC_codes.csv \
    -o ../raw_data
```

This writes `../raw_data/CompaniesHouse/ch_adv_scrape_bootstrap.csv` in the
2022 scraper's exact column layout. The filename deliberately carries no
date: `preprocess-CH` stamps dateless `ch_adv_scrape` files with the
historical iteration `2022`, so every fresh bulk download or API refresh
wins the recency contest against these rows. Run it ONCE, then
`preprocess-CH` as normal. (If the original 2022 file surfaces from backup,
prefer it and delete the bootstrap file.)

Validated against v1.0 (July 2026): all 425,797 GB-COH organisations are
reproduced (325,169 with their own spine row + 100,628 that were merged
into another organisation during linkage), with 100% identical names,
cities and postcodes and every date difference in a designed category
(the company's own displaced incorporation/dissolution dates recovered
from the supplementary file: 73 + 207 companies); CIC flags are exact
(72,881, plus 63 inherited by absorbed companies). Reconstruction rules
and permanent losses (company_type detail beyond the CIC flag — unused by
the pipeline; name/address history; SIC codes recorded as "None Supplied")
are in the `spine/bootstrap_ch_scrape.py` docstring.

#### 3.1.3 Reconstructing the lost co-op / housing / care register history

The historical snapshots of four registers — Co-operatives UK, Social
Housing England, the Scottish Housing Regulator and Care Inspectorate
Scotland — were lost, and their fresh downloads list **current members
only**. Without reconstruction, a from-raw rebuild silently drops every
organisation that left those registers (July 2026 trial: 281 spine
organisations gone entirely, plus ~4,800 match pairs whose deregistered
co-op / closed care-service endpoint never entered the inputs). From the
repo root, **after** the fresh register downloads are in place (the step
computes "what is missing" against them):

```
python cli.py bootstrap-lost-registers \
    <extracted>/TSCS_spine.spine.csv \
    <extracted>/TSCS_spine.supplementary.csv \
    <extracted>/TSCS_spine.matches.csv \
    -o ../raw_data
```

This writes one historical snapshot per register (filenames in the §3.1
table), each in the register's exact raw-download column layout,
containing only the organisations present in the published release but
absent from the fresh downloads. The filenames carry the release currency
(January 2026), so `handler/preprocess.py` stamps the rows iteration
`01/2026` and any fresher download wins the recency contest. Run it ONCE,
then `handler/preprocess.py` and the build as normal; the step refuses to
overwrite its outputs. Keep the four files permanently — they are the
pipeline's only source for these organisations.

Key recovered values: the co-op FCA society number (what the
`companyid - coop mutual` rule fires on) is taken from the release's own
match rows — regulator-published data v1.0 preserved, so the re-fired
pairs are NOT bootstrap echoes and `suppress-echo-matches` (which only
targets `companyid - id_in_source` rows the prior release never published)
does not touch them. Reconstruction rules, absorber-fill logic and
permanent losses (no dates/addresses for Scottish Housing Regulator
records; no removal dates for Care Inspectorate Scotland; care pairs whose
service is still listed but under a revised provider name) are in the
`spine/bootstrap_lost_registers.py` docstring. Validation numbers: see the
2026-07-19 progress-log entry and
`docs/spine-docs/qa-rebuild-2026-07/validate_lostreg_restoration.py`.

### 3.2 Fresh downloads, per source

**Every source below is scripted**: `python -m acquire.<module> --outdir
../raw_data` downloads it and saves it under the exact expected filename
(module-per-source detail, API-key requirements and the July 2026
live-test record are in `acquire/README.md`). The table documents where
the data comes from and the filename contract the preprocess step parses
— useful as the manual fallback if a website changes and a module breaks.

| Source | Download from | Save as (exact pattern) | Notes |
|---|---|---|---|
| CCEW (Charity Commission E&W) | register-of-charities.charitycommission.gov.uk → full register download ("charity" table) | `../raw_data/ccew/ccew-publicextract.<monyyyy>.csv` e.g. `ccew-publicextract.feb2025.csv` | Download is JSON/txt; `acquire.ccew` converts to CSV (recreates the lost `reformat_ccew.ipynb` from the recipe preserved in `handler/preprocess_charity_regulators.py`) |
| OSCR (Scottish Charity Register) | oscr.org.uk charity register download (updated daily) | keep native names: `../raw_data/oscr/CharityExport-DD-Mon-YYYY.csv` and `CharityExport-Removed-DD-Mon-YYYY.csv` | Two files: current + removed |
| CCNI (NI) | `acquire.ccni` (supersedes `archive/ccni-scrape-2025-05-20.py`) | register → `../raw_data/ccni/<anything>charitydetails_YYYY_MM_DD.csv`; removals → `../raw_data/ccni/ni-removals-YYYY-MM-DD.csv` | The scraper also recovers removal dates (CCNI's own download omits them). Removals scrape is incremental across earlier `ni-removals-*` files — never seed a partial/test file as the first one. Fragile HTML scrape — verify output row counts against the CCNI website total |
| Companies House bulk | download.companieshouse.gov.uk/en_output.html | `../raw_data/CompaniesHouse/BasicCompanyDataAsOneFile-YYYY-MM-DD.csv` | Free monthly product; covers live companies only |
| Companies House API scrape | one-off 2022 output of github.com/uk-third-sector-database/ch_adv_scraper | `../raw_data/CompaniesHouse/ch_adv_scrape*.csv` | Covers companies dissolved before bulk downloads began. PRESERVE the 2022 output; if lost, reconstruct with `bootstrap-ch-scrape` (§3.1.2) |
| CQC (Care Quality Commission) | cqc.org.uk → "Using CQC data" → care directory | `../raw_data/CareQualityCommission/DD_MonthName_YYYY_<anything>.csv` e.g. `01_January_2023_directory.csv` | File has 4 preamble rows (handled). Matches only — CQC records never form spine rows |
| Care Inspectorate Scotland | careinspectorate.com → statistics → datastore (MDSF) | `../raw_data/CareInspectScot/MDSF_data_<year>.csv` or `<name>.<MonYYYY>.csv` | Matches only. Column names have varied across years; new variants need edits in `handler/preprocess.py` |
| Co-operatives UK | uk.coop/resources/open-data | `../raw_data/co_ops/<anything>_YYYY_MM.csv` | |
| Mutuals (FCA register) | mutuals.fca.org.uk export | `../raw_data/mutuals/<anything>-YYYY-MM.csv` or `<name>.MonYYYY.csv` | Code relies on the register's own header typo "Full Registation Number" — check it still exists after FCA portal changes |
| Social Housing England | gov.uk "Registered providers of social housing" (monthly) | `../raw_data/SocialHousingEngland/<anything>_YYYYMMDD.csv` or `_MonYYYY.csv` | Published as a spreadsheet; export the providers sheet to CSV. Only "Non-profit" designations are kept |
| Scottish Housing Regulator | housingregulator.gov.scot → statistical information (annual) | `../raw_data/ScotHousingReg/<anything>-YYYY.csv` or `<name>.to_MonYYYY.csv` | Source has no addresses or dates |

Keep every previously used download in place — the preprocess step
concatenates **all** files in each folder, and history (e.g. an
organisation's removal) is inferred across snapshots.

### 3.3 Assembling `../raw_data` from scratch, in order

The full scripted sequence for an empty `../raw_data` (new machine, or
rebuilding after loss). `<extracted>` is the unzipped published release;
`<env>` is a `.env` file carrying `COH_API_KEYS` and
`CQC_PRIMARY_KEY`/`CQC_SECONDARY_KEY`. Order matters only where stated.

1. **Seed the reconstructed historical inputs** (one-off; §3.1.1 and §3.1.2 —
   skip either if the original file is restored from backup instead):

   ```
   python cli.py bootstrap-base-files <extracted>/TSCS_spine.spine.csv \
       <extracted>/TSCS_spine.supplementary.csv \
       <extracted>/TSCS_spine.matches.csv -o ../raw_data
   python cli.py bootstrap-ch-scrape <extracted>/TSCS_spine.spine.csv \
       <extracted>/TSCS_spine.supplementary.csv \
       <extracted>/TSCS_spine.matches.csv \
       <extracted>/TSCS_spine.SIC_codes.csv -o ../raw_data
   ```

2. **Register downloads** (independent of each other; minutes each):
   `python -m acquire.<module> --outdir ../raw_data` for `ccew`, `oscr`,
   `ccni`, `co_ops`, `mutuals`, `care_inspectorate`, `ftc`,
   `social_housing_england`, `scot_housing_reg`. The first-ever `ccni` run
   scrapes every removed charity's page (~1,300 pages ≈ 45 min); later
   runs are incremental (seconds–minutes).

   Then, AFTER these downloads are in place (one-off; §3.1.3 — the step
   computes what is missing against the downloads on disk):

   ```
   python cli.py bootstrap-lost-registers <extracted>/TSCS_spine.spine.csv \
       <extracted>/TSCS_spine.supplementary.csv \
       <extracted>/TSCS_spine.matches.csv -o ../raw_data
   ```

3. **Companies House bulk** (~500 MB; `--verify-only` first if unsure):
   `python -m acquire.companies_house_bulk --outdir ../raw_data`

4. **Companies House dissolution refresh** — AFTER step 3; needs `<env>`
   and a spine file:

   ```
   python -m acquire.ch_dissolution_check \
       --spine <extracted>/TSCS_spine.spine.csv --env-file <env> --dry-run
   ```

   then without `--dry-run`. Writes
   `CompaniesHouse/ch_adv_scrape_api_refresh_<date>.csv` (July 2026 first
   run: 7,678 candidates ≈ 7 min with 12 keys).

5. **CQC full API fetch** (~64k providers ≈ 2 h; resumable within the
   calendar month): `python -m acquire.cqc_api --out
   ../raw_data/CareQualityCommission --env <env>`. Also restore any
   historical CQC care-directory snapshots you hold (filename pattern in
   §3.2) — they carry the CQC match history.

Steps 2, 3→4 and 5 have no dependencies on each other and can run in
parallel shells. First full assembly on this layout: July 2026 (all
steps verified live).

## 4. Steps 1–10 — the build

These are the commands in `spine_bash_script.sh`, in order (the script
numbers them 1/10 … 10/10 and then runs the two release validations of §5
automatically):

1. `python3 handler/preprocess.py`
   Stamps iterations and concatenates the six non-charity sources →
   `../raw_data/<Source>.all.csv` each.
2. `python3 cli.py preprocess-ch ../raw_data/CH.all.csv`
   Concatenates Companies House bulk + API-scrape files. **The argument is
   the OUTPUT path.**
3. `python3 cli.py process-charity-source ccni` (then `oscr`, then `ccew`)
   Combines each regulator's base file + downloads → `../raw_data/{ccni,oscr,ccew}.all.csv`.
   The OSCR step also writes `../raw_data/oscr.linkage.csv`, required later.

   **CCNI company numbers (new in v1.3).** The CCNI register download has
   always carried a `Company number` column, but the CCNI step used to throw
   it away, so the only Northern Irish company numbers ever to reach the
   builder were the 655 held in the 2024 seed file. They are now read from
   every download and written into `companyid` in the spine's Companies
   House format: the bare digits CCNI publishes (`652013`, `43374`, `306`)
   are zero-padded to six and prefixed `NI` → `NI652013`, `NI043374`,
   `NI000306`. Values that cannot be a company number are left blank rather
   than guessed at — anything that is not a plain run of digits, anything
   longer than six digits (CCNI holds a handful), and any single repeated
   digit, because `0` and `000000` are CCNI's way of saying “not a company”
   and `111111`/`999999`/`99999` are keyboard filler. Legacy R-prefixed
   Northern Irish numbers are knowingly out of scope.

   **Which number wins when a charity has several rows.** A charity normally
   appears in more than one CCNI file (the 2024 seed, later register
   downloads, the removals scrape). The step takes the FIRST non-blank
   company number across the charity's rows, and because the seed rows are
   read first this means “the seed number, unless the charity only ever had
   a downloaded one”. This is deliberately the opposite of the CCEW
   convention, which takes the LAST non-blank value: CCEW's later extracts
   are corrections, whereas CCNI's self-reported `Company number` field is
   the weaker source. Of the five charities where a seed number and a
   downloaded number both exist, two of the downloaded numbers are wrong
   (charity 107318 reports `999999` against seed NI661353; charity 107859
   reports `64999`, a truncation of seed NI649994).

   **Known-bad declarations.** `CCNI_KNOWN_BAD_COMPANY_NUMBERS` in
   `handler/preprocess_charity_regulators.py` suppresses two specific
   declarations that name a real but different company. Both were checked
   against Companies House and the CCNI register on 17 September 2026:

   | Charity | Declared | Why it is wrong |
   |---|---|---|
   | 108557 Healthy Living Centres Alliance Ltd | `NI653679` | That number is TAUGHMONAGH WORKS C.I.C. The charity's own company is NI653799, at the charity's own CCNI address, and four CCNI trustees are its directors — the digits are transposed |
   | 108948 Pomeroy Development Projects Ltd | `NI056404` | That number is MEDICINE WHEEL PRODUCTIONS (IRELAND) LIMITED of Derry, dissolved 2013. The charity's own company is NI056101, and all four CCNI trustees are its directors |

   The suppression is value-specific, so if CCNI corrects the field in a
   later download the corrected number passes straight through and no code
   change is needed. Do **not** “fix” these from Find that Charity: FTC has
   inherited both errors from CCNI and so is not independent evidence. With
   the number suppressed, each charity reaches its real company through the
   exact-name rule in step 5 instead. The step prints
   `CCNI known-bad company number suppressed for charity <number>: <value>`
   once per charity per download file that repeats the bad value, so expect
   several such lines in a build log — one per file, not one per charity.
4. Ten `python3 cli.py process-source <Handler> <in> <out>` calls →
   per-source `*.spine.csv` + `*.supplementary.csv` in `../public_spine_data/`.
5. `python3 cli.py build-spine <ten .spine.csv files> -o ../public_spine_data/TSCS_spine`
   The record linkage. **The file order is part of the method** (earlier
   sources take precedence, and most match rules only link a later record
   to an earlier one): ccew, oscr, ccni, mutuals, CH, co-ops, Scottish
   Housing Regulator, Social Housing England, Care Inspectorate Scotland,
   CQC. Console output (including per-organisation warnings) goes to
   `build_spine.out` — read it after every build.

   **Match rules changed in v1.3.** Two additions and one narrowing; the rest
   of the rule set is unchanged.

   - **`name - ni charity`** links a Northern Irish company (a Companies
     House record whose number begins `NI`) to the CCNI charity of the same
     normalised name, joined from the Companies House side as
     `name - housing` is. CCNI records a company number for only about a
     fifth of its register, so for the rest a shared name is the only
     evidence available — and a shared name on its own is weak. The rule
     therefore fires only when the name picks out exactly ONE organisation on
     each side: exactly one stored organisation holds that name for CCNI
     (either in its own right, or because it absorbed a CCNI charity earlier
     through an `ftc`/`oscr` link), and the incoming record is the only
     NI-prefixed Companies House record carrying it. The second test cannot
     be read off the name index — the incoming record is not stored yet — so
     `merge()` first counts NI-prefixed Companies House records per
     normalised name across the incoming batch and passes that census in.
     The census covers ONE call of `merge()`, i.e. one input file, so it
     assumes Companies House arrives as a single `CH.all.csv`, which is how
     `spine_bash_script.sh` loads it. **Do not split Companies House across
     several input files** — a second NI company on the same name would
     escape the guard. The charity is the surviving organisation (CCNI
     outranks Companies House in the load order) and the company's own name
     and address are kept in the supplementary file.

   - **`merge via bridge`** is not a match rule — no rule can produce it —
     but a record that two spine organisations were folded into one. When a
     single incoming record matched two stored organisations, the build used
     to let one absorb the record and leave the other holding a blank-uid
     association row, even where the incoming record was proof that the two
     stored organisations are the same body. It now folds them together, but
     only when every one of these holds:

     1. the record resolves to exactly two distinct stored organisations;
     2. those two come from different registers;
     3. neither link is the association-only `companyid - companyid`;
     4. both are still live spine organisations, so merges can never chain;
     5. the evidence clears the policy in `bridge_evidence_is_strong_enough()`
        — the two share a normalised name, or share it once THE / LTD /
        LIMITED and punctuation are set aside, or each is linked to the
        bridging record by an identifier rule with at least one of those
        links declared by a register about itself (`ftc`, `oscr`,
        `companyid - id_in_source`, `companyid - coop mutual`).

     The last condition is what keeps related-but-distinct bodies apart: a
     CQC provider's return often cites both a charity number and the company
     number of that charity's trustee company or trading subsidiary, which is
     good evidence of a relationship but not of identity. The organisation
     from the register loaded EARLIER survives (the file order of this step
     is the precedence order); the other leaves the spine, becomes an
     absorbed record of the survivor carrying the fixed match type
     `merge via bridge`, and hands over its supplementary rows and its own
     match rows.

     Every merge prints one line to `build_spine.out`:

     ```
     Bridge merge: <loser uid> -> <survivor uid> via <bridge uid> (<match types>)
     ```

     **Read these after every build.** They are the complete list of
     organisations that left the spine by merging, and each one should be
     defensible on its own evidence. `spine/compare_releases.py` (§5) collects
     them with organisation names attached, which is the easier read.

     Because a merged-away uid is no longer a spine row, the two uid-keyed
     linkage tables (the Find that Charity same-as table and the historic
     OSCR linkage) are looked up through an alias map: a link naming the
     merged-away organisation now resolves to its survivor instead of
     silently matching nothing.

   - **`companyid - coop mutual` narrowed.** A co-operative's registered
     number identifies a Companies House company or a Mutuals Public Register
     society — never a charity. The rule used to link EVERY organisation the
     number index returned as soon as one of them qualified, which let a
     Scottish charity number collide with an identically formatted Scottish
     company number: the co-op GB-COOP-R009306 linked both CITY CABS
     (EDINBURGH) LIMITED (GB-COH-SC033518) and the unrelated OSCR charity
     2nd Inchinnan Brownie Unit (GB-SC-SC033518). In v1.2 that surfaced as a
     harmless blank-uid row — it is published as an example match row in the
     guidance — but it is exactly the kind of evidence a bridge merge would
     act on. Only organisations that actually hold the number on a qualifying
     Companies House or Mutuals record are matched now.

   **Removal dates for FCA societies (v1.3.1, commit `0ba034e`).** Not a
   match rule but a rule for the removal date, added in v1.3.1. An
   organisation is normally shown as removed only when every record
   combined into it is removed. For a society that rule misfired: its
   Companies House society-number record (`IP`, `RS`, `SP`, `SR`, `NP`,
   `NR`, `NO`) is never dissolved by Companies House, and Co-operatives UK
   rarely records an ending, so 1,525 societies the FCA had deregistered
   were still shown as active in v1.3 (defect note:
   `NOTE-2026-09-22-society-removal-dates-suppressed.md`). Now, when the
   lead record is an FCA Mutuals Public Register society with a
   deregistration date, linked records that still look live do not keep it
   active. One exception: a link to an ordinary Companies House company
   does keep it active, because that usually means the society converted
   into a company (owner decisions, 22–23 September 2026). In the v1.3.1
   rebuild 1,510 societies gained a removal date and 15 were held active by
   an ordinary company; nothing but `removeddate` changed. The
   source-alignment check treats the Companies House society-number records
   inside such a society as answered by the FCA (856 records), in the same
   way that `CE` records are answered by the Charity Commission.

   **Match rules changed in v1.4.** Rules R1–R10 and five new match types:
   see §7.2.

   **Match rules changed in v1.3.2.** One addition and three adjustments
   that go with it; the rest of the rule set is unchanged. Defect note:
   `enhancements/mpr-coh-merge-issue-2026-10-19.md`; QA record:
   `docs/spine-docs/qa-rebuild-2026-10/spine-v1.3.2-society-numbers-2026-10-19.md`
   in the cso-spine project.

   - **`society number - companies house`** links a Companies House
     registered-society record to the Mutuals Public Register (FCA) society
     with the same society number. Until v1.3.2 no rule compared society
     numbers — both handlers keep the number in `id_in_source` and leave
     `companyid` blank — so the pair was linked only when the Find that
     Charity same-as table happened to list it, and in v1.3.1 several hundred
     societies were held as two spine organisations. Three Companies House
     number forms qualify (`fca_number_from_ch_number()`):

     | Companies House form | FCA number | Example |
     |---|---|---|
     | `IP` + digits + `R` | digits, leading zeros dropped, + `R` | `IP27793R` → `27793R`; `IP09904R` → `9904R` |
     | `IP` + six digits | digits, leading zeros dropped, + `R` | `IP032442` → `32442R` |
     | `RS` + digits | digits, leading zeros dropped, no `R` | `RS009808` → `9808` |

     Number 0 is excluded (`IP000000` is an FCA test society). Other society
     prefixes (`SP`, `NP`, `SR`, `NR`, `NO`) and other shapes are not used,
     because only these three forms map one-to-one. The link rests on the
     number alone (owner decision): names are not compared, since most
     name differences between the two records are typos or renames of the
     same society. The FCA society survives (Mutuals loads before Companies
     House) and the Companies House record's name and address go to the
     supplementary file. A society already folded into a charity is reached
     through that charity, but only an organisation that holds the Mutuals
     record itself is matched (a bare `9808` can be another register's
     number). The rule only fills gaps, and stays silent in two cases:

     1. **The record's own same-as links already name a `GB-MPR` uid.**
        Older `RS` numbers often correspond to `nnnnR` on the FCA side
        (`RS009788` is FCA `9788R`), which the same-as table knows and the
        number form cannot; without this guard the number could pick an
        unrelated society `9788`.
     2. **A real Companies House register date is later than the FCA
        society's removal date.** Society numbers are reused: `IP02805R`,
        registered 1994, is not FCA `2805R`, removed 1985. Placeholder dates
        (below) do not count as real here.

     The type is treated as register-declared identifier evidence for the
     bridge-merge policy, like `companyid - coop mutual`, and sits beside it
     in `MATCHTYPE_ORDER`.

   - **Linkage-table redirect, limited to this rule.** A Companies House
     society record absorbed by the new rule never becomes a spine row, so a
     Find that Charity or OSCR linkage row that names it is now resolved to
     the organisation holding it (`MainOrgList.absorbed_uid_holders`, beside
     the bridge-merge alias map). The redirect deliberately covers records
     absorbed by this rule only. A candidate build that redirected links to
     *every* absorbed record produced 172 unrelated consolidations (some from
     errors in the same-as data) and split 5 organisations, because the
     redirected links added candidates that `charityno - cqc` cannot see and
     that stop a bridge merge (which needs exactly two). The broad redirect
     is deferred to the next main release.

   - **`name - housing` ignores names borrowed through the new rule.** For
     both housing registers, a name carried only by a record joined by
     `society number - companies house` does not make an organisation a
     candidate. Case: FCA 7826 GGHTHP Limited holds Companies House
     `RS007826` TORUS62 LIMITED (7826 transferred to Torus62 Limited, FCA
     7973, in 2019); on that borrowed name the housing record Torus62 became
     a third candidate and cancelled the bridge merge of charity 1158510 with
     FCA 7973. Names from records joined by any other rule still count: they
     are good evidence of a rename or a Ltd/Limited variant, and a candidate
     build that ignored all borrowed names split Clyde Valley, Dunedin Canmore
     and Coin Street. Whether borrowed names should count in general is
     deferred to the next main release.

   - **Placeholder register dates never beat a real date.** Companies House
     gives its registered-society records dummy incorporation dates —
     `01/01/1981` on 27% of them (against 1 of 427,625 ordinary companies)
     and `01/01/1900` — and their FCA twins are almost all registered
     earlier. When the earliest register date across an organisation's
     records is taken, these two dates on a Companies House society-number
     record are used only if no real date exists
     (`CH_SOCIETY_PLACEHOLDER_REGISTER_DATES`). Ordinary companies carrying
     the same dates are unaffected. In v1.3.2 this corrected 1,493 register
     dates; FCA society rows dated `01/01/1900` fell from 1,298 to 0.

   **Keep the two match-type lists in step.** `MATCHTYPE_ORDER` in
   `spine/build_public_spine.py` (which sets rule precedence) and
   `MATCH_TYPES` in `spine/release.py` (the values release validation will
   accept) are maintained by hand in two modules. A type added to one and not
   the other either loses its precedence or fails validation at the end of
   the build. `spine/test_release.py` now asserts that the two lists hold
   exactly the same names, so the drift cannot go unnoticed — but a new
   match type still has to be added to both by hand.
6. `python3 cli.py check-spine <same ten files> -o ../public_spine_data/TSCS_spine`
   Verifies every input organisation reached the spine, supplementary or
   matches output.
7. `python3 cli.py build-sic-codes-list ../raw_data/CH.all.csv ../public_spine_data/TSCS_spine.matches.csv ../public_spine_data/TSCS_spine.SIC_codes.csv`
   SIC (industry) codes for spine organisations, via their Companies House
   links. Must use the matches file just built (an earlier version of the
   script read a stale file here).
8. `python3 cli.py add-cso-type ../public_spine_data/TSCS_spine.spine.csv ../public_spine_data/TSCS_spine.SIC_codes.csv`
   Appends the `cso_type` and `cso_subtype` classification columns
   (rewrites the spine CSV in place). Historically this ran outside the
   repo; it is now step 8 of the standard build.
9. `python3 cli.py seed-supplementary ../public_spine_data/TSCS_spine.supplementary.csv ../public_spine_data/TSCS_spine.spine.csv ../public_spine_data/TSCS_spine.matches.csv <prior_release>/TSCS_spine.supplementary.csv`
   Unions the prior published release's supplementary rows into the fresh
   build, so historical name/address variants that only survive in the
   published release (they came from register snapshots that can no longer
   be re-downloaded) are never lost by a from-raw rebuild. Only rows whose
   uid is represented in the new release (spine or matches) are carried;
   rows the build already produced are skipped. The pre-seed file is kept
   as `TSCS_spine.supplementary.preseed.csv` and the step refuses to run
   twice. On the July 2026 trial rebuild this restored 393,833 of v1.0's
   872,084 rows (697,656 built + 393,833 seeded = 1,091,489; only 8,581
   v1.0 rows — organisations no longer representable — were not carried).
   The final accepted July 2026 build, after the lost-register restoration
   of §3.1.3 and the association-matching correction, produced 1,108,256
   seeded supplementary rows; the v1.2 rebuild of 20 July (housing–mutuals
   matching fix) produced 1,108,831.
   v1.3 (17 September 2026): 705,270 built rows plus 407,348 rows seeded
   from the prior release gave 1,112,618 supplementary rows (of v1.0's
   872,084 prior rows, 463,220 were already present in the fresh build and
   1,516 belong to organisations no longer represented in the release).
   v1.3.2 (19 October 2026): 704,444 built plus 410,121 seeded gave
   1,114,565.
10. `python3 cli.py suppress-echo-matches ../public_spine_data/TSCS_spine.matches.csv <prior_release>/TSCS_spine.matches.csv`
    Removes bootstrap-echo `companyid - id_in_source` rows from the fresh
    matches file. Because `bootstrap-base-files` back-fills CCEW/CCNI
    company numbers from the prior release's own links (CCEW's extracts do
    not publish them), every rebuild re-fires the company-number rule on
    those planted numbers and re-emits the prior release's ftc links as if
    they were independent identifier evidence. This step drops a
    `companyid - id_in_source` row only when the prior release did not
    publish that row itself, the prior release already linked the pair
    another way, and the pair keeps other evidence in the fresh file — so
    no pair is ever disconnected and the uid universe is unchanged (order
    relative to step 9 does not matter). The input is kept as
    `TSCS_spine.matches.preecho.csv`, the removed rows as
    `TSCS_spine.matches.suppressed-echo.csv`, and the step refuses to run
    twice. On the final accepted July 2026 build this removed exactly
    40,467 rows, partitioning the 176,261-row pre-echo file into 135,794
    kept rows plus the suppressed set; the v1.2 rebuild of 20 July removed
    the same 40,467 rows from its 177,045-row pre-echo file, keeping
    136,578. (Earlier notes quoting 40,427 / 131,699 or 40,428 / 135,682
    describe superseded artifacts.) The v1.3 rebuild of 17 September removed
    41,122 rows from its 180,984-row pre-echo file, keeping 139,862; the
    v1.3.2 rebuild of 19 October removed 41,122 of 181,843, keeping 140,721.

## 5. Validating a build before release

Every release must pass **three gates**. The build script runs the second
and third automatically at the end of a run; each can also be run by hand.

1. **Input-UID representation** (`check-spine`, step 6): every UID in the
   ten source sub-spines must be present in the spine, supplementary or
   matches output.
2. **Four-file internal validation** (`python cli.py validate-release
   <staging_dir>`): file names, exact schemas, logical row counts, UID and
   date formats, match referential integrity, SIC structure and duplicate
   checks, with SHA-256 hashes printed for the four CSVs. The script saves
   this as `release-validation.txt` in the staging directory.
3. **Population source alignment** (`python -m spine.source_alignment`;
   the build script passes the arguments): the spine's current populations
   are reconciled against the explicitly selected current CCEW, OSCR and
   CCNI snapshots and the Companies House data. The gate requires **zero
   unresolved and zero falsely-removed current source records**. Saved as
   `source-alignment.txt`.

   For Companies House, the current population is defined as the records
   seen in the newest monthly bulk snapshot **or a later dated refresh**
   (July 2026: 219,364 UIDs). Records seen only in the historical
   2000/2022 bootstrap files are *not* proof of current active status —
   a blank removal field there means "historically unknown" — and the
   status of CE-prefix CIO records is deferred to CCEW, whose data is
   newer and authoritative for them.

   Context for this gate: the corrected legacy (pre-July-2026) baseline
   showed **6,220 active source UIDs falsely marked removed across 5,556
   unique spine parents** (CCEW 5,197 UIDs / 5,194 parents; OSCR 107/105;
   CCNI 0/0; Companies House 916/916). The July 2026 rebuild reduced all
   of these to zero. Do not quote the older figures (6,912 / 6,212, and
   Companies House 1,608/1,605) in release documentation — they predate
   the corrected gate.

Additional checks:

- `build_spine.out`: scan for ERROR lines (removal-date inconsistencies,
  organisations that failed consolidation).
- Row counts and distributions: compare spine rows, supplementary rows,
  match counts by `match_type`, and spine counts by `source_register`
  against the most recent release (v1.0, March 2026: 770,923 spine rows;
  872,084 supplementary; 125,624 matches; 668,280 SIC rows. v1.1,
  July 2026: 783,606 spine rows, of which 386,122 active; 1,108,256
  supplementary; 135,794 matches; 474,843 SIC rows. v1.2, July 2026:
  782,995 spine rows, of which 385,515 active; 1,108,831
  supplementary; 136,578 matches; 474,843 SIC rows; full tables in the
  guidance. Spine rows / active / supplementary / matches / SIC rows for
  v1.3, September 2026: 781,176 / 384,096 / 1,112,618 / 139,862 /
  474,842; v1.3.1, September 2026: 781,176 / 382,586 / 1,112,294 /
  139,862 / 474,842; v1.3.2, October 2026 (current once published, under
  the same download filename): 780,314 / 381,727 / 1,114,565 / 140,721 /
  474,842; v1.4, December 2026: 716,228 /
  330,149 / 1,094,501 /
  143,148 / 411,010 — the large fall in
  spine and SIC rows is the publish filter, §7.4). Large unexplained swings
  in any cell mean stop and investigate.
- uid conventions: every spine uid starts GB-CHC/GB-COH/GB-SC/GB-MPR/
  GB-NIC/GB-COOP/GB-SHPE/GB-SHR; GB-CIS and GB-CQC appear only in matches.
- Update the guidance page (schema, counts, changelog, download-date
  coverage) for every release, re-render the guidance PDF from the updated
  HTML, and visually check the rendered pages before packaging.
  `release_info.tex` is a deprecated historical record, not a second
  hand-maintained source of current counts — point readers to the guidance
  changelog and the archived validation records instead.

### Delta adjudication against the prior release

The three gates say a build is internally sound; they do not say *what
changed*. Since v1.3 every candidate release is also adjudicated line by
line against the release it replaces:

```
python spine/compare_releases.py <prior_release_dir> <new_staging_dir> <out_dir>
```

Both directories must hold the four release CSVs. Nothing else is needed,
so the comparison is reproducible from published artefacts alone; the one
optional extra is the publish filter's log of withheld records (below). It writes
`delta-report.md` plus supporting CSVs into `<out_dir>`:

1. **Headline counts** — the four files, the active/removed split and
   distinct uids, prior against new with the differences.
2. **Spine uids removed** — every organisation in the prior spine and not in
   the new one, *and where it went*: whether it reappears as the junior side
   of a match row, under which match type, and which organisation absorbed
   it, broken down by uid prefix and by status
   (`spine-uids-removed.csv`). An organisation that leaves the spine without
   reappearing anywhere is the thing to chase.
3. **Spine uids added** — organisations new to the spine
   (`spine-uids-added.csv`), including those separated out of a prior
   over-merge.
4. **Match rows** — totals by `match_type` prior against new, rows added and
   removed by type (`match-rows-added.csv`, `match-rows-removed.csv`), the
   match types the release introduces, and a bridge-merge table giving both
   parties' names and the bridging record (`bridge-merges.csv`). This is the
   readable version of the `Bridge merge:` lines in `build_spine.out`.
5. **Field changes for surviving organisations** — name, normalised name,
   postcode, registration date, removal date, CIC flag and the two
   classification columns, with removal-date changes classified (revived:
   had a date, now blank; newly removed; date changed) and a sample of
   changed rows (`spine-field-changes.csv`).
6. **Supplementary** — rows added and removed by source register, and which
   organisations' variant records changed
   (`supplementary-rows-added.csv`, `supplementary-rows-removed.csv`,
   `supplementary-uids-changed.csv`).
7. **SIC codes** — organisations gaining or losing codes
   (`sic-uids-changed.csv`).
8. **Northern Ireland** — the section written for this release: what
   evidence stands behind each CCNI charity-to-company link, charities that
   absorbed more than one company, postcode agreement between a charity and
   the company folded into it, and CCNI charities that were removed in the
   prior spine but are active in the new one
   (`ni-charity-company-absorptions.csv`, `ni-charities-multi-company.csv`,
   `ni-charities-revived.csv`).

Two points changed in v1.4:

- **The "New match types introduced by this release" table is now
  correct.** In v1.3.2 it listed types that already existed and left out
  the genuinely new one, because it worked from a fixed list. It is now
  worked out from the two matches files themselves (commit `f35d0a2`).
- **Withheld records are no longer reported as LOST.** The publish filter
  (§7.4) deliberately leaves tens of thousands of companies out of the
  release, and none of them reappears in the matches file. If the new
  directory holds the filter's log — `internal/TSCS_spine.excluded.csv` in
  a packaged release, or `TSCS_spine.excluded.csv` in a build folder — the
  comparison reads it and gives those organisations the status "withheld
  by publish filter", with the reason in `spine-uids-removed.csv`. If the
  pre-filter matches file (`TSCS_spine.matches.prefilter.csv`) sits beside
  the log, an organisation that had been absorbed into a withheld record
  gets the same status, with "absorbed into withheld record <uid>" as its
  reason; without that file only withheld main records count. LOST is
  then reserved for departures that nothing explains, which is still the
  thing to chase. (The first v1.4 comparison, run before this change,
  showed 63,220 LOST; all were withheld records.) Without the log — every
  release before v1.4 — the comparison behaves as before.

Keep the report and its CSVs with the release record. The adjudication is
the evidence that every count movement was intended rather than merely
tolerated.

**Builds run from a frozen copy of the repo.** A full build takes hours, so
it is normal to copy the repo to `code/tso-build-snapshot-<tag>` and run the
build there, leaving the working repo free for further code edits. The copy
is the build's code of record — name it in the QA notes — and it is deleted
once the release is signed off. Never promote CSVs out of a snapshot whose
code does not match what was committed.

### Determinism (cross-seed acceptance completed 19 July 2026)

The pipeline's outputs are deterministic by construction: consolidation,
linkage tie-breaks, SIC extraction, supplementary seeding and echo
suppression all use explicit stable sort keys, so correctness does not
depend on the hash seed. Acceptance was completed on 19 July 2026: two
complete builds under `PYTHONHASHSEED=0` and `1` produced byte-identical
copies of all four release CSVs and all twenty per-source outputs, and the
full test suite (194 tests at the time; now 200) passed under each seed.
The tables below give the four canonical files' row counts and hashes for
each release; v1.4 (the last table) is the latest. The release current at
the time of that acceptance (v1.2, published 20 July 2026):

| File | Logical rows | SHA-256 |
|---|---:|---|
| `TSCS_spine.spine.csv` | 782,995 | `789cb4bd72b2020d0579b0efff8b8145251eae4d5ddea085db64234605422fe8` |
| `TSCS_spine.matches.csv` | 136,578 | `21a7f44205d6378ab2fe88890617beb364f0e435981b46c1c904358797188829` |
| `TSCS_spine.supplementary.csv` | 1,108,831 | `3ffcb7d7b4cb198c42b97238721fba28dc6299ebab909d79b6c702f0f660799a` |
| `TSCS_spine.SIC_codes.csv` | 474,843 | `2e6b5644900f3b05d4b91e538f4866f9fd218d2cc5b9dacba709d7c70e71feb6` |

Release lineage of these hashes: the v1.1 candidate signed on 19 July
2026 was corrected the same evening for an association-matching defect
(the RNIB/UCLH wrong cross-border match; see
`docs/spine-docs/rnib-wrong-match-investigation-2026-07-19.md`) and
published as v1.1 (spine `f5dc33ca…`, matches `4bd4e96b…`, supplementary
`39d1b01d…`, SIC `2e6b5644…`). On 20 July 2026 the `name - housing` rule
was extended to accept Mutuals Public Register counterparts and the
release was rebuilt from the matching step and republished as v1.2 under
the same download filename — spine, matches and supplementary changed;
the SIC file is byte-identical to v1.1. The v1.2 rebuild reused the
accepted preprocessing outputs and ran single-seed (the tweak changes
rule eligibility only, no ordering logic); gates and delta adjudication:
`docs/spine-docs/qa-rebuild-2026-07/housing-mutuals-rebuild-2026-07-20.md`.

The equivalent v1.3 table — four logical row counts and SHA-256 hashes:

| File | Logical rows | SHA-256 |
|---|---:|---|
| `TSCS_spine.spine.csv` | 781,176 | `1038502982df3dcf52c3cc8ac8767884c293102f862d8951d658e54fcf1abafd` |
| `TSCS_spine.matches.csv` | 139,862 | `f4720b41c5aebbd6e407adec310b460fbf9a8d95001341f60547178c693b192f` |
| `TSCS_spine.supplementary.csv` | 1,112,618 | `3ecc1e4e16f7fb0549be69b231097cd2217de11895ac30ea518562931233c757` |
| `TSCS_spine.SIC_codes.csv` | 474,842 | `7088679d373200a14858bddc9f7bd6fe0a1cd71fc8317d455f37c896f409e025` |

The v1.3.2 table (build `code/rebuild-v1.3.2c-2026-10-19/`, from
`release-validation.txt`; the SIC file is byte-identical to v1.3):

| File | Logical rows | SHA-256 |
|---|---:|---|
| `TSCS_spine.spine.csv` | 780,314 | `8f9046277a1796a027b62d4b577342aef267a9fa2c5c277f03b71d05a5bd15f6` |
| `TSCS_spine.matches.csv` | 140,721 | `e0bd37a7179db8f48e155e22f5020eb329f871981f64303b923051b1b22aef72` |
| `TSCS_spine.supplementary.csv` | 1,114,565 | `98241d503a6a49bb84a300a2e79aea125a0bc31a18ed2bf554b5a13465e33dab` |
| `TSCS_spine.SIC_codes.csv` | 474,842 | `7088679d373200a14858bddc9f7bd6fe0a1cd71fc8317d455f37c896f409e025` |

v1.3.2 was built under `PYTHONHASHSEED=0` and again under `1`; the four
release CSVs were byte-identical.

The v1.4 table (build `data/output/spine-v1.4-recovery/scratchpad/builds/v1.4-rc5/`, from
`release-validation.txt`; packaged on 4 December 2026 in
`data/output/release-v1.4-Dec2026/` — note: releases are now kept under
`data/output/`, not `code/`):

| File | Logical rows | SHA-256 |
|---|---:|---|
| `TSCS_spine.spine.csv` | 716,228 | `037756d359eb7911456ec3c097f261b5ddffbf398b4d5a8b1c53688cd23d0467` |
| `TSCS_spine.matches.csv` | 143,148 | `e4d623707195288141d92f6a79e03d1038280442b3f8813aacf73f55805bc11b` |
| `TSCS_spine.supplementary.csv` | 1,094,501 | `a14b296c5b07706ed04db5df2e499400c898e8cfb3f3b6ee7266689f41ce89af` |
| `TSCS_spine.SIC_codes.csv` | 411,010 | `79ddc6be70bcfe2912af045d279f637d91cf75dfd5d55f8d1626a86ea892c860` |

After promoting the four CSVs into `../public_spine_data/`, re-hash them
and compare against this table (or the signed hashes of whichever release
is current).

### Packaging

Package with the exact-whitelist command — never publish a build staging
directory (it contains per-source intermediates, `.preseed`/`.preecho`
backups and QA sidecars):

```
python cli.py prepare-release <staging_dir> \
    <path>/tcss-organisation-register-guidance.html \
    <path>/tcss-organisation-register-guidance.pdf \
    <path>/LICENCE.txt <new_package_dir>
```

New releases go in `data/output/release-<version>/` (for example
`data/output/release-v1.4-Dec2026/`), not under `code/`; use that as
`<new_package_dir>`.

It re-validates the four CSVs, checks that the guidance HTML carries the
release's headline counts, copies exactly the seven payload files into a
new directory (refusing to overwrite), and writes a deterministic
transport ZIP. Since v1.4 it also copies the unfiltered build files and
the list of withheld records into an `internal/` sub-folder of the package
directory, when they are present beside the release files; these are not
in the ZIP and must not be published (§7.4). Archive alongside the package: the release-validation and
source-alignment reports, the frozen raw-input hash list, and the QA
sign-off. (There is currently no machine-readable release manifest — do
not refer to one; those four artefacts are the release record.)

### Cleanup after sign-off

Delete run intermediates (per-source sub-spines, `.tmp` files,
`.preseed`/`.preecho` backups, sidecars, superseded trial builds) only
after the release is signed off and the four CSVs are promoted and
re-hashed. Always retain: the raw register snapshots, the reconstructed
historical inputs of §3.1 (irreplaceable), the prior published release,
the frozen input hash lists, the unit/regression tests and the QA records
— these are reproducibility controls, not disposable build debris.

## 6. Known caveats and open items (July 2026 review)

- **Release lineage**: the published v1.0 ("Mar 2026") is the January 2026
  build with classification columns appended. An improved February rebuild
  (revised removal-date handling; 769,850 rows) exists in
  `tso-spine-files.March2026.zip` but was never published. The next release
  should state which lineage it continues.
- The July 2026 correctness fixes (this branch) deliberately change
  outputs: dates are now compared chronologically rather than as text,
  addresses are no longer truncated at city names, same-name organisations
  are no longer over-merged, and previously inert cross-border/CQC match
  rules now fire. Expect small, explainable count differences from v1.0.
- **Charity mergers are folded into the transferee (found 15 Sept 2026,
  Decelerator endings audit)**. The Find that Charity same-as table
  includes links from the CCEW Register of Mergers as well as
  re-registrations, and `build_public_spine.py` treats every `ftc` link as
  "same organisation". Checked against the Register of Mergers (5,944
  transferor rows, Sept 2026 copy): 5,031 transferors have no spine row and
  no removal date, 459 keep their own row, 439 are absent (mostly
  subsidiaries). Two effects: (a) the transferor's removal (a genuine
  ending, typically CCEW reason "Amalgamated"/"Transfer of funds"/"Ceased to
  exist") disappears from the spine, so E&W removal counts are short by
  roughly 250-450 events a year 2010-2025; (b) the transferee inherits the
  transferor's `registerdate` (earliest-date rule) - 2,811 of 3,331
  transferees in v1.1 carry a registration date earlier than their own CCEW
  registration (e.g. GB-CHC-1113140 Cornwall Hospice Care, registered 2006,
  shows 13/02/1981 from absorbed GB-CHC-281746 Mount Edgcumbe Hospice,
  removed 2008). Re-registrations (charity-reregistrations.csv, 1,931 pairs)
  are correctly folded and should stay so. Suggested fix: load the Register
  of Mergers (drkane/charity-lookups `ccew-register-of-mergers.csv`) as an
  exclusion list so transferor-transferee pairs are emitted as a
  `successor` relationship in the matches file rather than merged, keeping
  the transferor as its own removed row. Until then, consumers needing
  endings should append Register of Mergers transferors to the spine and
  take transferee registration dates from the raw CCEW extract.
- CQC and Care Inspectorate Scotland contribute matches only, by design.
- The supplementary file's `id_in_source` column is empty by construction.
- `prepare_zip.sh` has been removed (October 2026). Release packaging is
  `python cli.py prepare-release` (see §5), which validates, copies the
  exact seven-file payload and writes the transport ZIP.
- The Makefile's `setup-pyenv`/`setup-venv` targets are Unix-only and
  broken; use §2 instead.
- **Name-only Northern Ireland links are weaker than identifier-confirmed
  ones (v1.3).** Where a CCNI charity and a Northern Irish company are
  linked by exact name alone, the two records agree on postcode about 52% of
  the time, against about 79% for pairs confirmed by a company number. Much
  of that gap is not error: a Companies House registered office is often the
  address of the charity's accountant or solicitor, while CCNI holds the
  charity's own address. Treat the name-only links as good but not certain,
  and use the `match_type` column to separate them.
- **Registration dates move earlier when a company is folded in.** The
  spine's `registerdate` is the earliest date across all linked source
  records, so a CCNI charity linked to an older company shows the company's
  incorporation date rather than its charity registration date. This is the
  designed rule (the same one behind the charity-merger effect above), but it
  became visible for Northern Ireland only in v1.3, when NI companies started
  linking in numbers.
- **Clyde Valley Housing Association is still two organisations** (OSCR
  SC037244 and Mutuals 2489RS). The bridge merge does not fire because the
  Scottish Housing Regulator record names it “… Ltd” while the other side
  says “… Limited”, and the name rules compare normalised names, which keep
  the difference. Follow-up: normalise Ltd/Limited in the pipeline's own name
  normalisation (`handler/base_definitions.py`), not only in the
  bridge-merge comparison form.
- **CCNI company numbers are self-reported.** Roughly 0.3% of the numbers
  CCNI publishes name a different company. Two verified cases are suppressed
  by name (§4 step 3); others may remain. Find that Charity has inherited at
  least those two errors from CCNI, so it cannot be used as an independent
  check.
- **Two CCNI charities are classified as CICs** — uHub Therapy Centre and
  RiChmusicNI both resolve to companies registered as Community Interest
  Companies, so `is_cic` is true and `cso_type` is CIC rather than Charity.
  That is what the registers say; it is unusual but not a pipeline error.

### Worked examples: links resting on the exact name alone (v1.3)

Of the 2,049 CCNI charity-to-company links in v1.3, 654 were already present in v1.2
through the Find That Charity same-as file; 1,395 are new, of which 392 rest on the
exact normalised name alone (no CCNI-declared company number, no Find That Charity
entry). Ten of the 392, drawn at random (seed 20260917) on 2026-09-17:

| Charity | Company | Charity address | Company registered office | Dates |
|---|---|---|---|---|
| Older People North West (GB-NIC-103825) | GB-COH-NI030134 | 3 Belvoir Park, Londonderry, BT48 8PQ | Malvern House, Chapel Road, Derry, BT47 2AM | both active; company since 1995 |
| Manna (Kells) Ltd (GB-NIC-100631) | GB-COH-NI621158 | 2 Fernisky Road, Kells, BT42 3JP | 2 Fernisky Road, Kells, BT42 3JP | company dissolved Oct 2019; charity removed Jul 2020 |
| Inter Estate Partnership (GB-NIC-105605) | GB-COH-NI066337 | 20 Oaktree Drive, Antrim, BT41 1DB | Unit 3 Parkhall Shopping Centre, Antrim, BT41 1AJ | company dissolved 2010; charity removed Apr 2026 |
| ME Support NI (GB-NIC-109910) | GB-COH-NI690761 | 61 Orchardville Avenue, Belfast, BT10 0JH | 61 Orchardville Avenue, Belfast, BT10 0JH | company dissolved Dec 2024; charity removed Nov 2025 |
| Killyrammer and District Community Association (GB-NIC-101613) | GB-COH-NI614900 | 16 Hillcrest Gardens, Ballymoney, BT53 8NB | 16 Hillcrest Gardens, Killyrammer, BT53 8NB | company dissolved 2018; charity active |
| Omagh Women's Area Network (GB-NIC-101290) | GB-COH-NI036070 | Community House, 2 Drumragh Avenue, Omagh, BT78 1DP | Community House, 2nd Floor, 2 Drumragh Avenue, BT78 1DP | company dissolved Jul 2017; charity removed Feb 2018 |
| Community Restorative Justice Ireland (GB-NIC-103318) | GB-COH-NI042773 | Forbairt Feirste Building, Belfast, BT12 6FB | Belfast, BT12 6BE | both active; company since 2002 |
| Apsley Hall Assembly (GB-NIC-101167) | GB-COH-NI724181 | 66 Magheralave Meadows, Lisburn, BT28 3NT | 48 Apsley Street, Belfast, BT7 1DU | both active; company since Nov 2024 |
| JCP Trust Limited (GB-NIC-100030) | GB-COH-NI031631 | Johnston Campbell Ltd, 8 Cromac Place, Belfast, BT7 2JB | 8 Cromac Place, Belfast, BT7 2JB | both ended 20 Jul 2021 |
| Belfast and County Down Miniature Railway Society Ltd (GB-NIC-100683) | GB-COH-NI025802 | 4 Steeple Green, Antrim, BT41 1BP | Century House, 40 Crescent Business Park, BT28 2GN | both active; company since 1991 |

Five share an address outright; dissolution dates line up closely in four cases and JCP
Trust ended on both registers the same day. Killyrammer's company was dissolved in 2018
while the charity remains registered: the link to the dissolved company is historically
correct. An earlier sample shown during the session mistakenly included pairs that also
carried a Find That Charity link (e.g. Drumcree Community Trust); those were already in
v1.2 and are not "new" links.

## 7. v1.4 (December 2026)

v1.4 is built from the same July 2026 register downloads as v1.2–v1.3.2.
Nothing new was downloaded; what changed is how records are combined, how
organisations are classified, which records are published, and how long a
build takes. Figures headed "final build" are from the fifth trial build
(`v1.4-rc5`, all ten rules on); the "release candidate 1" figures are from the first trial build
(`v1.4-rc1`, 3 December 2026) and are given only as a guide to size.

### 7.1 What changed and why

Three things prompted the release:

1. **Notes from projects that use the Spine**, each describing organisations
   held twice or combined wrongly. They are kept in this repository:
   `handoff-2026-09-29-cqc-providers-multiple-main-records.md`,
   `handoff-2026-11-28-salvation-army-trustee-company.md`,
   `NOTE-2026-11-12-numbered-shelf-companies-sic-94110.md`,
   `matches-identifiers-resolving-to-multiple-uids.md`,
   `enhancements/decelerator-signups-missing-postcodes-and-coop-duplicates-2026-10-21.md`
   and, one folder up,
   `../handoff-2026-12-03-homeless-oxfordshire-wrong-consolidation.md`.
2. **The owner's decision to stop publishing records that are not civil
   society organisations in any useful sense**: dormant companies, property
   (flat) management companies and batches of numbered shelf companies.
3. **Build time.** A rebuild from the prepared register files took about 29
   minutes; rules could not sensibly be tried one at a time at that speed.

Headline effect, v1.3.2 → v1.4: main records 780,314 →
716,228 (active 330,149, removed
386,079); match rows 140,721 → 143,148;
supplementary rows 1,114,565 → 1,094,501; SIC rows
474,842 → 411,010. Almost all of the fall in main records is
the publish filter of §7.4 (61,566 records withheld); the
linkage rules of §7.2 fold a further 2,543 records into
organisations that are still present (2,543 is the gross figure; the net
fall is 2,520, because 23 charities became main records in their own
right).

### 7.2 The linkage rules R1–R10

Each rule has a code and an on/off switch. The switches are defined in one
place, `spine/rule_switches.py`; every rule is on by default. To measure one
rule's effect, switch it off for a single run by setting the environment
variable `SPINE_DISABLE_RULES` (a setting read by the build when it starts)
to a comma-separated list of codes, e.g. `SPINE_DISABLE_RULES=R4` or
`SPINE_DISABLE_RULES=R6,R7`. The build log lists which rules were on.

| Rule | What it does | New match type | Records affected (final build) | Release candidate 1 |
|---|---|---|---:|---:|
| R1 | Charity merger chains: the final recipient is the main record | — | 8 merger chains whose main record moved to the final recipient, plus 41 companies that followed their charity there | — |
| R2 | Charity Commission register wins on company numbers | — | 86 company numbers removed from Charity Commission records (not match rows) | 86 |
| R3 | Find That Charity correction list | — | 2 | — |
| R4 | Blank main postcode filled from the record's own other addresses | — | 4,041 | 4,039 |
| R5 | Co-operatives UK record with the same name and postcode as one other record | `name - coop` | 18 | 18 |
| R6 | Trustee company folded into its charity | `name - trustee company` | 113 | 112 |
| R7 | Charity and company named together by a care provider, with supporting evidence | `charity and company numbers - cqc` | 12 | 13 |
| R8 | Community interest company that converted to a charitable incorporated organisation | `cic converted to cio` | 405 | 405 |
| R9 | Company number stated in the charity's own accounts | `companyid - accounts regex` | 1,853 | 1,853 |
| R10 | In a group of linked charities, an active charity is the main record | — | 15 groups (62 records) | not in rc1 |

In more detail:

- **R1 — merger chains.** The Find That Charity same-as table includes
  transfers recorded in the Charity Commission's Register of Mergers. Where
  charity A transferred into B and B later into C, the build used to be able
  to leave an intermediate or even a removed charity as the main record. The
  main record of a chain is now the **final recipient**. This is the fix for
  Homeless Oxfordshire (charity 297806), which had been absorbed into the
  removed Oxford Homeless Medical Fund (1093336) and so could not be found
  by name in the main file.
  *Follow-on under the same switch:* **a company that a bridge merge pairs
  with a transferring charity follows that charity into the final
  recipient.** Example: company 02647932 is paired with charity 1005208
  (a Crossroads carers' charity), which transferred into 1051649; the
  company now sits with 1051649 too. This was built and checked as
  release candidate 2 (40 fewer main records than candidate 1) and approved
  by the owner.
- **R2 — Charity Commission company numbers.** The company number a charity
  carries now comes from the July 2026 Charity Commission register where it
  gives one, in preference to the number in the reconstructed base file of
  §3.1.1 (which was back-filled from an earlier release's links and can
  carry numbers the Commission no longer publishes). This is the only rule applied when the register is read
  (`handler/ccew.py`, step 4) rather than at linking.
- **R3 — correction list.** `spine/corrections/ftc_link_corrections.csv`
  lists Find That Charity links known to be wrong, with the correction. The
  first entry is a pair of transposed charity numbers (802834 / 802384). Add
  a line to this file when a wrong link is confirmed; do not edit the
  downloaded table.
- **R4 — postcode fill.** A main record whose register address has no
  postcode takes one from the record's own supplementary address rows.
  Nothing is borrowed from another organisation. (Raised by the Decelerator
  study: eight sign-up charities could not be placed in a local authority.)
- **R5 — Co-operatives UK name rule.** A Co-operatives UK record with no
  link to anything is folded into a record on another register when the
  cleaned name and the postcode are identical, exactly one such record
  exists, and it is the only such co-op for that record. Pairs with the same
  name at a *different* postcode are left alone (see §8).
- **R6 — trustee company.** A company with TRUSTEE(S) in its name is folded
  into a charity when its name, less the words TRUSTEE / CORPORATE / COMPANY
  / CO / INCORPORATED / CORPORATION, is the charity's name (or that name
  less a closing TRUST / CHARITY / FUND / FOUNDATION), the two share a
  postcode, and the company pairs with exactly one charity in this way. The
  charity stays the main record. Prompted by The Salvation Army and its
  trustee company (00259322), under whose number large contracts are
  published.
- **R7 — charity and company named by a care provider.** A Care Quality
  Commission provider record gives both a charity number and a company
  number. The two are folded together only when something else supports it:
  a shared postcode, or the same name apart from THE / LTD / LIMITED; and
  only when the charity does not already hold a company. The charity stays
  the main record. Pairs without that support stay separate, because care
  providers often cite a related body (§8).
- **R8 — CIC converted to CIO.** A charitable incorporated organisation and
  a company that was a CIC (or that Companies House marks "converted /
  closed") are folded together when (a) the names agree and the CIO was
  registered on the day the company was removed, (b) the names agree and the
  two dates are within 31 days, or (c) the names differ but the dates are
  the same day, the postcode is shared and Companies House marks the company
  converted / closed. For (a) and (b) each side must have only one
  candidate. The CIO stays the main record.
- **R9 — company numbers found in accounts.** See §7.5. The company whose
  number the charity's accounts state is folded into the charity, exactly as
  if the regulator had published the number. Nothing is merged when the
  company is not in the build or already belongs to a different
  organisation; those pairs are only logged.
- **R10 — active charity first.** In a group of charities linked through
  Find That Charity (including Register of Mergers links), the main record
  is chosen in this order: a charity that is still registered beats a
  removed one; then, if both are registered, an incorporated charity (one
  with a company number, or a CIO) beats an unincorporated one; otherwise
  as R1. R10 overrides R1 when R1's final recipient is
  itself a removed charity. The purpose is the same as R1's: users search
  the main file by name, so the name there should be the body that exists
  today.
  *Limit:* a SCIO (Scottish charitable incorporated organisation) cannot
  count as incorporated, because the build holds no legal-form data from
  OSCR (the Scottish charity regulator). *Result in the final build:* the
  main record changed in 15 groups, covering 62 records; 13 of the 31
  priority cases were resolved. What R10 leaves alone is in §8, items 9
  and 10.

R5–R9 fold one existing main record into another. All of them, and bridge
merges, now do this through a single step (`absorb_main_record()` in
`spine/build_public_spine.py`); `spine/pair_rules.py` only proposes the
pairs. The five new match types are in both lists that must be kept in step
(`MATCHTYPE_ORDER` and `release.MATCH_TYPES`, see step 5).

**Known-case checks.** `spine/checks/known_cases.csv` lists real
organisations whose treatment has been decided (first entry: Homeless
Oxfordshire must be its own main record; Oxford Homeless Medical Fund must
not be one). Release validation fails if a build breaks one. Add a line
whenever a reported case is resolved, so it cannot quietly come back.

### 7.3 Classification: every register in a merged group counts

`cso_type` and `cso_subtype` used to be set from the main record's own
register only. A society held under a Companies House main record was
therefore "Other" even though the same organisation is on the Mutuals
Public Register. Classification now looks at the source registers of
**every** record linked to the main record. On the v1.3.2 files this moved
1,124 organisations from Other to Co-operative / Mutual and 26 to Housing
Association; in the final v1.4 build the figures are
1,123 and 26.

**Property Management Company subtype** (`spine/add_cso_type.py`). An
otherwise unclassified company gets this subtype if its primary SIC code is
in division 68 (real estate) or its name contains MANAGEMENT COMPANY,
MANAGEMENT LIMITED, RTM, RIGHT TO MANAGE, FREEHOLD, COMMONHOLD or ESTATE
MANAGEMENT. It is never given to community land trusts or to residents',
tenants' or community associations, whatever their SIC code or other name
words (owner's decision, December 2026; RESIDENTS ASSOCIATION is no longer
one of the name words). Those bodies are therefore published: 1,653 records
in v1.4 that would otherwise have been withheld (1,648 associations, 5
community land trusts). The dormant test (SIC 99999) comes first, so a
residents' association that reports itself as dormant stays withheld under
the dormant rule.

### 7.4 The publish filter: what is built but not published

The build still keeps every organisation it finds. The last step before
validation (`spine/publish_filter.py`, part 6 of 8 of `post-build`) then
withholds three groups of main records from the published files:

| Group | Rule | Withheld in v1.4 |
|---|---|---:|
| Dormant companies | `cso_subtype` is "Dormant Company" | 5,643 |
| Property management companies | `cso_subtype` is "Property Management Company" | 55,773 |
| Numbered shelf-company batches | see below | 161 records in 10 batches |
| **Total** | | 61,566 |

The three groups add up to 61,577, more than the total, because 11 records
are both a shelf company and dormant or property management. The property
management group excludes community land trusts and residents', tenants'
and community associations, which never get that subtype (§7.3): 1,653
records (1,648 associations, 5 community land trusts) are published that
would otherwise have been withheld; those with SIC 99999 remain in the
dormant group.

A **shelf-company batch** is five or more Companies House companies that
share a postcode and a name differing only by a number (`MWC 172 LTD` …
`MWC 220 LTD`), were incorporated within 31 days of one another, have no
link to any other record, and were all dissolved within three years of
incorporation (owner's analysis of 12 November 2026).

**A record linked to another register is never withheld for its subtype.**
If the matches file links a main record to a record on a different register
(a regulator's list, the co-operatives list), that is direct evidence of a
real organisation, and it is published with whatever subtype it was given.
In v1.4 this keeps five records (2 Dormant Company, 3 Property Management
Company); they are the only records with those two subtypes in the
published files. (The first trial build had six; the dormant company AUTISM
LONDON, GB-COH-02669072, is now folded into charity GB-CHC-1156486 by the R1
follow-on.)

So that nothing published points at a withheld record, the filter also
removes the match rows, supplementary rows and SIC rows that belong to it.
The source-alignment check counts withheld companies as deliberately
unpublished, not as missing.

**Files kept for internal use.** In the build folder the filter leaves:

- `TSCS_spine.{spine,matches,supplementary,SIC_codes}.prefilter.csv` — the
  four files exactly as they were before filtering (the complete build);
- `TSCS_spine.excluded.csv` — one line per withheld main record with the
  reason (`subtype`, `shelf_batch` or both) and, for shelf companies, the
  batch details.

`prepare-release` copies these five files into an `internal/` sub-folder of
the release folder. They are **not** in the ZIP and are not for
publication. Keep the folder with the release record, for two purposes:

1. *Review.* `TSCS_spine.excluded.csv` is the list to read when someone
   asks why an organisation is not in the release; `compare_releases.py`
   reads it too (§5).
2. *Seeding the next build.* The next build carries historical names and
   addresses forward from the prior release (step 9). Give it the
   **unfiltered** files — a folder holding
   `TSCS_spine.supplementary.prefilter.csv` and
   `TSCS_spine.matches.prefilter.csv` copied under their published names —
   so that the history of withheld organisations is not lost if the filter
   rules later change.

`post-build` refuses to run on files that have already been filtered.

### 7.5 Company numbers read from charity accounts

`enhancements/charity-company-numbers/find_company_numbers.py
--jurisdiction ni|sc|chc` searches the text of charities' filed accounts for
a company number, for charities that have no company link in the Spine
(Northern Ireland, Scotland, England and Wales). One script replaces two
earlier near-copies; on v1.3.1 it reproduces the original NI and SC results
exactly. Each candidate number is checked against Companies House and
graded high, review, medium or low (definitions in that folder's
`README.md`).

**Only the high grade is used by the build** (rule R9): the number is on
the register, the wording around it is specific, and the company's name
closely matches the charity's. On v1.3.2 that was 152 Northern Irish, 100
Scottish and 1,959 English and Welsh links. The lists the build reads are
in `spine/corrections/accounts_company_numbers/`; to refresh them, rerun the
finder and copy the three `*_company_number_matches*.csv` files there, then
rebuild from step 5.

For England and Wales the finder can now take whichever is newer of the
local copy of the accounts and the accounts API (commit `4189587`), but the
full download for the 7,784 charities concerned has **not** been run; v1.4
uses the local-only results (§8).

### 7.6 Speed-ups

The build was made faster without changing its output: after each change
the four release files (and the per-register files) were compared with a
baseline build and were identical byte for byte. A rebuild from the
prepared register files fell from about 29 minutes to about 9.

- Linking (step 5): about 818 → 406 seconds.
- Reading the ten registers (step 4): 632 → 293 seconds when the ten are
  read side by side (`--jobs 10`); the output is the same as reading them
  one at a time.
- Everything after linking is one command, `python cli.py post-build`,
  which reads each large file once: about 308 → 245 seconds. It runs eight
  parts in order: input check, SIC lookup, classification, carry-forward of
  historical values, echo suppression, publish filter, release validation,
  source alignment. These are old steps 6–10 and the two checks of §5, plus
  the new filter; the individual commands still exist and give the same
  result.

One known inefficiency was deliberately left alone because removing it
changed the order of rows in the output (§8, last item).

### 7.7 Rebuilding part of the pipeline

`spine_bash_script.sh` still runs everything (it now runs the independent
preparation steps 1–3 side by side and hands over to the script below).
When the prepared register files (`../raw_data/*.all.csv` and
`oscr.linkage.csv`) are already in place, use:

```
./rebuild_from_preprocessed.sh --code-dir . --raw-dir ../raw_data \
    --prior-release <prior_release_dir> --out <staging_dir> \
    --ccew-current <ccew.csv> --oscr-current <oscr.csv> --ccni-current <ccni.csv> \
    [--jobs 10] [--from-step 4|5|6]
```

It numbers its steps 4 (read the ten registers), 5 (linking) and 6
(`post-build`), reads the prepared files without changing them, and writes
`rebuild.log`, `timings.tsv` (seconds per step), `build_spine.out`,
`release-validation.txt` and `source-alignment.txt` into the staging
folder. It stops at the first step that fails.

`--from-step` restarts part-way in an existing staging folder.
**`--from-step 4` or `--from-step 5` now clears the leftover files of an
earlier step 6 itself**, so either can be rerun into a folder that already
holds a finished build. `--from-step 6` is only for a run where step 5
finished and step 6 has not yet rewritten its files; step 6 changes the
step 5 files in place, so to repeat it, restart from step 5.

Which steps to rerun:

| What changed | Rerun |
|---|---|
| A register download, or anything in `../raw_data` | the whole of `spine_bash_script.sh` (steps 1–3 rebuild the prepared files) |
| How a register is read (`handler/`), including rule R2 | `--from-step 4` |
| A linkage rule or its switch (R1, R3–R10), the correction list, the accounts company-number lists, bridge-merge policy | `--from-step 5` |
| Classification, the publish filter, carry-forward, echo suppression, the known-case list, the validation checks | `--from-step 5` (step 6 cannot be repeated on its own) |
| The prior release used for carry-forward | `--from-step 5` |
| Guidance text only | no rebuild; rerun `prepare-release` |
| Wanting to know what a build changed | no rebuild; `spine/compare_releases.py` (§5) |

After any rebuild, run the delta comparison of §5 against v1.3.2 and read
the "Spine uids removed" table: every departure should be absorbed or
withheld, none LOST.

## 8. Open items for the next version

1. **Same-name twins (rule 1a).** 4,833 pairs of a charity and a company
   with the same name and no link between them, which the accounts search
   of §7.5 cannot reach. The rule was analysed alongside R6–R8 and
   deliberately not applied in v1.4; it needs evidence beyond the name.
2. **Identifiers that resolve to more than one main record.** 540
   identifiers in the matches file (590 in v1.3.2) are linked to two or
   more main records in the final v1.4 build, so a user who looks one up
   cannot tell which organisation is meant. Most come from the rules that
   match on name alone (`name - care`, `name - housing`,
   `name - crossborder`) combined with Find That Charity links: 185 are
   care-provider numbers (GB-CQC), 144 company numbers, 117 Scottish
   charity numbers, 66 English housing-regulator numbers, 23 Care
   Inspectorate Scotland numbers and 5 Charity Commission numbers.
   Background: `matches-identifiers-resolving-to-multiple-uids.md`.
3. **Three items carried over from v1.3.2** (step 5, "Match rules changed
   in v1.3.2"):
   - the broad redirect — resolving a same-as link that names *any*
     absorbed record to the organisation that holds it (the trial produced
     172 unrelated combinations and split 5 organisations);
   - whether a name borrowed from an absorbed record should count for
     `name - housing` in general;
   - the 242 Companies House society records with no FCA twin.
4. **CIC to CIO conversions from the Companies House filing history**
   (owner's suggestion). R8 infers a conversion from names, dates and
   postcodes. Companies House records the conversion itself as a filing
   ("converted to a CIO"); reading the filing history would confirm the R8
   pairs and find conversions where the name changed and the dates differ.
5. **Co-operatives UK records with the same name at a different postcode.**
   The 10 pairs listed as tier b in
   `enhancements/decelerator-signups-missing-postcodes-and-coop-duplicates-2026-10-21.md`
   are left as two organisations; R5 requires the same postcode.
6. **Charity–company pairs named by a care provider and left separate.**
   After R7, five charity–company pairs from
   `handoff-2026-09-29-cqc-providers-multiple-main-records.md` remain two
   organisations each: they are related bodies, not the same body. Decide
   case by case whether any should be recorded as a relationship.
7. **Company-number search on newer accounts.** The code to use newer
   accounts from the API for 7,784 England and Wales charities is committed
   (`4189587`); the download and search have not been run.
8. **A write-then-reread step kept for identical output.** During linking,
   supplementary information (`ExtraInfo`) is written to a file, sorted
   (`sort_csv_by_field`) and read back. Doing this in memory would be
   faster but changed the order of rows, so it was left as it is to keep
   v1.4 comparable byte for byte with the baseline. Change it only together
   with a full before/after comparison.
9. **R10 across registers.** Nine Charity Commission main records sit over
   an OSCR (Scottish) charity, e.g. 1001327 over SC039383. They are left as
   they are, because R10 compares charities on the same register only.
10. **R10 cannot separate two active, incorporated charities.** In nine
    pairs both charities are active and incorporated, and the main record
    is the newer charity number (e.g. 1127990 over 242766). R10 has no
    further test to choose between them.
11. **A leftover temporary folder after `prepare-release` fails.** If
    Dropbox keeps its lock on the package's temporary folder for longer
    than the 30 seconds `prepare-release` retries for, the clean-up that
    follows (`shutil.rmtree(..., ignore_errors=True)` in
    `spine/release.py`) silently leaves a hidden `.tmp` folder in the
    output folder. Report the leftover folder to the user instead of
    ignoring the failure.
