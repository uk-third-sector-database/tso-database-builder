#!/usr/bin/env bash
# Rebuild the spine from already-preprocessed register files (steps 4-10 of the
# build recipe, then the two release checks). Steps 1-3 (preprocessing) are NOT
# run here: the *.all.csv files and oscr.linkage.csv in the raw-data directory
# are read as they stand, and nothing is written to that directory.
set -Eeuo pipefail

usage() {
    cat <<'EOF'
Usage:
  rebuild_from_preprocessed.sh --code-dir DIR --raw-dir DIR --prior-release DIR --out DIR
      --ccew-current CSV --oscr-current CSV --ccni-current CSV
      [--jobs N] [--from-step N]

  --code-dir       builder code to run (the directory holding cli.py)
  --raw-dir        directory holding the preprocessed *.all.csv files (read only)
  --prior-release  directory holding the prior TSCS_spine.supplementary.csv and
                   TSCS_spine.matches.csv (used by steps 9 and 10)
  --out            new staging directory; must not already exist
  --ccew-current, --oscr-current, --ccni-current
                   current charity-register snapshots for the source-alignment check
  --jobs N         how many of step 4's ten process-source calls run at once
                   (default 1). Every other step runs alone, in order.
  --from-step N    resume an earlier run in an existing --out, starting at step N
                   (4-10; 11 = validate-release; 12 = source alignment). Default 4.

Writes <out>/timings.tsv (wall-clock seconds per step) and <out>/rebuild.log
(full output). Stops at the first failing step.

The builder code reads some files through the fixed relative path ../raw_data
(relative to --code-dir), so <code-dir>/../raw_data must be the same directory
as --raw-dir (a directory junction or symlink is fine).

Set PYTHON_BIN to choose the interpreter; by default <code-dir>/.tso/Scripts/python.exe
is used when present, otherwise python3.
EOF
}

CODE_DIR="" RAW_DIR="" PRIOR_RELEASE_DIR="" OUTPUT_DIR=""
CCEW_CURRENT_CSV="" OSCR_CURRENT_CSV="" CCNI_CURRENT_CSV=""
JOBS=1
FROM_STEP=4

while [[ $# -gt 0 ]]; do
    case "$1" in
        --code-dir)      CODE_DIR="${2:?}"; shift 2 ;;
        --raw-dir)       RAW_DIR="${2:?}"; shift 2 ;;
        --prior-release) PRIOR_RELEASE_DIR="${2:?}"; shift 2 ;;
        --out)           OUTPUT_DIR="${2:?}"; shift 2 ;;
        --ccew-current)  CCEW_CURRENT_CSV="${2:?}"; shift 2 ;;
        --oscr-current)  OSCR_CURRENT_CSV="${2:?}"; shift 2 ;;
        --ccni-current)  CCNI_CURRENT_CSV="${2:?}"; shift 2 ;;
        --jobs)          JOBS="${2:?}"; shift 2 ;;
        --from-step)     FROM_STEP="${2:?}"; shift 2 ;;
        -h|--help)       usage; exit 0 ;;
        *) echo "ERROR: unknown argument: $1" >&2; usage >&2; exit 2 ;;
    esac
done

die() { echo "ERROR: $*" >&2; exit 2; }

for required in CODE_DIR RAW_DIR PRIOR_RELEASE_DIR OUTPUT_DIR \
    CCEW_CURRENT_CSV OSCR_CURRENT_CSV CCNI_CURRENT_CSV
do
    [[ -n "${!required}" ]] || { usage >&2; die "missing required argument ($required)"; }
done
[[ "$JOBS" =~ ^[1-9][0-9]*$ ]] || die "--jobs must be a positive whole number: $JOBS"
[[ "$FROM_STEP" =~ ^[0-9]+$ ]] && (( FROM_STEP >= 4 && FROM_STEP <= 12 )) \
    || die "--from-step must be between 4 and 12: $FROM_STEP"

