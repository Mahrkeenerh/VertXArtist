"""Panel draws without errors in every state, and its buttons do their job (real clicks). Saves a screenshot."""
import os
import sys

import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

LAYER = "Main Color"


def colours():
    return vx.read_u8(bpy.context.view_layer.objects.active, LAYER)


def selected_corners():
    import bmesh
    bm = bmesh.from_edit_mesh(bpy.context.view_layer.objects.active.data)
    return np.array([f.select for f in bm.faces for _ in f.loops])


def click(x, y, what):
    """Click at (x, y) and wait until the operator it runs (`what`) has run."""
    before = last_op()
    move(x, y); yield PACE
    press(x, y); yield PACE
    release(x, y)
    yield from op_ran(before, what)


def scenario():
    yield from setup_panel()
    draws, errors = watch_draws()

    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.mesh.select_random(ratio=0.3, seed=2)
    bpy.ops.ed.undo_push(message="select")  # operators run from timers push no step; Ctrl+Z below needs this one
    yield from wait_settled()
    base = colours()
    sel = selected_corners()

    yield from click(*button_xy('hue_plus'), "Hue + (adjust_hsv)")
    after = colours()
    assert (after != base).any() and (after[~sel] == base[~sel]).all(), "Hue + did not act on the selection only"
    yield from ctrl_z()
    assert (colours() == base).all() and bpy.context.mode == 'EDIT_MESH', "Ctrl+Z after a panel button"

    yield from click(*button_xy('set'), "Set Color")  # Set Color with the panel colour (white, RGB on, A off)
    after = colours()
    assert (after[sel][:, :3] == 255).all() and (after[sel][:, 3] == base[sel][:, 3]).all()
    assert (after[~sel] == base[~sel]).all()
    yield from ctrl_z()
    assert (colours() == base).all()

    yield from wait_settled()  # the table rescanned after the undo, before reading swatches
    yield from drawn()  # ... and the panel shows them
    sws = [s for s in vx.shown_swatches()]
    assert len(sws) == 7
    x, y = swatch_xy(0)
    yield from click(x - icon_dx(), y, "Select By Color")  # select-by-colour icon of the first grid swatch
    rgb = np.rint(np.array(sws[0].color) * 255).astype(np.uint8)
    hit = (base[:, :3] == rgb).all(axis=1)
    import bmesh
    bm = bmesh.from_edit_mesh(bpy.context.view_layer.objects.active.data)
    i, faces = 0, []
    for f in bm.faces:
        n = len(f.loops)
        faces.append(hit[i:i + n].all())
        i += n
    assert [f.select for f in bm.faces] == faces, "select-by-colour button"
    shot_path = shot("panel_edit_mode")

    # other states: Object Mode, no colour layer, wrong attribute type
    bpy.ops.object.mode_set(mode='OBJECT')
    yield from drawn("viewport")  # every region drawn in this state (the tool region only draws the UI in Edit Mode)
    me = bpy.data.meshes.new_from_object(bpy.context.view_layer.objects.active)
    ob = bpy.data.objects.new("plain", me)
    bpy.context.scene.collection.objects.link(ob)
    for o in bpy.context.view_layer.objects:
        o.select_set(o is ob)
    bpy.context.view_layer.objects.active = ob
    for a in list(me.color_attributes):
        me.color_attributes.remove(a)
    bpy.ops.object.mode_set(mode='EDIT')
    yield from drawn("viewport")
    bpy.ops.object.mode_set(mode='OBJECT')
    me.color_attributes.new("floaty", 'FLOAT_COLOR', 'POINT')
    bpy.ops.object.mode_set(mode='EDIT')
    yield from drawn("viewport")
    bpy.ops.object.mode_set(mode='OBJECT')
    yield from drawn("viewport")

    assert draws[0] > 10, draws
    assert not errors, errors[0]
    print("panel draws:", draws[0], "screenshot:", shot_path)
start(scenario)
