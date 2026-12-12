#!/usr/bin/env bash
# Run eb_epoch_download.py again and again until every file is done.
#
#   bash run_until_done.sh --ids eb_ids.parquet --out /data/gdr4_eb [other options]
#
# * Each run processes at most FILES_PER_RUN files (default 1000, ~230 GB) and
#   then ends; the next run starts as a fresh process. Whatever piles up in a
#   long-running process (memory, stuck connections) is cleared every run.
# * If a run is killed (e.g. "Killed" by the kernel when memory runs out) or
#   ends with errors, it is restarted after RESTART_DELAY seconds (default 30).
#   Nothing is lost: finished files are in done.tsv, partial downloads resume.
# * Stops when all files are done, or after 3 runs in a row without progress
#   (then see OUT/failed.tsv), or when you press Ctrl+C once.
#
# Settings via environment: FILES_PER_RUN, RESTART_DELAY, PYTHON (default: python).
set -u

FILES_PER_RUN=${FILES_PER_RUN:-1000}
RESTART_DELAY=${RESTART_DELAY:-30}
PYTHON=${PYTHON:-python}
SCRIPT="$(cd "$(dirname "$0")" && pwd)/eb_epoch_download.py"

OUT=""
args=("$@")
for ((i = 0; i < ${#args[@]}; i++)); do
    [ "${args[i]}" = "--out" ] && OUT="${args[i+1]:-}"
done
[ -n "$OUT" ] || { echo "usage: bash run_until_done.sh --ids IDS --out OUT [options]"; exit 2; }

count_done()  { [ -f "$OUT/done.tsv" ]  && wc -l < "$OUT/done.tsv"  || echo 0; }
count_files() { [ -f "$OUT/files.tsv" ] && wc -l < "$OUT/files.tsv" || echo 1; }
say() { echo "$(date '+%Y-%m-%d %H:%M:%S')  [run_until_done] $*" | tee -a "$OUT/log.txt"; }

trap 'say "stopped by Ctrl+C / kill"; exit 130' INT TERM
mkdir -p "$OUT"
no_progress=0
run=0
while :; do
    run=$((run + 1))
    before=$(count_done)
    say "run $run: up to $FILES_PER_RUN files ($before done so far)"
    "$PYTHON" "$SCRIPT" "$@" --max-files "$FILES_PER_RUN"
    rc=$?
    after=$(count_done)
    total=$(count_files)
    if [ "$after" -ge "$total" ]; then
        say "all $total files done"
        exit 0
    fi
    case $rc in
        137) why="killed (SIGKILL - usually the kernel's out-of-memory killer)";;
        0)   why="finished its batch";;
        *)   why="ended with exit code $rc";;
    esac
    if [ "$after" -eq "$before" ]; then no_progress=$((no_progress + 1)); else no_progress=0; fi
    if [ "$no_progress" -ge 3 ]; then
        say "no progress in 3 runs in a row - giving up; see $OUT/failed.tsv and $OUT/log.txt"
        exit 1
    fi
    say "run $run $why; $after / $total files done; next run in $RESTART_DELAY s"
    sleep "$RESTART_DELAY"
done