# Absolute path in a form both bash and a Windows python.exe accept.
abs_path() {
    local p="$1" dir base
    if [[ -d "$p" ]]; then
        dir="$(cd -- "$p" && pwd)"; base=""
    else
        dir="$(cd -- "$(dirname -- "$p")" && pwd)" || return 1
        base="/$(basename -- "$p")"
    fi
    if command -v cygpath >/dev/null 2>&1; then
        cygpath -m "$dir$base"
    else
        printf '%s\n' "$dir$base"
    fi
}

[[ -f "$CODE_DIR/cli.py" ]] || die "--code-dir has no cli.py: $CODE_DIR"
[[ -d "$RAW_DIR" ]] || die "raw-data directory is missing: $RAW_DIR"
[[ -d "$PRIOR_RELEASE_DIR" ]] || die "prior release directory is missing: $PRIOR_RELEASE_DIR"

CODE_DIR="$(abs_path "$CODE_DIR")"
RAW_DIR="$(abs_path "$RAW_DIR")"
PRIOR_RELEASE_DIR="$(abs_path "$PRIOR_RELEASE_DIR")"

for prior_file in TSCS_spine.supplementary.csv TSCS_spine.matches.csv; do
    [[ -f "$PRIOR_RELEASE_DIR/$prior_file" ]] \
        || die "prior release file is missing: $PRIOR_RELEASE_DIR/$prior_file"
done
for current_file in "$CCEW_CURRENT_CSV" "$OSCR_CURRENT_CSV" "$CCNI_CURRENT_CSV"; do
    [[ -f "$current_file" ]] || die "current source-alignment snapshot is missing: $current_file"
done
CCEW_CURRENT_CSV="$(abs_path "$CCEW_CURRENT_CSV")"
OSCR_CURRENT_CSV="$(abs_path "$OSCR_CURRENT_CSV")"
CCNI_CURRENT_CSV="$(abs_path "$CCNI_CURRENT_CSV")"

# The code reads ../raw_data/FTC_data/... and ../raw_data/oscr.linkage.csv
# through fixed relative paths, so that location must be the same directory.
[[ -d "$CODE_DIR/../raw_data" ]] \
    || die "$CODE_DIR/../raw_data does not exist; the code needs it to be --raw-dir (junction/symlink is fine)"
[[ "$CODE_DIR/../raw_data/oscr.linkage.csv" -ef "$RAW_DIR/oscr.linkage.csv" ]] \
    || die "$CODE_DIR/../raw_data is not the same directory as --raw-dir ($RAW_DIR)"

if (( FROM_STEP == 4 )); then
    [[ ! -e "$OUTPUT_DIR" ]] \
        || die "output directory already exists; use a new clean staging path: $OUTPUT_DIR"
    mkdir -p "$OUTPUT_DIR"
else
    [[ -d "$OUTPUT_DIR" ]] || die "--from-step $FROM_STEP needs the existing staging directory: $OUTPUT_DIR"
fi
OUTPUT_DIR="$(abs_path "$OUTPUT_DIR")"

cd "$CODE_DIR"

if [[ -z "${PYTHON_BIN:-}" ]]; then
    if [[ -x ".tso/Scripts/python.exe" ]]; then
        PYTHON_BIN=".tso/Scripts/python.exe"
    else
        PYTHON_BIN="python3"
    fi
fi

export PYTHONUTF8=1
export PYTHONHASHSEED="${PYTHONHASHSEED:-0}"

LOG_FILE="$OUTPUT_DIR/rebuild.log"
TIMINGS_FILE="$OUTPUT_DIR/timings.tsv"
OUTPUT_BASE="$OUTPUT_DIR/TSCS_spine"

# Linking order is part of the method: do not reorder.
SPINE_INPUTS=(
    "$OUTPUT_DIR/ccew.spine.csv"
    "$OUTPUT_DIR/oscr.spine.csv"
    "$OUTPUT_DIR/ccni.spine.csv"
    "$OUTPUT_DIR/mutuals.spine.csv"
    "$OUTPUT_DIR/CH_all.spine.csv"
    "$OUTPUT_DIR/CoOps.spine.csv"
    "$OUTPUT_DIR/ScotHousingReg.spine.csv"
    "$OUTPUT_DIR/SocialHousingEngland.spine.csv"
    "$OUTPUT_DIR/CareInspectScot.spine.csv"
    "$OUTPUT_DIR/CQC.spine.csv"
)

