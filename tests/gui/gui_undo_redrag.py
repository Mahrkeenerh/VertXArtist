"""Real input: viewport selection clicks cost no rescan; after Ctrl+Z the panel shows the restored colours (checked
on screen pixels) and a picker opened at once on the same slot recolours the colour it shows."""
import os
import sys

import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

WHEEL = [(-30, -30), (-15, -10), (15, 10), (35, -5)]
LAYER = "Main Color"


def colours():
    return vx.read_u8(bpy.context.view_layer.objects.active, LAYER)


def pixel(img, x, y):
    """Screen colour of screenshot `img` (see screen()) at window coordinates (x, y)."""
    return tuple(int(c) for c in img[900 - int(y), int(x) + 12])


def row_has(img, y, rgb, x0, x1, tol=2, need=10):
    """At least `need` pixels of colour `rgb` on screen row y between x0 and x1 (window coordinates)."""
    row = img[900 - int(y), int(x0):int(x1)].astype(int)
    return int((np.abs(row - rgb).max(axis=1) <= tol).sum()) >= need


def near(a, b, tol=3):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def scenario():
    yield from setup_panel()
    table = vx.mod("core.table")
    sws = bpy.context.window_manager.vertx_swatches
    rebuilt = [0]
    table.rebuilt.append(lambda t: rebuilt.__setitem__(0, rebuilt[0] + 1))

    # --- viewport clicks change the selection but never rescan or end anything
    gen, n0 = table.generation(), rebuilt[0]
    for x, y in ((660, 420), (450, 300), (650, 430)):
        op = last_op()
        move(x, y); yield PACE
        press(x, y); yield PACE; release(x, y)
        yield from op_ran(op, f"the viewport click at {x, y} (select)")
        yield from wait_settled("the selection change handled (its quiet timer)")
    op = last_op()
    key('A', 700, 450)
    yield from op_ran(op, "A (select all)")
    yield from wait_settled("the selection change handled (its quiet timer)")  # a rescan, if any, is done by now
    assert rebuilt[0] == n0 and table.generation() == gen, (rebuilt[0] - n0, table.generation() - gen)
    t = table.peek()  # the selection's quiet timer re-read the counts (no rescan) and the Active row shows
    assert not table.is_dirty() and sum(e.selected for e in t.entries) == len(colours())
    top = max(t.entries, key=lambda e: e.selected).rgb
    r = region(view3d(), 'TOOLS' if LOCATION == 'TOOLS' else 'UI')
    img = yield from fresh_screen()
    assert row_has(img, active_y(), top, r.x, r.x + r.width), f"Active row does not show {top}"

    # --- drag slot 2, close, let the list settle (slot pinned with the new colour)
    base = colours()
    bpy.ops.ed.undo_push(message="base")
    old = tuple(round(c * 255) for c in sws[2].color)
    c = yield from open_picker(2)
    yield from drag([(c[0] + dx, c[1] + dy) for dx, dy in WHEEL])
    yield from close_picker()
    yield from wait_settled()  # the rescan after the drag: the list settles
    img = yield from fresh_screen()
    dragged = tuple(round(c * 255) for c in sws[2].color)
    assert dragged != old and near(pixel(img, *swatch_xy(2)), dragged), (pixel(img, *swatch_xy(2)), dragged)

    # --- Ctrl+Z and, in the same timer step, open the same slot again
    x, y = swatch_xy(2)
    loaded = restores()
    key('Z', 700, 450, ctrl=True)
    yield PACE
    move(x, y); yield PACE
    press(x, y); release(x, y)
    yield from wait_until(lambda: restores() > loaded, "Ctrl+Z to load a step")
    yield from screen_shows(lambda img: ((img[..., 0].astype(int) > img[..., 1] + 80) &
                                         (img[..., 2].astype(int) > img[..., 1] + 80)).sum() >= 300,
                            "the picker's wheel")  # (magenta: only the wheel has it)
    assert (colours() == base).all() and tuple(round(c * 255) for c in sws[2].color) == old
    c = (x + 74, y - 101)
    yield from drag([(c[0] + dx, c[1] + dy) for dx, dy in WHEEL[::-1]])
    now = colours()
    mine = (base[:, :3] == old).all(axis=1)
    assert (now[~mine] == base[~mine]).all(), "the drag after Ctrl+Z edited another colour"
    assert (now[mine][:, :3] == tuple(round(c * 255) for c in sws[2].color)).all(), "slot colour not on the mesh"
    yield from close_picker()
    yield from wait_settled()
    img = yield from fresh_screen()
    shown = tuple(round(c * 255) for c in sws[2].color)
    assert near(pixel(img, *swatch_xy(2)), shown), (pixel(img, *swatch_xy(2)), shown)
    # Ctrl+Z again: back to base; the panel is redrawn with the restored colour without any other event
    n = draw_count()
    yield from ctrl_z()
    yield from wait_settled()
    yield from drawn(since=n, what="the panel redrawn on its own after Ctrl+Z")  # (no redraw requested)
    assert (colours() == base).all()
    # screen(), not fresh_screen() (it would request a redraw): a pass's frame is on screen before the next timer
    img = screen()
    assert near(pixel(img, *swatch_xy(2)), old), (pixel(img, *swatch_xy(2)), old)
    print("undo + immediate re-drag edited the shown colour; panel pixels follow")
start(scenario)
