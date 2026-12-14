#!/bin/bash
# tests/gui/run.sh <scenario.py> [args...]: run one GUI scenario under xvfb (needs xvfb-run, xwd, ffmpeg)
# Blender's Python ignores PYTHONDONTWRITEBYTECODE, hence the --python-expr (no __pycache__ in the repo).
#
# GPU backend: VX_GPU=vulkan (default) renders on the real GPU under the same Xvfb; VX_GPU=opengl is software
# rendering (llvmpipe, about 8x the CPU time). Fallback, in two layers:
#  - Blender itself starts on OpenGL when Vulkan cannot initialise (no Vulkan driver or device);
#  - when a Vulkan run dies before the scenario started (no "GUI GPU:" line: a crash at GPU start-up), it is
#    run once more on OpenGL. A run that started is never repeated: its result stands.
# The harness prints the backend it got as its first line ("GUI GPU: VULKAN | <device>").
BLENDER=${BLENDER:-/opt/games/steam_library/steamapps/common/Blender/blender}
GPU=${VX_GPU:-vulkan}
S="$1"; shift
export PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

run() {  # run <backend> [args...]
    local gpu=$1; shift
    xvfb-run -a -s "-screen 0 1600x900x24" "$BLENDER" --factory-startup --enable-event-simulate --gpu-backend "$gpu" \
        --python-expr "import sys; sys.dont_write_bytecode = True" --python "$S" -- "$@"
}

if [ "$GPU" != vulkan ]; then
    run "$GPU" "$@"
    exit $?
fi
LOG=$(mktemp "${TMPDIR:-/tmp}/vx_gui_run.XXXXXX")
trap 'rm -f "$LOG"' EXIT
trap 'exit 130' INT TERM  # (the EXIT trap still removes the log)
run vulkan "$@" 2>&1 | tee "$LOG"
code=${PIPESTATUS[0]}
if [ "$code" -ne 0 ] && ! grep -q "^GUI GPU:" "$LOG"; then
    echo "run.sh: Blender exited ($code) before the scenario started on Vulkan; running it again on OpenGL"
    run opengl "$@"
    exit $?
fi
exit "$code"
