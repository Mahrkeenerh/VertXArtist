"""Active Layers toggles by real clicks: switching "Mask" off removes exactly its colours from the swatches, on again
brings them back; the state is stored on the Scene, each toggle is an undo step and marks the file modified. Run in both panel locations (VX_LOCATION=TOOLS / NPANEL)."""
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *


def shown():
    return {tuple(round(c * 255) for c in s.color) for s in vx.shown_swatches()}


def click(x, y):
    move(x, y); yield PACE
    press(x, y); yield PACE
    release(x, y); yield PACE


def toggle(row):
    """Click a layer row's check box; wait until the switched-off layers changed and the panel is drawn with it."""
    table = vx.mod("core.table")
    before = table.hidden_layers()
    yield from click(*layer_xy(row))
    yield from wait_until(lambda: table.hidden_layers() != before, f"the click on layer row {row} to toggle it")
    yield from drawn()


def run_op(x, y, what):
    """Click a button that runs a registered operator; wait until it ran and the panel is drawn after it."""
    before = last_op()
    yield from click(x, y)
    yield from op_ran(before, what)
    yield from drawn()


def scenario():
    yield from setup_panel()
    import test_layers
    test_layers.build(new_file=False)
    yield from wait_settled()
    yield from drawn()
    draws, errors = watch_draws()
    table = vx.mod("core.table")
    t = table.get()
    assert sorted(t.layers) == ["Color", "Mask", "Paint"] and t.show_layers()
    everything = shown()
    without_mask = {k for k, (n, _) in test_layers.brute(test_layers.edited(
        {o.name: o for o in bpy.data.objects}), {"Mask"}).items()}
    assert test_layers.BLACK in everything and test_layers.BLACK not in without_mask
    shot("layers_before")
    yield from toggle(1)  # rows are sorted by name: Color, Mask, Paint
    shot("layers_mask_off")
    assert table.hidden_layers() == {"Mask"}, table.hidden_layers()
    assert shown() == without_mask, (shown(), without_mask)
    yield from toggle(1)
    assert table.hidden_layers() == frozenset() and shown() == everything
    yield from toggle(2)  # Paint off: its green leaves the list
    assert table.hidden_layers() == {"Paint"} and test_layers.GREEN not in shown()
    yield from toggle(2)  # Paint on again

    # a toggle is one undo step that marks the file modified; undoing other steps never flips it
    import bmesh
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(SCRATCH, "gui_layers.blend"))
    yield from drawn()
    assert not bpy.data.is_dirty and table.hidden_layers() == frozenset()
    yield from toggle(1)  # Mask off
    assert table.hidden_layers() == {"Mask"} and bpy.data.is_dirty, "the toggle did not mark the file modified"
    before = last_op()
    key('A', 700, 450)  # an unrelated step after it
    yield from op_ran(before, "A (select all)")
    n_sel = lambda: sum(f.select for o in table.edit_objects().values() for f in bmesh.from_edit_mesh(o.data).faces)
    assert n_sel() > 0
    yield from ctrl_z()
    assert n_sel() == 0 and table.hidden_layers() == {"Mask"}, "undoing another step flipped the toggle"
    yield from ctrl_z()
    assert table.hidden_layers() == frozenset() and shown() == everything, "Ctrl+Z did not undo the toggle"
    yield from ctrl_z(redo=True)
    assert table.hidden_layers() == {"Mask"} and shown() == without_mask, "redo"
    key('TAB', 700, 450)
    yield from wait_until(lambda: bpy.context.mode == 'OBJECT', "Tab to leave Edit Mode")
    yield from ctrl_z()
    assert bpy.context.mode == 'EDIT_MESH' and table.hidden_layers() == {"Mask"}, "undo across Tab flipped it"

    # the skip line's buttons fix the other objects while the active one (A) is fine: Add for E, then Convert for D
    objs = {o.name: o for o in bpy.data.objects}
    assert bpy.context.view_layer.objects.active.name == "A" and sorted(table.get().skipped) == ["D", "E"]
    yield from drawn()  # the skip line as the table has it now
    yield from run_op(*skip_button_xy('add'), "the skip line's Add (add_color_layer)")
    assert [a.name for a in objs["E"].data.color_attributes] == ["Color"], "the skip line's Add did not run"
    assert table.get().skipped == ["D"]
    yield from run_op(*skip_button_xy('convert'), "the skip line's Convert")  # the only button left, at the end
    assert test_layers.own_layer(objs["D"]) == "Float" and not table.get().skipped, "the skip line's Convert"
    yield from drawn()
    assert draws[0] > 0 and not errors, errors[:1]
    print("layer toggles by click: ok; one undo step each, file marked modified; skip line buttons ok")
start(scenario)
