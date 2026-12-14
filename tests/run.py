"""Test runner:  blender -b --factory-startup --python tests/run.py -- <name>|all   (name = test_<name>.py)

Loading choice: the repo's vertx_artist/ folder is symlinked into a throwaway directory that is registered as a
local extension repository ("vxdev"), and enabled as bl_ext.vxdev.vertx_artist. That is the same import path shape
an installed extension gets (bl_ext.<repo>.<id>), so `__package__`-based code behaves as in a real install, while
the code still comes straight from the working tree. A plain `sys.path` + addon_utils.enable("vertx_artist") would
register it as a legacy add-on named "vertx_artist" and hide package-name bugs. Tests reach modules through
tests/vx.py (`vx.mod("core.table")`).
"""
import importlib.util
import os
import sys
import time
import traceback

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import bpy
import vx


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    want = argv or ["all"]
    files = sorted(f for f in os.listdir(HERE) if f.startswith("test_") and f.endswith(".py"))
    if "all" not in want:
        files = [f for f in files if f[5:-3] in want]
        if not files:
            print("no tests match", want)
            sys.exit(2)
    vx.load_addon()
    passed, failed = 0, []
    for f in files:
        spec = importlib.util.spec_from_file_location(f[:-3], os.path.join(HERE, f))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for name in sorted(n for n in dir(mod) if n.startswith("test_")):
            t0 = time.perf_counter()
            try:
                getattr(mod, name)()
                passed += 1
                print(f"PASS {f[:-3]}.{name} ({time.perf_counter() - t0:.2f}s)")
            except Exception:
                failed.append(f"{f[:-3]}.{name}")
                print(f"FAIL {f[:-3]}.{name}")
                traceback.print_exc()
    print(f"\n{passed} passed, {len(failed)} failed" + "".join(f"\n  failed: {n}" for n in failed))
    sys.exit(1 if failed else 0)


main()
