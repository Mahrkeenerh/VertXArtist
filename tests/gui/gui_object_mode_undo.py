"""Object Mode, real input: a swatch drag in the picker, then one Ctrl+Z restores the colours exactly and keeps the step
before it, redo brings the drag back; Set Color and an HSV click are one Ctrl+Z each. (Blender records no step of its
own for a swatch drag, a WindowManager property: the add-on's push makes it one.)"""
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

WHEEL = [(-30, -30), (-15, -10), (15, 10), (35, -5)]  # drag path, offsets from the middle of the colour wheel
LAYER = "Main Color"


def scenario():
    yield from setup_panel()
    table = vx.mod("core.table")
    bpy.ops.object.mode_set(mode='OBJECT')
    name = bpy.context.view_layer.objects.active.name
    ob = lambda: bpy.data.objects[name]  # (undo in Object Mode reloads the object)
    colours = lambda: vx.read_u8(ob(), LAYER)
    vx.activate(ob())
    yield from wait_settled()
    yield from drawn()
    original = colours()
    x0 = ob().location.x
    bpy.ops.ed.undo_push(message="base")
    ob().location.x = x0 + 1  # a step of its own just before the drag: Ctrl+Z of the drag must keep it
    bpy.ops.ed.undo_push(message="moved")
    gen = table.generation()

    # --- swatch drag
    e = table.peek().entries[2]
    xy = find_swatch(e.rgb, (yield from fresh_screen()))
    assert xy is not None, f"swatch {e.rgb} not on screen"
    c = yield from open_picker(at=xy)
    shot("object_mode_picker_open")
    yield from drag([(c[0] + dx, c[1] + dy) for dx, dy in WHEEL])
    yield from wait_until(push_done, "the undo push after the drag")
    changed = colours()
    mine = (original[:, :3] == e.rgb).all(axis=1)
    assert (changed[~mine] == original[~mine]).all() and (changed[mine, :3] != e.rgb).any(), "not exactly its colour"
    assert (changed[:, 3] == original[:, 3]).all()
    assert table.generation() == gen, "our own ticks were taken for outside edits"
    yield from close_picker()
    yield from ctrl_z()
    assert bpy.context.mode == 'OBJECT', bpy.context.mode
    assert (colours() == original).all(), "one Ctrl+Z did not restore the colours"
    assert abs(ob().location.x - (x0 + 1)) < 1e-6, "Ctrl+Z also undid the step before the drag"
    yield from ctrl_z(redo=True)
    assert (colours() == changed).all(), "redo did not bring the drag back"
    yield from wait_settled()
    assert [tuple(round(x * 255) for x in s.color) for s in vx.shown_swatches()] == \
        [e.rgb for e in table.peek().entries]

    # --- Set Color (the panel's check mark)
    bpy.context.window_manager.vertx_settings.color = (0.2, 0.4, 0.6)
    yield from drawn()
    before = colours()
    op = last_op()
    x, y = button_xy('set')
    move(x, y); yield PACE
    press(x, y); release(x, y)
    yield from op_ran(op, "Set Color")
    got = colours()
    assert (got[:, :3] == (51, 102, 153)).all() and (got[:, 3] == before[:, 3]).all(), "Set Color: not every corner"
    yield from ctrl_z()
    assert (colours() == before).all(), "one Ctrl+Z did not undo Set Color"
    yield from ctrl_z(redo=True)
    assert (colours() == got).all()

    # --- one HSV click
    yield from wait_settled()
    yield from drawn()
    op = last_op()
    x, y = button_xy('hue_plus')
    move(x, y); yield PACE
    press(x, y); release(x, y)
    yield from op_ran(op, "Adjust HSV")
    hued = colours()
    assert (hued[:, :3] != got[:, :3]).any(), "the HSV click changed nothing"
    yield from ctrl_z()
    assert (colours() == got).all(), "one Ctrl+Z did not undo the HSV click"
    shot("object_mode_end")


start(scenario)
