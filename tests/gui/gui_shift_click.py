"""Real clicks on swatch select buttons, in the grid and in the scrolling list: a click selects that colour's faces,
Shift+click adds another colour's (additive), and every click starts from exact matching: HSV Tolerance and Ignore
flags left in the operator's last-used values (what a redo-panel change stored in v3.5.3) are not carried over.
Run in both panel locations (VX_LOCATION=TOOLS / NPANEL)."""
import os
import sys

import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *


def faces_of(rgb):
    """Faces whose every corner has this colour (exact match, tolerance 0)."""
    import bmesh
    ob = bpy.context.view_layer.objects.active
    bm = bmesh.from_edit_mesh(ob.data)
    lay = bm.loops.layers.color[ob.data.color_attributes.active_color.name]
    return np.array([all(tuple(round(c * 255) for c in l[lay][:3]) == rgb for l in f.loops) for f in bm.faces])


def selected():
    import bmesh
    return np.array([f.select for f in bmesh.from_edit_mesh(bpy.context.view_layer.objects.active.data).faces])


def click(x, y):
    """Click a select button; wait until its operator ran."""
    before = last_op()
    move(x, y); yield PACE
    press(x, y); yield PACE
    release(x, y)
    yield from op_ran(before, f"the select button at {x, y} (Select By Color)")


def on_screen(*colours):
    """Wait until the panel shows these swatch colours on screen (check() finds its buttons by them)."""
    yield from drawn()
    yield from wait_until(lambda: all(find_swatch(c) for c in colours), f"swatches {colours} on screen")


def check(a, b):
    """Swatch a by plain click, swatch b by Shift+click; colours are found on screen."""
    last = bpy.context.window_manager.operator_properties_last("vertx_artist.select_by_color")
    last.ignore_hue, last.hsv_tolerance = True, 0.3
    yield from click(*select_button_xy(a))
    op = bpy.context.window_manager.operators[-1]
    assert op.bl_idname == "VERTX_ARTIST_OT_select_by_color" and not op.properties.additive
    assert not op.properties.ignore_hue and round(op.properties.hsv_tolerance, 6) == 0.0001, "settings carried over"
    assert (selected() == faces_of(a)).all(), f"click on {a}"
    before = last_op()
    bxy = select_button_xy(b)  # found now: once b is clicked, the Active Color row shows it too
    yield from shift_click(*bxy)
    yield from op_ran(before, "Shift+click on a select button")
    op = bpy.context.window_manager.operators[-1]
    assert op.properties.additive, "Shift+click was not additive"
    assert (selected() == (faces_of(a) | faces_of(b))).all(), f"Shift+click on {b}"
    yield from click(*bxy)  # Shift released: replaces again
    assert not bpy.context.window_manager.operators[-1].properties.additive
    assert (selected() == faces_of(b)).all()


def scenario():
    yield from setup_panel()
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    sws = lambda: [tuple(round(c * 255) for c in s.color) for s in vx.shown_swatches()]
    bpy.ops.mesh.select_all(action='DESELECT')
    yield from wait_settled()
    c = sws()
    yield from on_screen(c[2], c[5])
    yield from check(c[2], c[5])  # the grid (not the first swatch: the Active Color row shows that one)
    many_colours(300)
    yield from wait_settled()
    assert vx.mod("ui").list_rows(bpy.context.window_manager.vertx_swatches)
    c = sws()
    yield from on_screen(c[6], c[13])
    yield from check(c[6], c[13])  # the scrolling list
    print("click, Shift+click and defaults: ok in grid and list")
start(scenario)
