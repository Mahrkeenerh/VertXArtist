"""Swatch drag in a real picker, then Ctrl+Z: one step per drag, mesh restored, still in Edit Mode; and Ctrl+Z
sooner than the 0.4 s push delay undoes exactly the drag (its step is pushed first), keeps the step before it,
and redo brings the drag back."""
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

WHEEL = [(-30, -30), (-15, -10), (15, 10), (35, -5)]  # drag path, offsets from the middle of the colour wheel


def path(c, reverse=False):
    pts = [(c[0] + dx, c[1] + dy) for dx, dy in WHEEL]
    return pts[::-1] if reverse else pts
LAYER = "Main Color"


def colours():
    return vx.read_u8(bpy.context.view_layer.objects.active, LAYER)


def scenario():
    yield from setup_panel()
    table, undo = vx.mod("core.table"), vx.mod("core.undo")
    assert bpy.context.mode == 'EDIT_MESH' and len(bpy.context.window_manager.vertx_swatches) == 7
    original = colours()
    bpy.ops.ed.undo_push(message="base")
    gen = table.generation()

    # --- one drag, wait past the push delay, close the picker, one Ctrl+Z
    c = yield from open_picker(2)
    shot("swatch_picker_open")
    yield from drag(path(c))
    yield from wait_until(push_done, "the undo push to fire while the picker stays open")
    shot("swatch_after_drag")
    changed = colours()
    assert (changed != original).any(), "the drag did not recolour the mesh"
    assert table.generation() == gen, "our own ticks were taken for outside edits"
    assert not bpy.app.timers.is_registered(undo._push), "the undo push did not fire while the picker stayed open"
    yield from close_picker()
    print(shot("undo_after_drag"))
    yield from ctrl_z()
    assert bpy.context.mode == 'EDIT_MESH', f"left Edit Mode: {bpy.context.mode}"
    assert (colours() == original).all(), "one Ctrl+Z did not restore the mesh"
    yield from ctrl_z(redo=True)  # redo gives the drag back
    assert (colours() == changed).all() and bpy.context.mode == 'EDIT_MESH'
    yield from wait_settled()  # the table follows undo / redo on its own: swatches show the redone colours
    assert [tuple(round(c * 255) for c in s.color) for s in bpy.context.window_manager.vertx_swatches] == \
        [e.rgb for e in table.peek().entries]

    # --- Ctrl+Z before the push fired: nothing may be pushed afterwards (it would wipe the redo history)
    import bmesh
    n_sel = lambda: sum(f.select for f in bmesh.from_edit_mesh(bpy.context.view_layer.objects.active.data).faces)
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.ed.undo_push(message="select all")
    yield from wait_settled()
    yield from drawn()
    before, n = colours(), n_sel()
    c = yield from open_picker(2)
    yield from drag(path(c, True), hold=0.02)
    dragged = colours()
    # click outside (closes the picker) and Ctrl+Z, all queued within one timer step
    age = vx.mod("core.table").own_age()
    assert age < 0.3 and bpy.app.timers.is_registered(undo._push), f"too slow to test the early path ({age:.2f} s)"
    loaded = restores()
    move(*CLOSE)
    press(*CLOSE); release(*CLOSE)
    key('Z', *CLOSE, ctrl=True)
    yield from wait_until(lambda: restores() > loaded, "Ctrl+Z to load a step")
    assert vx.mod("core.table").own_age() < undo.DELAY, "checked too late: the push could have fired on its own"
    assert not bpy.app.timers.is_registered(undo._push), "pending push survived Ctrl+Z"
    yield 1.2  # must NOT happen: a push surviving Ctrl+Z would have fired by now (undo.DELAY is 0.4 s)
    assert bpy.context.mode == 'EDIT_MESH' and (colours() == before).all(), "Ctrl+Z did not undo exactly the drag"
    assert n_sel() == n, "Ctrl+Z also undid the step before the drag"
    yield from ctrl_z(*CLOSE, redo=True)
    assert (colours() == dragged).all(), "redo did not bring the drag back"
    print("early Ctrl+Z: ok, age at Ctrl+Z %.2f s" % age)
start(scenario)
