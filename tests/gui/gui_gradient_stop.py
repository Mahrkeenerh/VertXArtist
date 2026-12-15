"""Real input on a gradient's path: grab its end point in Edit Mode (G, mouse, click) and the model's colours follow,
equal to an independent projection onto the moved path; Ctrl+Z puts point and colours back."""
import os
import sys

import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

# run_all: TOOLS only (the panel location only moves the colour tools)
LAYER = "Main Color"


def path_points(gob):
    """(start, end) of a two-point gradient path in world space, read from its edit mesh."""
    import bmesh
    bm = bmesh.from_edit_mesh(gob.data)
    start = bm.verts.layers.float["vx_start"]
    m = np.array(gob.matrix_world)
    co = {v[start] > 0.5: m[:3, :3] @ np.array(v.co[:]) + m[:3, 3] for v in bm.verts}
    return co[True], co[False]


def expected(ob, gob):
    """Black-to-white gradient multiplied over the stored colours at full strength, in display space: each corner's
    vertex projected onto the path gives t."""
    a, b = path_points(gob)
    m = np.array(ob.matrix_world)
    co = np.array([v.co[:] for v in ob.data.vertices]) @ m[:3, :3].T + m[:3, 3]
    cv = np.array([lp.vertex_index for lp in ob.data.loops])
    t = np.clip((co - a) @ (b - a) / ((b - a) @ (b - a)), 0, 1)[cv][:, None]
    return np.rint(vx.read_u8(ob, LAYER)[:, :3] / 255 * t * 255).astype(int)


def scenario():
    yield from setup_panel()
    import bmesh
    members = vx.mod("stack.members")
    bpy.ops.object.mode_set(mode='OBJECT')
    ob = bpy.context.view_layer.objects.active
    bpy.ops.vertx_artist.stack_create()
    bpy.ops.vertx_artist.effect_add(kind='GRADIENT')  # Object Mode, the crocodile selected: spans the crocodile
    gob = members.stack_of(ob).vertx_stack.effects[0].gradient
    vx.activate(gob)
    bpy.ops.object.mode_set(mode='EDIT')
    bm = bmesh.from_edit_mesh(gob.data)
    end = bm.verts.layers.float["vx_start"]
    for v in bm.verts:
        v.select_set(v[end] < 0.5)  # the end (white, top)
    bm.select_flush(True)
    bmesh.update_edit_mesh(gob.data)
    bpy.ops.ed.undo_push(message="gradient end selected")
    yield from drawn("viewport")
    before = vx.evaluated(ob, LAYER)
    d = np.abs(before[:, :3].astype(int) - expected(ob, gob))
    assert d.max() <= 1, f"as created: max byte difference {d.max()}"
    p0 = path_points(gob)

    op = last_op()
    move(700, 450); yield PACE
    key('G', 700, 450); yield PACE
    for x, y in ((720, 440), (760, 420), (800, 400)):
        move(x, y); yield PACE
    press(800, 400); yield PACE
    release(800, 400)
    yield from op_ran(op, "the grab (G, move, click)")
    p1 = path_points(gob)
    assert np.allclose(p1[0], p0[0]) and not np.allclose(p1[1], p0[1]), "the end point did not move"
    after = vx.evaluated(ob, LAYER)
    d = np.abs(after[:, :3].astype(int) - expected(ob, gob))
    assert d.max() <= 1, f"after the grab: max byte difference {d.max()}"
    assert (after != before).any(), "the colours did not follow"
    assert [s.kind for s in gob.vertx_gradient.stops] == ['PINNED', 'PINNED'] and not gob.vertx_gradient.error
    yield from drawn("viewport")
    shot("gradient_end_moved")

    names = ob.name, gob.name
    yield from ctrl_z()
    ob, gob = (bpy.data.objects[n] for n in names)  # (looked up again, in case the step reloaded them)
    assert np.allclose(path_points(gob)[1], p0[1]), "Ctrl+Z did not put the point back"
    assert (vx.evaluated(ob, LAYER) == before).all(), "Ctrl+Z did not put the colours back"
    print("gradient end grabbed: colours follow the path exactly; Ctrl+Z restores both")
start(scenario)
