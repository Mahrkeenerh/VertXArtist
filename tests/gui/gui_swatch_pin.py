"""A picker held open and still while the table rescans must keep editing the same colour (the slot is pinned)."""
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

WHEEL = [(-30, -30), (-15, -10), (15, 10), (35, -5)]
LAYER = "Main Color"


def scenario():
    yield from setup_panel()
    table = vx.mod("core.table")
    sws = bpy.context.window_manager.vertx_swatches
    original = vx.read_u8(bpy.context.view_layer.objects.active, LAYER)
    target = tuple(round(c * 255) for c in sws[2].color)
    mine = (original[:, :3] == target).all(axis=1)
    c = yield from open_picker(2)
    yield from drag([(c[0] + dx, c[1] + dy) for dx, dy in WHEEL])
    yield from wait_settled("a rescan while the picker sits still")  # the quiet period passes
    assert not table.is_dirty(), "no rescan happened while the picker sat still"
    after1 = vx.read_u8(bpy.context.view_layer.objects.active, LAYER)
    # every corner of the edited colour changed to one new colour, nothing else moved
    assert (after1[~mine] == original[~mine]).all()
    new = after1[mine][0, :3]
    assert (after1[mine][:, :3] == new).all() and tuple(new) != target
    yield from drag([(c[0] + dx, c[1] + dy) for dx, dy in WHEEL[::-1]])
    yield from wait_until(push_done, "the second drag's undo push")
    after2 = vx.read_u8(bpy.context.view_layer.objects.active, LAYER)
    assert (after2[~mine] == original[~mine]).all(), "the second drag edited a different colour"
    assert (after2[mine][:, :3] == after2[mine][0, :3]).all() and (after2[mine] != after1[mine]).any()
    print("pinned slot kept editing the same colour across a rescan")
    yield from close_picker()
    yield from wait_settled()
    bpy.ops.mesh.select_all(action='SELECT')  # a selection change keeps the pin (and costs no rescan)
    yield from wait_settled("the selection change handled (its quiet timer)")
    assert vx.mod("colors.live")._session is not None
    bpy.ops.vertx_artist.set_color('EXEC_DEFAULT', color=(0.5, 0.5, 0.5))  # an outside colour change ends it
    yield from wait_settled()
    got = [tuple(round(x * 255) for x in s.color) for s in vx.shown_swatches()]
    assert got == [e.rgb for e in table.peek().entries]
start(scenario)
