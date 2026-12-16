"""Real input on a gradient's path in Edit Mode: its end point selected, a click on Set Color's check mark colours the
end stop (the point and the stack follow); one Ctrl+Z gives the old colour back, redo the new one. The panel shows
Set Color alone."""
import os
import sys

import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

LAYER = "Main Color"


def scenario():
    yield from setup_panel()
    import bmesh
    members = vx.mod("stack.members")
    draws, errors = watch_draws()
    bpy.ops.object.mode_set(mode='OBJECT')
    ob = bpy.context.view_layer.objects.active
    bpy.ops.vertx_artist.stack_create()
    bpy.ops.vertx_artist.effect_add(kind='GRADIENT')  # black to white, multiply
    gob = members.stack_of(ob).vertx_stack.effects[0].gradient
    names = ob.name, gob.name
    vx.activate(gob)
    bpy.ops.object.mode_set(mode='EDIT')
    bm = bmesh.from_edit_mesh(gob.data)
    end = bm.verts.layers.float["vx_start"]
    for v in bm.verts:
        v.select_set(v[end] < 0.5)  # the end
    bm.select_flush(True)
    bmesh.update_edit_mesh(gob.data)
    bpy.ops.ed.undo_push(message="gradient end selected")
    bpy.context.window_manager.vertx_settings.color = (1.0, 0.5, 0.0)
    yield from wait_settled()  # (the table follows the scope change: no swatches for a path)
    yield from drawn()
    shot("gradient_set_color_panel")
    assert not bpy.ops.vertx_artist.adjust_hsv.poll(), "HSV Adjust offered on a gradient's path"
    assert not vx.shown_swatches(), [tuple(s.color) for s in vx.shown_swatches()]
    stops = lambda: [tuple(round(c, 4) for c in s.color) for s in bpy.data.objects[names[1]].vertx_gradient.stops]
    shown = lambda: vx.evaluated(bpy.data.objects[names[0]], LAYER)
    before, before_shown = stops(), shown()
    assert before == [(0.0, 0.0, 0.0), (1.0, 1.0, 1.0)], before

    op = last_op()
    x, y = button_xy('set')
    move(x, y); yield PACE
    press(x, y); release(x, y)
    yield from op_ran(op, "Set Color")
    after, after_shown = stops(), shown()
    assert after == [(0.0, 0.0, 0.0), (1.0, 0.5, 0.0)], after
    assert (after_shown != before_shown).any(), "the stack did not follow"
    yield from ctrl_z()
    assert bpy.context.mode == 'EDIT_MESH' and stops() == before, f"one Ctrl+Z: {stops()}"
    assert (shown() == before_shown).all(), "Ctrl+Z did not put the colours back"
    yield from ctrl_z(redo=True)
    assert stops() == after and (shown() == after_shown).all(), "redo did not bring the stop colour back"
    assert not errors, errors[0]


start(scenario)
