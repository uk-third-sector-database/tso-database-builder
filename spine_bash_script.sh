#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

usage() {
    cat <<'EOF'
Usage:
  ./spine_bash_script.sh PRIOR_RELEASE_DIR OUTPUT_DIR \
    CCEW_CURRENT_CSV OSCR_CURRENT_CSV CCNI_CURRENT_CSV

PRIOR_RELEASE_DIR must contain the prior published supplementary and matches
CSVs. OUTPUT_DIR is a new, clean staging directory and must not already exist.
The final three arguments are the explicitly selected current charity-register
snapshots used by the population-level source-alignment release gate.
Paths are resolved relative to this builder directory unless absolute.

The script expects raw inputs under ../raw_data. Set PYTHON_BIN to override the
interpreter; by default it uses .tso/Scripts/python.exe when present, otherwise
python3.

Steps 1-3 (preprocessing) run side by side, because each reads and writes only
its own register's files. Everything after that - the source sub-spines,
linking, and `cli.py post-build` (classification, carry-forward, echo
suppression, the publish filter and the two release checks) - is run by
rebuild_from_preprocessed.sh, which also writes OUTPUT_DIR/rebuild.log and
OUTPUT_DIR/timings.tsv. Set SPINE_JOBS to let that many of step 4's ten
process-source calls run at once (default 1).
EOF
}

if [[ $# -ne 5 ]]; then
    usage >&2
    exit 2
fi

PRIOR_RELEASE_DIR="$1"
OUTPUT_DIR="$2"
CCEW_CURRENT_CSV="$3"
OSCR_CURRENT_CSV="$4"
CCNI_CURRENT_CSV="$5"
RAW_DATA_DIR="../raw_data"

if [[ -z "${PYTHON_BIN:-}" ]]; then
    if [[ -x ".tso/Scripts/python.exe" ]]; then
        PYTHON_BIN=".tso/Scripts/python.exe"
    else
        PYTHON_BIN="python3"
    fi
fi
export PYTHON_BIN

export PYTHONUTF8=1
export PYTHONHASHSEED="${PYTHONHASHSEED:-0}"

trap 'status=$?; echo "ERROR: build failed at line ${LINENO}; partial files remain in ${OUTPUT_DIR} for diagnosis." >&2; exit "$status"' ERR

for prior_file in \
    TSCS_spine.supplementary.csv \
    TSCS_spine.matches.csv
do
    if [[ ! -f "$PRIOR_RELEASE_DIR/$prior_file" ]]; then
        echo "ERROR: prior release file is missing: $PRIOR_RELEASE_DIR/$prior_file" >&2
        exit 2
    fi
done

for current_file in \
    "$CCEW_CURRENT_CSV" \
    "$OSCR_CURRENT_CSV" \
    "$CCNI_CURRENT_CSV"
do
    if [[ ! -f "$current_file" ]]; then
        echo "ERROR: current source-alignment snapshot is missing: $current_file" >&2
        exit 2
    fi
done

if [[ ! -d "$RAW_DATA_DIR" ]]; then
    echo "ERROR: raw-data directory is missing: $RAW_DATA_DIR" >&2
    exit 2
fi

if [[ -e "$OUTPUT_DIR" ]]; then
    echo "ERROR: output directory already exists; use a new clean staging path: $OUTPUT_DIR" >&2
    exit 2
fi

BUILD_LOCK_DIR="$RAW_DATA_DIR/.tscs-spine-build.lock"
if ! mkdir "$BUILD_LOCK_DIR" 2>/dev/null; then
    echo "ERROR: another build may be preprocessing the shared raw-data directory." >&2
    echo "Lock directory: $BUILD_LOCK_DIR" >&2
    echo "If no build is running, remove that empty stale lock directory and retry." >&2
    exit 2
fi
PREPROCESS_LOG_DIR="$(mktemp -d)"
trap 'rmdir "$BUILD_LOCK_DIR" 2>/dev/null || true; rm -rf "$PREPROCESS_LOG_DIR"' EXIT

# Steps 1-3: five independent preprocessing calls, run side by side. Each one's
# output is held in its own file and printed in the usual step order afterwards.
PREPROCESS_NAMES=(
    "step1-registers"
    "step2-companies-house"
    "step3-ccni"
    "step3-oscr"
    "step3-ccew"
)
PREPROCESS_TITLES=(
    "Step 1/10: preprocess register snapshots"
    "Step 2/10: preprocess Companies House"
    "Step 3/10: preprocess charity registers (ccni)"
    "Step 3/10: preprocess charity registers (oscr)"
    "Step 3/10: preprocess charity registers (ccew)"
)
PREPROCESS_PIDS=()

start_preprocess() {
    local name="$1"; shift
    "$@" > "$PREPROCESS_LOG_DIR/$name.log" 2>&1 &
    PREPROCESS_PIDS+=("$!")
}

echo "Steps 1-3/10: preprocess register snapshots, Companies House and charity registers (side by side)"
start_preprocess "step1-registers"       "$PYTHON_BIN" handler/preprocess.py
start_preprocess "step2-companies-house" "$PYTHON_BIN" cli.py preprocess-ch "$RAW_DATA_DIR/CH.all.csv"
start_preprocess "step3-ccni"            "$PYTHON_BIN" cli.py process-charity-source ccni
start_preprocess "step3-oscr"            "$PYTHON_BIN" cli.py process-charity-source oscr
start_preprocess "step3-ccew"            "$PYTHON_BIN" cli.py process-charity-source ccew

preprocess_status=0
for i in "${!PREPROCESS_PIDS[@]}"; do
    job_status=0
    wait "${PREPROCESS_PIDS[$i]}" || job_status=$?
    echo "${PREPROCESS_TITLES[$i]}"
    cat "$PREPROCESS_LOG_DIR/${PREPROCESS_NAMES[$i]}.log"
    if (( job_status != 0 )); then
        echo "ERROR: ${PREPROCESS_TITLES[$i]} failed with exit status $job_status" >&2
        if (( preprocess_status == 0 )); then
            preprocess_status="$job_status"
        fi
    fi
done
if (( preprocess_status != 0 )); then
    echo "ERROR: preprocessing failed; the later steps were not run." >&2
    exit "$preprocess_status"
fi

# Sub-spines, linking and post-build (which includes the publish filter and
# both release checks): one shared step list, kept in
# rebuild_from_preprocessed.sh (it creates OUTPUT_DIR).
bash "$SCRIPT_DIR/rebuild_from_preprocessed.sh" \
    --code-dir "$SCRIPT_DIR" \
    --raw-dir "$RAW_DATA_DIR" \
    --prior-release "$PRIOR_RELEASE_DIR" \
    --out "$OUTPUT_DIR" \
    --ccew-current "$CCEW_CURRENT_CSV" \
    --oscr-current "$OSCR_CURRENT_CSV" \
    --ccni-current "$CCNI_CURRENT_CSV" \
    --jobs "${SPINE_JOBS:-1}"

echo "Next: update and render the guidance, then run: $PYTHON_BIN cli.py prepare-release (see RUNBOOK section 5)."
