"""Real clicks on the first-run buttons: bare meshes in Edit Mode -> "Add Color Layer" -> swatches appear, solid
shading shows attribute colours, Ctrl+Z takes it back; a float point layer -> "Convert to Byte Color"."""
import os
import sys

import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

# run_all: TOOLS only (LAYOUT has no 'first_run' offset for the sidebar)


def screen_has(img, rgb, x0, y0, x1, y1, tol=2, need=40):
    """Screenshot `img` (see screen()) has at least `need` pixels of `rgb` in that window rectangle."""
    img = img[900 - y1:900 - y0, x0:x1].astype(int)
    return int((np.abs(img - rgb).max(axis=2) <= tol).sum()) >= need


def click_button(what):
    """Click the first-run button; wait until its operator (`what`) ran and the table caught up."""
    op = last_op()
    move(*button_xy('first_run')); yield PACE
    press(*button_xy('first_run')); release(*button_xy('first_run'))
    yield from op_ran(op, what)
    yield from wait_settled()


def bare_parts(n, make=None):
    """n cubes without colour layers (or with `make` applied), in Edit Mode together; the crocodile left out."""
    bpy.ops.object.mode_set(mode='OBJECT')
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    obs = []
    for i in range(n):
        me = bpy.data.meshes.new(f"part{i}")
        import bmesh
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1.0)
        bm.to_mesh(me)
        ob = bpy.data.objects.new(f"Part{i}", me)
        ob.location = (2 * i, -3, 1)
        bpy.context.scene.collection.objects.link(ob)
        ob.select_set(True)
        if make:
            make(ob)
        obs.append(ob)
    bpy.context.view_layer.objects.active = obs[0]
    bpy.ops.object.mode_set(mode='EDIT')
    return obs


def scenario():
    yield from setup_panel()
    obs = bare_parts(3)
    shading = view3d().spaces.active.shading
    shading.type, shading.color_type = 'SOLID', 'MATERIAL'
    bpy.ops.ed.undo_push(message="bare")
    yield from wait_settled()
    yield from drawn()
    shot("first_run_bare")
    yield from click_button("Add Color Layer")  # red, in the header box
    assert all([a.name for a in o.data.color_attributes] == ["Color"] for o in obs), "button did not add the layers"
    assert shading.color_type == 'VERTEX', "solid shading not switched to attribute colours"
    assert [s.src for s in vx.shown_swatches()] == [0xFFFFFF]
    x, y = swatch_xy(0)
    img = yield from fresh_screen()
    assert screen_has(img, (255, 255, 255), x - 15, y - 5, x + 15, y + 5, need=20), "white swatch not on screen"
    shot("first_run_added")
    yield from ctrl_z()
    assert bpy.context.mode == 'EDIT_MESH' and all(len(o.data.color_attributes) == 0 for o in obs), "Ctrl+Z"

    # a float point layer on two parts: Convert
    def float_point(ob):
        a = ob.data.color_attributes.new("Paint", 'FLOAT_COLOR', 'POINT')
        a.data.foreach_set("color", np.tile([0.5, 0.1, 0.02, 1.0], len(ob.data.vertices)).astype(np.float32))
        ob.data.color_attributes.active_color = a
    obs = bare_parts(2, float_point)
    yield from wait_settled()
    yield from drawn()
    shot("first_run_float")
    yield from click_button("Convert 'Paint' to Byte Color")  # same place
    for o in obs:
        a = o.data.color_attributes["Paint"]
        assert (a.data_type, a.domain) == ('BYTE_COLOR', 'CORNER') if not o.data.is_editmode else \
            vx.mod("core.attrs").usable(a), "button did not convert"
    t = vx.mod("core.table").get()
    assert len(t.scans) == 2 and len(t.entries) == 1, (len(t.scans), [e.rgb for e in t.entries])
    shot("first_run_converted")
    print("first run: add + undo + convert by real clicks; swatch on screen")
start(scenario)
