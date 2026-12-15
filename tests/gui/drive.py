#!/usr/bin/env python3
"""Drive one interactive Blender (xvfb, add-on and harness loaded) step by step: the shared driver for testers.

    tests/gui/drive.py start DIR [file.blend]   start Blender for DIR; prints "ready" (default wait 60 s)
    tests/gui/drive.py send  DIR code.py [-t S] run a code file in it and print its output (default wait 120 s)
    tests/gui/drive.py stop  DIR                stop it

DIR is the tester's own folder. Every launch gets a new folder DIR/launch-<n> with its own command and answer
files and blender.log, so nothing of an earlier launch can be read by mistake. `start` first stops the Blender of
the previous launch and waits until its process group is gone. `send` returns at once, with exit code 3 and the end
of blender.log, when Blender is no longer running (a crash is reported, never waited out); exit code 4 on a timeout
(pass -t for code that runs longer than 120 s).
The code file runs with the names of tests/gui/harness.py; define a generator `steps()` for simulated input.
Environment: BLENDER, VX_GPU (vulkan / opengl), VX_LOCATION (TOOLS / NPANEL).
"""
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BLENDER = os.environ.get("BLENDER", "/opt/games/steam_library/steamapps/common/Blender/blender")


def _alive(pgid):
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False


def _current(d):
    """(launch folder, process group) of DIR's latest launch, or (None, None)."""
    try:
        with open(os.path.join(d, "current")) as f:
            run, pgid = f.read().split()
        return run, int(pgid)
    except (FileNotFoundError, ValueError):
        return None, None


def _tail(run, lines=25):
    try:
        with open(os.path.join(run, "blender.log"), errors="replace") as f:
            return "".join(f.readlines()[-lines:])
    except FileNotFoundError:
        return ""


def _wait(run, pgid, n, timeout):
    """Print answer n. Exit 3 when Blender is gone, 4 on a timeout."""
    path = os.path.join(run, f"resp.{n}")
    t0 = time.monotonic()
    while not os.path.exists(path):
        if not _alive(pgid):
            print(f"drive: Blender is not running (crashed or stopped); end of {run}/blender.log:\n{_tail(run)}")
            sys.exit(3)
        if time.monotonic() - t0 > timeout:
            print(f"drive: no answer after {timeout:g} s (Blender still runs); end of blender.log:\n{_tail(run)}")
            sys.exit(4)
        time.sleep(0.05)
    with open(path) as f:
        sys.stdout.write(f.read())


def stop(d):
    run, pgid = _current(d)
    if pgid is None or not _alive(pgid):
        return
    os.killpg(pgid, signal.SIGKILL)
    t0 = time.monotonic()
    while _alive(pgid):
        if time.monotonic() - t0 > 10:
            sys.exit(f"drive: process group {pgid} still alive 10 s after SIGKILL")
        time.sleep(0.05)


def start(d, blend, timeout):
    os.makedirs(d, exist_ok=True)
    stop(d)
    n = 1 + max([int(x[7:]) for x in os.listdir(d) if x.startswith("launch-") and x[7:].isdigit()], default=0)
    run = os.path.join(d, f"launch-{n}")
    os.makedirs(os.path.join(run, "shots"))
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1", TMPDIR=run)
    cmd = ["xvfb-run", "-a", "-s", "-screen 0 1600x900x24", BLENDER, "--factory-startup", "--enable-event-simulate",
           "--gpu-backend", os.environ.get("VX_GPU", "vulkan"),
           "--python-expr", "import sys; sys.dont_write_bytecode = True", "--python-exit-code", "1",
           "--python", os.path.join(HERE, "drive_server.py"), "--", run, os.path.abspath(blend) if blend else ""]
    with open(os.path.join(run, "blender.log"), "w") as log:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, env=env,
                             start_new_session=True)
    with open(os.path.join(d, "current"), "w") as f:
        f.write(f"{run} {p.pid}")
    _wait(run, p.pid, 0, timeout)


def send(d, code, timeout):
    run, pgid = _current(d)
    if run is None:
        sys.exit("drive: nothing started for this folder (use: drive.py start DIR [file.blend])")
    n = 1 + sum(1 for x in os.listdir(run) if x.startswith("cmd.") and x.endswith(".py"))
    with open(code) as f:
        text = f.read()
    tmp = os.path.join(run, f"cmd.{n}.tmp")
    with open(tmp, "w") as f:
        f.write(text)
    os.rename(tmp, os.path.join(run, f"cmd.{n}.py"))
    _wait(run, pgid, n, timeout)


def main(argv):
    timeout = None
    if "-t" in argv:
        i = argv.index("-t")
        timeout = float(argv[i + 1])
        del argv[i:i + 2]
    if len(argv) >= 2 and argv[0] == "start":
        start(argv[1], argv[2] if len(argv) > 2 else "", timeout or 60)
    elif len(argv) == 3 and argv[0] == "send":
        send(argv[1], argv[2], timeout or 120)
    elif len(argv) == 2 and argv[0] == "stop":
        stop(argv[1])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
