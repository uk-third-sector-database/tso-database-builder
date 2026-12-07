# TSCS Organisation Register builder

This repository builds the UK Third and Civil Society Sector Organisation
Register. `RUNBOOK.md` is the authoritative operating guide; this page is the
short Windows quick start.

## One-time setup on Windows

Install 64-bit Python 3.11, open Git Bash in this directory, and run:

```bash
py -3.11 -m venv .tso
.tso/Scripts/python.exe -m pip install --upgrade pip
.tso/Scripts/python.exe -m pip install -r requirements.txt
.tso/Scripts/python.exe -m pip install -r test-requirements.txt
.tso/Scripts/python.exe -m pytest
```

`requirements.txt` contains the pinned build and acquisition dependencies.
`test-requirements.txt` adds the pinned test runner. The old analysis notebook
is not part of the release build and now lives in `archive/visualise/` with its
own optional requirements file.

The commands call the virtual-environment interpreter directly, so activation
is optional. If you prefer activation in Git Bash, use:

```bash
source .tso/Scripts/activate
```

## Build a clean release candidate

First follow `RUNBOOK.md` section 3 to acquire and preserve the required raw
register snapshots under `../raw_data`. Then run the ten build steps into a new
staging directory:

```bash
./spine_bash_script.sh \
  ../published-v1.0 \
  ../public_spine_data/run-2026-07 \
  ../raw_data/ccew/ccew-publicextract.jul2026.csv \
  ../raw_data/oscr/CharityExport-17-Jul-2026.csv \
  ../raw_data/ccni/register_charitydetails_2026_07_18.csv
```

The first argument is the prior published release, used to carry forward
irreplaceable history. The second must be a path that does not already exist.
The final three arguments identify the current CCEW, OSCR and CCNI snapshots
selected for this release; recording them explicitly makes the population
status check reproducible.
The script defaults `PYTHONHASHSEED` to `0`, fails on the first error, runs all
ten steps, and finishes with both internal release validation and
population-level source alignment. Set an explicit alternative seed only for
determinism QA comparisons.

Never reuse a previous staging directory for a full build. A failed run is
retained for diagnosis; choose a new directory for the rerun.

### Rebuild without repeating the preparation steps (v1.4)

When the prepared register files in `../raw_data` are already in place (for
example after changing a linkage rule), rebuild from them in about nine
minutes:

```bash
./rebuild_from_preprocessed.sh --code-dir . --raw-dir ../raw_data \
  --prior-release ../published-v1.3.2 --out ../public_spine_data/run-2026-12 \
  --ccew-current ../raw_data/ccew/ccew-publicextract.jul2026.csv \
  --oscr-current ../raw_data/oscr/CharityExport-17-Jul-2026.csv \
  --ccni-current ../raw_data/ccni/register_charitydetails_2026_07_18.csv \
  --jobs 10
```

Add `--from-step 5` to an existing staging directory to rerun only the
linking and everything after it (`--from-step 4` also re-reads the ten
registers); both clear the earlier run's later files themselves. `RUNBOOK.md`
section 7.7 says which step to restart from for which kind of change.

### What v1.4 does not publish

The build withholds dormant companies, property management companies and
batches of numbered shelf companies from the four release files. The complete
build and the list of withheld records are kept beside them
(`*.prefilter.csv`, `TSCS_spine.excluded.csv`), and `prepare-release` copies
them to an `internal/` folder that is not part of the ZIP. See `RUNBOOK.md`
section 7.4.

## Validate or package

Validate an existing candidate:

```bash
.tso/Scripts/python.exe cli.py validate-release \
  <staging_dir>
```

After updating and rendering the canonical HTML/PDF guidance, create a new
exact-whitelist release directory:

```bash
PYTHONUTF8=1 .tso/Scripts/python.exe cli.py prepare-release <staging_dir> \
    <path>/tcss-organisation-register-guidance.html \
    <path>/tcss-organisation-register-guidance.pdf \
    <path>/LICENCE.txt <new_package_dir>
```

New releases go in `data/output/release-<version>/` (for example
`data/output/release-v1.4-Dec2026/`), not under `code/`; use that as
`<new_package_dir>`.

Packaging validates the data and guidance again, copies only the four canonical
CSVs, HTML, PDF, and licence, and creates a deterministic transport ZIP. It
also copies the internal (unpublished) files to `internal/`, outside the ZIP.
It does not commit, push, deploy, or overwrite an existing directory.

Website promotion is a separate, deliberate manual step after release sign-off;
see `RUNBOOK.md` section 6.

Compare a candidate with the release it replaces (what left, what joined, and
why) with `python spine/compare_releases.py <prior_dir> <new_dir> <out_dir>`;
see `RUNBOOK.md` section 5.

## Developer shortcuts

The Makefile uses the venv interpreter directly:

```bash
make install-deps
make install-test-deps
make test
make validate DATA_DIR=../public_spine_data/run-2026-07
```

On Unix, override `PYTHON=python3 VENV_PYTHON=.tso/bin/python`.

New source handlers should subclass `DataHandler` and be registered in
`handler_map` in `cli.py`. Changing source order changes the linkage method;
make such changes only with tests, QA, and documented release notes.
