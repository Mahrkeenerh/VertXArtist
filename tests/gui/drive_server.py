"""The Blender side of tests/gui/drive.py: a window under xvfb with the add-on and the harness loaded, running the
code files the client drops into this launch's folder (cmd.<n>.py) and answering each in resp.<n>.

Code runs with the harness's names (`from harness import *`). A file that defines a generator `steps()` has it
driven like a scenario (each `yield seconds` waits on the Blender timer, so simulated input is handled and drawn).
"""
import contextlib
import io
import os
import sys
import traceback

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
RUN, BLEND = sys.argv[sys.argv.index("--") + 1:][:2]
os.environ.setdefault("VX_SCRATCH", os.path.join(RUN, "shots"))

from harness import *  # noqa: E402,F401,F403
import harness  # noqa: E402,F401

NS = dict(globals())


def _answer(n, text):
    tmp = os.path.join(RUN, f"resp.{n}.tmp")
    with open(tmp, "w") as f:
        f.write(text or "(no output)\n")
    os.rename(tmp, os.path.join(RUN, f"resp.{n}"))


def scenario():
    load_addon()
    vx.mod("prefs").get().panel_location = os.environ.get("VX_LOCATION", "TOOLS")
    if BLEND:
        bpy.ops.wm.open_mainfile(filepath=BLEND)
    yield from drawn("viewport", "file drawn")
    yield from wait_settled()
    _answer(0, "ready\n")
    n = 1
    while True:
        path = os.path.join(RUN, f"cmd.{n}.py")
        if not os.path.exists(path):
            yield 0.05
            continue
        with open(path) as f:
            code = f.read()
        out = io.StringIO()
        NS.pop("steps", None)
        try:
            with contextlib.redirect_stdout(out):
                exec(compile(code, path, "exec"), NS)
            if "steps" in NS:
                g = NS["steps"]()
                while True:
                    with contextlib.redirect_stdout(out):
                        try:
                            d = next(g)
                        except StopIteration:
                            break
                    yield d
        except BaseException:
            out.write(traceback.format_exc())
        _answer(n, out.getvalue())
        n += 1


start(scenario)
