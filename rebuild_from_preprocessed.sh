#!/usr/bin/env bash
# Rebuild the spine from already-preprocessed register files: step 4 (source
# sub-spines), step 5 (linking) and step 6 (`cli.py post-build`, which runs
# everything after linking in one go: input check, SIC lookup, classification,
# carry-forward of historical values, echo suppression, the publish filter and
# the two release checks). Steps 1-3 (preprocessing) are NOT run here: the
# *.all.csv files and oscr.linkage.csv in the raw-data directory are read as
# they stand, and nothing is written to that directory.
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
                   TSCS_spine.matches.csv (used by step 6)
  --out            new staging directory; must not already exist
  --ccew-current, --oscr-current, --ccni-current
                   current charity-register snapshots for the source-alignment check
  --jobs N         how many of step 4's ten process-source calls run at once
                   (default 1). Every other step runs alone, in order.
  --from-step N    resume an earlier run in an existing --out, starting at step N
                   (4 = sub-spines, 5 = linking, 6 = post-build). Default 4.
                   Step 6 rewrites the step 5 files in place, so it can only be
                   run once on them: to repeat it, resume from step 5 (which
                   first deletes the files an earlier step 6 left in --out).

Writes <out>/timings.tsv (wall-clock seconds per step; step 6 also gets one
line per part, 6.1 to 6.8) and <out>/rebuild.log (full output). Step 6 saves
its two check reports as <out>/release-validation.txt and
<out>/source-alignment.txt. Stops at the first failing step.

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
[[ "$FROM_STEP" =~ ^[0-9]+$ ]] && (( FROM_STEP >= 4 && FROM_STEP <= 6 )) \
    || die "--from-step must be between 4 and 6: $FROM_STEP"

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

# Step 6: everything after linking, as one command. It reads each large file
# once and passes the tables between its parts in memory. It announces each of
# its eight parts with a line "post-build N/8: ..."; those lines are used here
# to record a wall-clock time per part (steps 6.1 to 6.8) as well as the total.
# PYTHONUNBUFFERED makes Python print each line as it is produced, so the
# part times are accurate and the log stays in order.
run_post_build() {
    local step=6 label="post-build (checks, SIC lookup, classification, carry-forward, echo suppression, publish filter, release validation, source alignment)"
    if (( step < FROM_STEP )); then
        return 0
    fi
    say "Step $step: $label"
    local start status=0
    start="$(now_ms)"
    PYTHONUNBUFFERED=1 "$PYTHON_BIN" cli.py post-build "${SPINE_INPUTS[@]}" \
        -o "$OUTPUT_BASE" \
        --ch-all "$RAW_DIR/CH.all.csv" \
        --prior-release-dir "$PRIOR_RELEASE_DIR" \
        --ccew "$CCEW_CURRENT_CSV" \
        --oscr "$OSCR_CURRENT_CSV" \
        --ccni "$CCNI_CURRENT_CSV" \
        --validation-report "$OUTPUT_DIR/release-validation.txt" \
        --alignment-report "$OUTPUT_DIR/source-alignment.txt" \
        2>&1 | tee -a "$LOG_FILE" | {
            part="" part_label="" part_start="$start" line=""
            while IFS= read -r line; do
                printf '%s\n' "$line"
                if [[ "$line" =~ ^post-build\ ([0-9]+)/[0-9]+:\ (.*)$ ]]; then
                    if [[ -n "$part" ]]; then
                        record "$step.$part" "$part_label" "$(elapsed_s "$part_start")" "0"
                    fi
                    part="${BASH_REMATCH[1]}"
                    part_label="${BASH_REMATCH[2]%$'\r'}"
                    part_start="$(now_ms)"
                fi
            done
            # The last part announced is the one that finished or failed; its
            # own outcome is the exit status recorded on the step 6 line.
            if [[ -n "$part" ]]; then
                record "$step.$part" "$part_label (last part reached)" "$(elapsed_s "$part_start")" "-"
            fi
        } || status=$?
    record "$step" "$label" "$(elapsed_s "$start")" "$status"
    (( status == 0 )) || fail "$step" "$label" "$status"
}

say "Rebuild from preprocessed files: code=$CODE_DIR raw=$RAW_DIR prior=$PRIOR_RELEASE_DIR out=$OUTPUT_DIR jobs=$JOBS from-step=$FROM_STEP python=$PYTHON_BIN"
TOTAL_START="$(now_ms)"

# Steps 4 and 5 write the linked files afresh, so anything an earlier step 6 left
# in --out (for example in a copied folder) is stale, and step 6 refuses to run
# while its own backup files exist. Only step 6's files are named here.
if (( FROM_STEP <= 5 )); then
    STALE_STEP6_FILES=(
        "$OUTPUT_BASE.SIC_codes.csv"
        "$OUTPUT_BASE.supplementary.preseed.csv"
        "$OUTPUT_BASE.matches.preecho.csv"
        "$OUTPUT_BASE.matches.suppressed-echo.csv"
        "$OUTPUT_BASE.spine.prefilter.csv"
        "$OUTPUT_BASE.matches.prefilter.csv"
        "$OUTPUT_BASE.supplementary.prefilter.csv"
        "$OUTPUT_BASE.SIC_codes.prefilter.csv"
        "$OUTPUT_BASE.excluded.csv"
        "$OUTPUT_DIR/release-validation.txt"
        "$OUTPUT_DIR/source-alignment.txt"
    )
    for stale in "${STALE_STEP6_FILES[@]}"; do
        if [[ -f "$stale" ]]; then
            say "Removing stale step 6 output: $stale"
            rm -f -- "$stale"
        fi
    done
fi

run_step_4

run_step 5 "link sources in the method-defining precedence order" "$OUTPUT_DIR/build_spine.out" \
    "$PYTHON_BIN" cli.py build-spine "${SPINE_INPUTS[@]}" -o "$OUTPUT_BASE"

run_post_build

record "all" "total (from step $FROM_STEP)" "$(elapsed_s "$TOTAL_START")" "0"
say "SUCCESS: validated build staged in $OUTPUT_DIR"
