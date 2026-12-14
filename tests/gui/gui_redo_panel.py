"""Real input: a native operator re-run from its redo panel (Adjust Last Operation = undo + run again, with no
evaluation in between) must leave the colour table matching the mesh; a swatch select and a picker drag right after
must act on the right corners. Run in both panel locations (VX_LOCATION=TOOLS / NPANEL)."""
import os
import sys

import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

LAYER = "Main Color"
WHEEL = [(-30, -30), (-15, -10), (15, 10), (35, -5)]


def active():
    return bpy.context.view_layer.objects.active  # never kept: undo (also the redo panel's) replaces the object


def colours():
    return vx.read_u8(active(), LAYER)


def consistent():
    """Table entries (colour: corner count) == the mesh's colours, and the swatches show exactly those."""
    u8 = colours()
    keys, counts = np.unique(u8[:, :3], axis=0, return_counts=True)
    mesh = {tuple(int(v) for v in k): int(c) for k, c in zip(keys, counts)}
    t = vx.mod("core.table").peek()
    shown = sorted(tuple(round(c * 255) for c in s.color) for s in vx.shown_swatches())
    return {e.rgb: e.count for e in t.entries} == mesh and shown == sorted(mesh), (len(u8), mesh)


def click(x, y, button='LEFTMOUSE'):
    move(x, y); yield PACE
    press(x, y, button=button); yield PACE
    release(x, y, button=button); yield PACE


def scenario():
    yield from setup_panel()
    import bmesh
    table = vx.mod("core.table")
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.mesh.select_all(action='DESELECT')
    bm = bmesh.from_edit_mesh(active().data)
    bm.faces.ensure_lookup_table()
    for i in range(0, 400, 7):
        bm.faces[i].select_set(True)
    bmesh.update_edit_mesh(active().data)
    bpy.ops.ed.undo_push(message="select")
    yield from wait_settled()

    # Subdivide by real input: the viewport's context menu, accelerator S
    yield from click(700, 400, 'RIGHTMOUSE')
    yield from drawn("viewport", "the context menu drawn")
    before = last_op()
    key('S', 700, 400)
    yield from op_ran(before, "S in the context menu to run an operator")
    assert bpy.context.window_manager.operators[-1].bl_idname == "MESH_OT_subdivide"
    yield from wait_settled()  # the table caught up with the new topology
    ok, info = consistent()
    assert ok, f"after Subdivide: {info}"
    faces1 = len(bmesh.from_edit_mesh(active().data).faces)

    # the Adjust Last Operation panel (bottom left of the viewport): expand it, then Number of Cuts' right arrow
    yield from drawn("viewport", "the redo panel drawn")
    hud = region(view3d(), 'HUD')
    small = hud.height
    yield from click(hud.x + 30, hud.y + hud.height - 12)
    yield from wait_until(lambda: region(view3d(), 'HUD').height > small, "the redo panel expanded")
    yield from drawn("viewport")
    shot("redo_panel_open")
    hud = region(view3d(), 'HUD')
    n = restores()  # the redo panel re-runs the same operator (no new one): undo, then run again
    yield from click(hud.x + hud.width - 15, hud.y + hud.height - 43)
    yield from wait_until(lambda: restores() > n, "the redo panel to re-run Subdivide (its undo)")
    yield from wait_settled()  # the table caught up with the re-run
    shot("redo_panel_cuts2")
    assert bpy.context.window_manager.operators[-1].properties.number_cuts == 2, "the redo panel did not re-run"
    assert len(bmesh.from_edit_mesh(active().data).faces) > faces1
    ok, info = consistent()
    assert ok, f"after the redo panel re-run: {info}"

    # a swatch select right after: exactly the faces whose every corner has the colour, no exception
    yield from click(*CLOSE)
    yield from wait_settled()
    yield from drawn()
    t = table.get()
    sw = [s for s in vx.shown_swatches()]
    x, y = swatch_xy(1)
    before = last_op()
    yield from click(x - icon_dx(), y)
    yield from op_ran(before, "the swatch's select button (Select By Color)")
    u8 = colours()
    rgb = tuple(round(c * 255) for c in sw[1].color)
    hit = (u8[:, :3] == rgb).all(axis=1)
    bm = bmesh.from_edit_mesh(active().data)
    starts = np.cumsum([0] + [len(f.loops) for f in bm.faces][:-1])
    want = np.logical_and.reduceat(hit, starts)
    assert (np.array([f.select for f in bm.faces]) == want).all(), "swatch select after the re-run"

    # a picker drag right after: recolours exactly that colour's corners
    bpy.ops.ed.undo_push(message="base")
    base = colours()
    k = 2
    rgb = tuple(round(c * 255) for c in sw[k].color)
    mine = (base[:, :3] == rgb).all(axis=1)
    c = yield from open_picker(k)
    yield from drag([(c[0] + dx, c[1] + dy) for dx, dy in WHEEL])
    yield from wait_until(push_done, "the drag's undo push")
    now = colours()
    assert (now[~mine] == base[~mine]).all(), "the drag touched other colours"
    assert (now[mine][:, :3] != rgb).any() and (now[mine] == now[mine][0]).all(), "the drag missed its corners"
    yield from close_picker()
    yield from wait_settled()  # the rescan after the drag (once the live edit is FREEZE old)
    ok, info = consistent()
    assert ok, f"after the drag: {info}"
    print("redo panel re-run: table follows; select and drag act on the right corners")
start(scenario)
