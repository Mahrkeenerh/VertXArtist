"""Timing on the 2.49M-corner model (opened read-only, never saved)."""
import os
import time

import bpy
import numpy as np
import vx

table = vx.mod("core.table")
attrs = vx.mod("core.attrs")
FILE = vx.ROOT + "/docu/crocodile_shaded_big.blend"


def open_big():
    bpy.ops.wm.open_mainfile(filepath=FILE, load_ui=False)
    ob = bpy.context.view_layer.objects.active
    if ob.mode != 'EDIT':
        bpy.ops.object.mode_set(mode='EDIT')
    bpy.context.view_layer.update()
    return ob


def test_full_rescan_under_budget():
    if not os.path.exists(FILE):
        return
    ob = open_big()
    runs = []
    for _ in range(3):
        table.mark_dirty()
        t0 = time.perf_counter()
        t = table.get()
        runs.append(time.perf_counter() - t0)
    n = sum(e.count for e in t.entries)
    print(f"  {n} corners, {len(t.entries)} colours; rescan {[round(r, 3) for r in runs]} s")
    assert n == 2486976 and len(t.entries) == 182
    assert min(runs) < 0.7, runs
    # same numbers as an independent numpy count on a fresh read
    rgba = vx.read_u8(ob, t.scans[ob.data.session_uid].layer)
    key = rgba[:, 0].astype(np.int64) | rgba[:, 1].astype(np.int64) << 8 | rgba[:, 2].astype(np.int64) << 16
    u, c = np.unique(key, return_counts=True)
    assert {e.key: e.count for e in t.entries} == dict(zip(u.tolist(), c.tolist()))


def test_live_tick_on_largest_bucket():
    if not os.path.exists(FILE):
        return
    ob = open_big()
    t = table.get()
    sws = bpy.context.window_manager.vertx_swatches
    i = max(range(len(sws)), key=lambda k: t.entry(sws[k].src).count)
    n, key = t.entry(sws[i].src).count, sws[i].src
    before = vx.read_u8(ob, t.scans[ob.data.session_uid].layer)
    mine = (before.view("<u4").ravel() & 0xFFFFFF) == key
    t0 = time.perf_counter()
    sws[i].color = (0.1, 0.2, 0.3)  # first tick: resolves the loop references
    first = time.perf_counter() - t0
    ticks = []
    for k in range(1, 4):
        t0 = time.perf_counter()
        sws[i].color = (0.1 + k / 100, 0.2, 0.3)
        ticks.append(time.perf_counter() - t0)
        bpy.context.view_layer.update()  # the evaluation that follows each tick in the GUI (not timed)
    print(f"  largest bucket {n} corners: first tick (resolve + write) {first:.3f} s, later ticks "
          f"{[round(x, 3) for x in ticks]} s")
    after = vx.read_u8(ob, t.scans[ob.data.session_uid].layer)
    want = before.copy()
    want[mine, :3] = [round(c * 255) for c in sws[i].color]
    assert mine.sum() == n and (after == want).all()
    assert first < 0.5 and max(ticks) < 0.1, (first, ticks)


# v3.5.3 on this model, same selection (select_random seed 1), measured headless from git master (seconds).
OLD = {"set_color face": 2.77, "set_color vert": 2.83, "hsv face": 11.1, "hsv vert": 11.7,
       "select face": 2.13, "select vert": 0.30}


def test_operators_beat_v353():
    if not os.path.exists(FILE):
        return
    open_big()
    got = {}
    for name, mode in (("face", (False, False, True)), ("vert", (True, False, False))):
        bpy.context.tool_settings.mesh_select_mode = mode
        bpy.ops.mesh.select_all(action='DESELECT')
        bpy.ops.mesh.select_random(ratio=0.25, seed=1)
        for op, run in (("set_color", lambda: bpy.ops.vertx_artist.set_color('EXEC_DEFAULT', color=(0.2, 0.3, 0.4))),
                        ("hsv", lambda: bpy.ops.vertx_artist.adjust_hsv('EXEC_DEFAULT', hue_change=10))):
            bpy.context.view_layer.update()
            table.get()  # warm, as after the debounce
            t0 = time.perf_counter()
            run()
            got[f"{op} {name}"] = time.perf_counter() - t0
        bpy.context.view_layer.update()
        key = table.get().entries[0].key
        t0 = time.perf_counter()
        bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=key)
        got[f"select {name}"] = time.perf_counter() - t0
        bpy.context.view_layer.update()
        assert not table._dirty, "Select By Color's own update was taken for a colour edit (full rescan)"
        t0 = time.perf_counter()
        table._on_quiet()
        got[f"selection re-read {name}"] = time.perf_counter() - t0
    print("  " + ", ".join(f"{k} {v:.3f}" + (f" (v3.5.3 {OLD[k]})" if k in OLD else "") for k, v in got.items()))
    assert all(got[k] < v for k, v in OLD.items()), got
    assert got["selection re-read face"] < 0.1 and got["selection re-read vert"] < 0.1, got
