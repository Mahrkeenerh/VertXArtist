#!/bin/bash
# tests/gui/run_all.sh [-j N] [-t SECONDS] [FILTER]: run every GUI scenario (tests/gui/gui_*.py) in each panel
# location it supports, N at a time (default 4), each under its own Xvfb through run.sh, each cut off after SECONDS
# (default 120). FILTER (a grep -E pattern) keeps the scenarios whose name matches, e.g. "swatch" or "undo|layers".
#
# Prints one PASS / FAIL line per run and a summary line; exit code 0 only when every run passed. The output of failing
# runs (log, screenshots) is kept in a temporary folder whose path is printed; set VX_KEEP=1 to keep every run's.
# Every run is its own process group (setsid): on a timeout, Ctrl+C or a finished run, the whole group (xvfb-run,
# Xvfb, Blender) is killed, so nothing is left behind.
# Scenarios that work in the tool region only say so in a line "# run_all: TOOLS only" (see gui_first_run.py).
# Environment: VX_GPU (see run.sh), BLENDER.

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(dirname "$(dirname "$HERE")")
JOBS=4 TIMEOUT=120
while getopts "j:t:h" opt; do
    case $opt in
        j) JOBS=$OPTARG ;;
        t) TIMEOUT=$OPTARG ;;
        *) sed -n '2,12p' "$0"; exit 2 ;;
    esac
done
shift $((OPTIND - 1))
FILTER=${1:-}

runs=()  # "scenario.py LOCATION"
for f in "$HERE"/gui_*.py; do
    name=$(basename "$f" .py)
    [ -n "$FILTER" ] && ! grep -qE -- "$FILTER" <<< "$name" && continue
    runs+=("$name TOOLS")
    grep -q "^# run_all: TOOLS only" "$f" || runs+=("$name NPANEL")
done
if [ ${#runs[@]} -eq 0 ]; then
    echo "run_all.sh: no scenario matches '$FILTER'"
    exit 2
fi

OUT=$(mktemp -d "${TMPDIR:-/tmp}/vx_gui_runs.XXXXXX")
declare -A pid_run pid_start  # running jobs: pid (= its process group) -> "name LOCATION", start time
declare -A gpus               # "GUI GPU:" line (the backend a run got) -> number of runs
passed=0 failed=() t0=$EPOCHREALTIME

kill_group() {  # kill a run's process group (its leader reaped already) and wait up to 5 s until it is gone
    kill -KILL -- "-$1" 2>/dev/null || return 0
    for _ in $(seq 50); do kill -0 -- "-$1" 2>/dev/null || return 0; sleep 0.1; done
    echo "run_all.sh: process group $1 still alive after SIGKILL" >&2
}
since() { awk "BEGIN { printf \"%.1f\", $EPOCHREALTIME - $1 }"; }  # seconds since an $EPOCHREALTIME

on_signal() {
    trap '' INT TERM
    echo; echo "run_all.sh: interrupted; stopping ${#pid_run[@]} running scenario(s)"
    for pid in "${!pid_run[@]}"; do kill -KILL -- "-$pid" 2>/dev/null; done
    wait 2>/dev/null  # reaps the group leaders
    for pid in "${!pid_run[@]}"; do kill_group "$pid"; done
    if [ ${#failed[@]} -gt 0 ]; then echo "failing runs' output: $OUT"; else rm -rf "$OUT"; fi
    exit 130
}
trap on_signal INT TERM

start() {  # start "name LOCATION"
    local name=${1% *} loc=${1#* } dir="$OUT/${1/ /-}"
    mkdir -p "$dir"
    # TMPDIR: run.sh, xvfb-run and the add-on loader (vxdev_* folders) put their temporary files in the run's folder
    VX_LOCATION=$loc VX_SCRATCH=$dir TMPDIR=$dir VX_TIMEOUT=$TIMEOUT \
        setsid timeout -k 5 "$TIMEOUT" "$HERE/run.sh" "$HERE/$name.py" > "$dir/log.txt" 2>&1 < /dev/null &
    pid_run[$!]=$1
    pid_start[$!]=$EPOCHREALTIME
}

finish() {  # finish pid exit_code
    local pid=$1 code=$2 run=${pid_run[$1]} dir secs gpu note=""
    kill_group "$pid"  # whatever the run left (an Xvfb after a timeout, say)
    dir="$OUT/${run/ /-}"
    secs=$(since "${pid_start[$pid]}")
    unset "pid_run[$pid]" "pid_start[$pid]"
    gpu=$(grep -m1 "^GUI GPU:" "$dir/log.txt" | cut -c10-)
    [ -n "$gpu" ] && gpus[$gpu]=$((${gpus[$gpu]:-0} + 1))
    if [ "$code" -eq 0 ] && grep -q "^GUI RESULT: PASS" "$dir/log.txt"; then
        passed=$((passed + 1))
        [[ $gpu == VULKAN* ]] || note=" ($gpu)"
        printf "PASS  %-22s %-6s %5s s%s\n" "${run% *}" "${run#* }" "$secs" "$note"
        [ "${VX_KEEP:-0}" = 1 ] || rm -rf "$dir"
    else
        failed+=("$run")
        [ "$code" -eq 124 ] && note=" (timed out after $TIMEOUT s)"
        printf "FAIL  %-22s %-6s %5s s%s  -> %s/log.txt\n" "${run% *}" "${run#* }" "$secs" "$note" "$dir"
    fi
}

next=0
while [ $next -lt ${#runs[@]} ] || [ ${#pid_run[@]} -gt 0 ]; do
    while [ $next -lt ${#runs[@]} ] && [ ${#pid_run[@]} -lt "$JOBS" ]; do
        start "${runs[$next]}"
        next=$((next + 1))
    done
    wait -n -p done_pid "${!pid_run[@]}"
    code=$?
    finish "$done_pid" "$code"
done

wall=$(since "$t0")
for gpu in "${!gpus[@]}"; do echo "GPU: $gpu (${gpus[$gpu]} runs)"; done
pycache=$(find "$REPO" -name __pycache__ -not -path "$REPO/sessions/*")
[ -n "$pycache" ] && printf "run_all.sh: __pycache__ in the repo:\n%s\n" "$pycache"
printf "%d passed, %d failed, %d runs (-j %s) in %s s\n" "$passed" "${#failed[@]}" "${#runs[@]}" "$JOBS" "$wall"
if [ ${#failed[@]} -gt 0 ]; then
    echo "failing runs' output: $OUT"
    exit 1
fi
[ "${VX_KEEP:-0}" = 1 ] && echo "output: $OUT" || rm -rf "$OUT"
[ -z "$pycache" ]
