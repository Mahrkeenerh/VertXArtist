"""Real input: an operator right after a swatch drag (inside the 0.4 s push delay) must not leave an empty undo step
(one Ctrl+Z undoes it visibly); a modal operator over the delay does not lose the drag; Shift+R repeats Select By
Color."""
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


def faces_selected():
    import bmesh
    return np.array([f.select for f in bmesh.from_edit_mesh(bpy.context.view_layer.objects.active.data).faces])


def coords():
    import bmesh
    return np.array([v.co[:] for v in bmesh.from_edit_mesh(bpy.context.view_layer.objects.active.data).verts])


def quick_drag(index, then):
    """Drag a swatch fast, then close the picker and run `then()` within the same timer step (well inside 0.4 s)."""
    c = yield from open_picker(index)
    yield from drag([(c[0] + dx, c[1] + dy) for dx, dy in WHEEL], hold=0.02)
    after = colours()
    move(*CLOSE); press(*CLOSE); release(*CLOSE)
    then()
    return after


def scenario():
    yield from setup_panel()
    undo = vx.mod("core.undo")
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    base = colours()
    bpy.ops.ed.undo_push(message="base")

    # 1. native operator (select all) inside the delay
    yield from quick_drag(2, lambda: key('A', 700, 450))
    yield from wait_until(push_done, "the drag's pending push to fire or skip")  # nothing can push after it
    assert faces_selected().all() and (colours() != base).any()
    yield from ctrl_z()
    assert not faces_selected().any(), "first Ctrl+Z after drag + select did nothing visible"

    # 2. our Set Color button inside the delay: the drag is flushed into its own step first
    bpy.ops.ed.undo_push(message="base2")
    yield from wait_settled()
    op = last_op()
    key('A', 700, 450)
    yield from op_ran(op, "A (select all)")
    yield from wait_settled()
    yield from drawn()
    before = colours()
    after_drag = yield from quick_drag(3, lambda: move(*button_xy('set')))
    yield PACE  # still well inside the 0.4 s push delay
    op = last_op()
    press(*button_xy('set')); release(*button_xy('set'))
    assert vx.mod("core.table").own_age() < 0.4, "too slow to test the early path"
    yield from op_ran(op, "the Set Color button")
    yield undo.DELAY + 0.3  # must NOT happen: a late push of the drag (an empty step) before the Ctrl+Z checks
    assert (colours()[:, :3] == 255).all(), "Set Color button did not run"
    yield from ctrl_z()
    assert (colours() == after_drag).all(), "first Ctrl+Z did not undo exactly the Set Color"
    yield from ctrl_z()
    assert (colours() == before).all(), "second Ctrl+Z did not undo the drag"

    # 3. a modal operator (grab) running across the push delay
    co = coords()
    yield from quick_drag(1, lambda: (move(700, 450), key('G', 700, 450)))
    for x in range(700, 760, 10):
        move(x, 450); yield 0.15  # time is the point: the grab stays modal across the 0.4 s push delay
    press(760, 450); release(760, 450)
    yield from wait_until(push_done, "the drag's push (retried while the grab ran) to fire or skip")
    assert not bpy.app.timers.is_registered(undo._push)
    moved = coords()
    assert (moved != co).any(), "grab did not move anything"
    yield from ctrl_z()
    assert np.allclose(coords(), co), "first Ctrl+Z after drag + grab did not undo the grab"

    # 4. Shift+R repeats Select By Color with the same colour
    yield from wait_settled()
    yield from drawn()
    x, y = swatch_xy(0)
    op = last_op()
    move(x - icon_dx(), y); yield PACE
    press(x - icon_dx(), y); release(x - icon_dx(), y)
    yield from op_ran(op, "the select button (Select By Color)")
    want = faces_selected()
    assert want.any()
    bpy.ops.mesh.select_all(action='DESELECT')  # from Python: not the operator Shift+R repeats
    yield from wait_settled()
    assert not faces_selected().any()
    key('R', 700, 450, shift=True)
    yield from wait_until(lambda: faces_selected().any(), "Shift+R to select something")
    assert (faces_selected() == want).all(), "Shift+R did not repeat Select By Color"
    print("follow-up operators: one visible step each; modal grab ok; Shift+R ok")
start(scenario)