# Step 4 calls: handler name | preprocessed input file | sub-spine output file.
SOURCE_JOBS=(
    "CompaniesHouse|CH.all.csv|CH_all.spine.csv"
    "CareInspScot|CareInspectScot.all.csv|CareInspectScot.spine.csv"
    "CQC|CareQualityCommission.all.csv|CQC.spine.csv"
    "CoOps|co_ops.all.csv|CoOps.spine.csv"
    "Mutuals|mutuals.all.csv|mutuals.spine.csv"
    "SocialHousingEng|SocialHousingEng.all.csv|SocialHousingEngland.spine.csv"
    "ScotHousingReg|ScotHousingReg.all.csv|ScotHousingReg.spine.csv"
    "CCEW|ccew.all.csv|ccew.spine.csv"
    "CCNI|ccni.all.csv|ccni.spine.csv"
    "OSCR|oscr.all.csv|oscr.spine.csv"
)

now_ms() { date +%s%3N; }
elapsed_s() { local ms=$(( $(now_ms) - $1 )); printf '%d.%03d' $(( ms / 1000 )) $(( ms % 1000 )); }
say() { echo "$*" | tee -a "$LOG_FILE"; }
record() { printf '%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "$4" >> "$TIMINGS_FILE"; }

if [[ ! -f "$TIMINGS_FILE" ]]; then
    printf 'step\tlabel\tseconds\texit_status\n' > "$TIMINGS_FILE"
fi

fail() {
    say "ERROR: rebuild failed at step $1 ($2), exit status $3; partial files remain in $OUTPUT_DIR for diagnosis."
    exit "$3"
}

# run_step STEP LABEL CAPTURE_FILE COMMAND...
# Runs one command, copying its output to the screen and rebuild.log (and to
# CAPTURE_FILE when that is not empty), and records its wall-clock time.
run_step() {
    local step="$1" label="$2" capture="$3"; shift 3
    if (( step < FROM_STEP )); then
        return 0
    fi
    say "Step $step: $label"
    local start status=0
    start="$(now_ms)"
    if [[ -n "$capture" ]]; then
        "$@" 2>&1 | tee "$capture" | tee -a "$LOG_FILE" || status=$?
    else
        "$@" 2>&1 | tee -a "$LOG_FILE" || status=$?
    fi
    record "$step" "$label" "$(elapsed_s "$start")" "$status"
    (( status == 0 )) || fail "$step" "$label" "$status"
}

# Step 4: the ten process-source calls are independent of each other (each reads
# one preprocessed file and writes its own sub-spine files), so up to --jobs of
# them run at once. Output is collected per source and written to the log in the
# fixed order above, so the log reads the same however many run together.
run_step_4() {
    if (( 4 < FROM_STEP )); then
        return 0
    fi
    say "Step 4: create the ten source sub-spines (up to $JOBS at once)"
    local job_dir="$OUTPUT_DIR/.step4-jobs"
    rm -rf "$job_dir"
    mkdir -p "$job_dir"
    local start running=0 spec name infile outfile
    start="$(now_ms)"
    for spec in "${SOURCE_JOBS[@]}"; do
        IFS='|' read -r name infile outfile <<< "$spec"
        if (( running >= JOBS )); then
            wait -n || true
            running=$(( running - 1 ))
            # Stop launching further sources once one has failed.
            if grep -qsv '^0$' "$job_dir"/*.status 2>/dev/null; then
                break
            fi
        fi
        (
            job_start="$(now_ms)"
            job_status=0
            "$PYTHON_BIN" cli.py process-source "$name" "$RAW_DIR/$infile" "$OUTPUT_DIR/$outfile" \
                > "$job_dir/$name.log" 2>&1 || job_status=$?
            elapsed_s "$job_start" > "$job_dir/$name.seconds"
            echo "$job_status" > "$job_dir/$name.status"
        ) &
        running=$(( running + 1 ))
    done
    wait || true

    local status=0 job_status failed=""
    for spec in "${SOURCE_JOBS[@]}"; do
        IFS='|' read -r name infile outfile <<< "$spec"
        if [[ ! -f "$job_dir/$name.status" ]]; then
            say "--- process-source $name: not started (an earlier source failed)"
            continue
        fi
        job_status="$(cat "$job_dir/$name.status")"
        say "--- process-source $name"
        tee -a "$LOG_FILE" < "$job_dir/$name.log"
        record "4" "process-source $name" "$(cat "$job_dir/$name.seconds")" "$job_status"
        if [[ "$job_status" != "0" && "$status" == "0" ]]; then
            status="$job_status"; failed="$name"
        fi
    done
    record "4" "create the ten source sub-spines (total, jobs=$JOBS)" "$(elapsed_s "$start")" "$status"
    rm -rf "$job_dir"
    (( status == 0 )) || fail 4 "process-source $failed" "$status"
}

say "Rebuild from preprocessed files: code=$CODE_DIR raw=$RAW_DIR prior=$PRIOR_RELEASE_DIR out=$OUTPUT_DIR jobs=$JOBS from-step=$FROM_STEP python=$PYTHON_BIN"
TOTAL_START="$(now_ms)"

run_step_4

run_step 5 "link sources in the method-defining precedence order" "$OUTPUT_DIR/build_spine.out" \
    "$PYTHON_BIN" cli.py build-spine "${SPINE_INPUTS[@]}" -o "$OUTPUT_BASE"

run_step 6 "verify every input UID is represented" "" \
    "$PYTHON_BIN" cli.py check-spine "${SPINE_INPUTS[@]}" -o "$OUTPUT_BASE"

run_step 7 "build the SIC-code lookup" "" \
    "$PYTHON_BIN" cli.py build-sic-codes-list \
    "$RAW_DIR/CH.all.csv" \
    "$OUTPUT_BASE.matches.csv" \
    "$OUTPUT_BASE.SIC_codes.csv"

run_step 8 "add civil-society classifications" "" \
    "$PYTHON_BIN" cli.py add-cso-type \
    "$OUTPUT_BASE.spine.csv" \
    "$OUTPUT_BASE.SIC_codes.csv"

run_step 9 "carry forward historical supplementary values" "" \
    "$PYTHON_BIN" cli.py seed-supplementary \
    "$OUTPUT_BASE.supplementary.csv" \
    "$OUTPUT_BASE.spine.csv" \
    "$OUTPUT_BASE.matches.csv" \
    "$PRIOR_RELEASE_DIR/TSCS_spine.supplementary.csv"

run_step 10 "suppress bootstrap-echo match rows" "" \
    "$PYTHON_BIN" cli.py suppress-echo-matches \
    "$OUTPUT_BASE.matches.csv" \
    "$PRIOR_RELEASE_DIR/TSCS_spine.matches.csv"

run_step 11 "release validation" "$OUTPUT_DIR/release-validation.txt" \
    "$PYTHON_BIN" cli.py validate-release "$OUTPUT_DIR"

run_step 12 "population source-alignment validation" "$OUTPUT_DIR/source-alignment.txt" \
    "$PYTHON_BIN" -m spine.source_alignment \
    --spine "$OUTPUT_BASE.spine.csv" \
    --matches "$OUTPUT_BASE.matches.csv" \
    --ccew "$CCEW_CURRENT_CSV" \
    --oscr "$OSCR_CURRENT_CSV" \
    --ccni "$CCNI_CURRENT_CSV" \
    --companies-house "$RAW_DIR/CH.all.csv"

record "all" "total (from step $FROM_STEP)" "$(elapsed_s "$TOTAL_START")" "0"
say "SUCCESS: validated build staged in $OUTPUT_DIR"
