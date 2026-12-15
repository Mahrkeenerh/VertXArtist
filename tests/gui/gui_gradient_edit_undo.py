"""Real Ctrl+Z in a gradient path's Edit Mode: after undoing a Dissolve, a Delete or an Extrude of a path point, the
point comes back with its own stop colour (not the colour it was showing), and a percent stop after it comes back
after it; a stop colour edit and Reverse Colors are one Ctrl+Z each; after every Ctrl+Z / Ctrl+Shift+Z the gradient's nodes show exactly its stop list and Path setting,
and the model shows what it showed before."""
import os
import sys

import bmesh
import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

# run_all: TOOLS only (the panel location only moves the colour tools)
LAYER = "Main Color"
RED, GREEN, BLUE = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)


class VXTEST_OT_reverse(bpy.types.Operator):
    """The Reverse Colors button: the stop operator with the gradient handed in, as the panel does."""
    bl_idname = "vxtest.reverse"
    bl_label = "Reverse (test)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        with context.temp_override(vx_gradient=context.active_object):
            return bpy.ops.vertx_artist.stop_reverse()


class VXTEST_OT_stop_add(bpy.types.Operator):
    """The + button on the second stop's row: a percent stop after it."""
    bl_idname = "vxtest.stop_add"
    bl_label = "Add Percent Stop (test)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        with context.temp_override(vx_gradient=context.active_object):
            return bpy.ops.vertx_artist.stop_add(index=1)


def grad():
    return next(o for o in bpy.data.objects if o.vertx_gradient.core)


def state():
    """(stop list, shown colours of the crocodile), after checking that the nodes hold exactly the stop list and
    Path setting."""
    g = grad().vertx_gradient
    path = vx.mod("gradients.path")
    items, _ = path.ramp_items(vx.mod("gradients.model").stops_of(g))
    for name in ("ramp", "ramp.path"):
        el = g.core.nodes[name].color_ramp.elements
        got = [(e.position, tuple(e.color)[:3]) for e in el]
        assert len(got) == len(items) and all(abs(p - q) < 1e-6 and np.allclose(c, d, atol=1e-6)
                                              for (p, c), (q, d) in zip(got, items)), f"{name} {got} != {items}"
    assert g.core.nodes["smooth"].inputs[0].default_value == {"STRAIGHT": "Straight", "THROUGH": "Smooth",
                                                             "ROUNDED": "Rounded"}[g.path]
    stops = [(s.kind, tuple(round(c, 4) for c in s.color)) for s in g.stops]
    return stops, vx.evaluated(bpy.data.objects["Crocodile"], LAYER)


def same(a, b, what):
    assert a[0] == b[0], f"{what}: stops {a[0]} != {b[0]}"
    assert (a[1] == b[1]).all(), f"{what}: shown colours differ"


def select(which):
    """Select only path points `which` (indices in the path's order of creation) in the gradient's edit mesh."""
    me = grad().data
    bm = bmesh.from_edit_mesh(me)
    for i, v in enumerate(bm.verts):
        v.select_set(i in which)
    bm.select_flush(False)
    bmesh.update_edit_mesh(me)


def settle():
    """Evaluated and drawn (the add-on's sync runs on evaluation), nothing of the add-on's pending."""
    yield from drawn("viewport")
    yield from wait_settled()


def scenario():
    yield from setup_panel()
    bpy.utils.register_class(VXTEST_OT_reverse)
    bpy.utils.register_class(VXTEST_OT_stop_add)
    bind_keys({'F5': ("mesh.dissolve_verts", {}), 'F6': ("mesh.delete", {"type": 'VERT'}),
               'F8': ("vxtest.reverse", {}), 'F9': ("vxtest.stop_add", {})})
    gradients = vx.mod("gradients.path")
    bpy.ops.object.mode_set(mode='OBJECT')
    croc = bpy.context.view_layer.objects.active
    croc.name = "Crocodile"
    bpy.ops.vertx_artist.stack_create()
    bpy.ops.vertx_artist.effect_add(kind='GRADIENT')  # Object Mode: spans the crocodile, black (start) to white
    gob = grad()
    g = gob.vertx_gradient
    g.stops[0].color, g.stops[1].color = RED, BLUE
    me = gob.data  # a third point in the middle, pinned, green
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    a, b = bm.verts[0], bm.verts[1]
    bm.edges.remove(bm.edges[0])
    mid = bm.verts.new((a.co + b.co) / 2)
    bm.edges.new((a, mid))
    bm.edges.new((mid, b))
    mid[bm.verts.layers.float[gradients.STOP]] = 1.0
    mid[bm.verts.layers.float_vector[gradients.COLOR]] = GREEN
    bm.to_mesh(me)
    me.update()
    vx.activate(gob)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.context.tool_settings.mesh_select_mode = (True, False, False)
    bpy.ops.ed.undo_push(message="gradient with a green middle stop")
    yield from settle()
    assert state()[0] == [('PINNED', RED), ('PINNED', GREEN), ('PINNED', BLUE)], state()[0]

    # Dissolve the middle point, Delete the end point (the middle one becomes the end)
    for k, what, sel, after in (('F5', "Dissolve Vertices", {2}, [('PINNED', RED), ('PINNED', BLUE)]),
                                ('F6', "Delete Vertices", {1}, [('PINNED', RED), ('PINNED', GREEN)])):
        select(sel)
        bpy.ops.ed.undo_push(message=f"{what}: selected")
        yield from settle()
        s0 = state()
        yield from run_key(k, what)
        yield from settle()
        assert state()[0] == after, (what, state()[0])
        yield from ctrl_z()
        yield from settle()
        same(state(), s0, f"Ctrl+Z of {what}")
        yield from ctrl_z(redo=True)
        yield from settle()
        assert state()[0] == after, f"Ctrl+Shift+Z of {what}: {state()[0]}"
        yield from ctrl_z()
        yield from settle()
        same(state(), s0, f"Ctrl+Z of {what}, again")

    # extrude the end (E, Z, 0.3, Return): the new end copies the end's colour; Ctrl+Z
    select({1})
    bpy.ops.ed.undo_push(message="end selected")
    s1 = state()
    op = last_op()
    for k, ch in (('E', 'e'), ('Z', 'z'), ('ZERO', '0'), ('PERIOD', '.'), ('THREE', '3')):
        win().event_simulate(type=k, value='PRESS', unicode=ch, x=700, y=450)
        win().event_simulate(type=k, value='RELEASE', x=700, y=450)
        yield PACE
    key('RET', 700, 450)
    yield from op_ran(op, "Extrude")
    yield from settle()
    assert state()[0] == [('PINNED', RED), ('PINNED', GREEN), ('PINNED', BLUE), ('PINNED', BLUE)], state()[0]
    yield from ctrl_z()
    yield from settle()
    same(state(), s1, "Ctrl+Z of Extrude")

    # a stop colour edited in Edit Mode: one Ctrl+Z (the add-on pushes the step when the edits stop)
    g = grad().vertx_gradient
    g.stops[1].color = (1.0, 1.0, 0.0)
    yield from wait_until(push_done, "the colour edit's undo step")
    assert state()[0][1] == ('PINNED', (1.0, 1.0, 0.0))
    yield from ctrl_z()
    yield from settle()
    same(state(), s1, "Ctrl+Z of a stop colour")

    # Reverse Colors (the button): one Ctrl+Z
    yield from run_key('F8', "Reverse Colors")
    assert state()[0] == [('PINNED', BLUE), ('PINNED', GREEN), ('PINNED', RED)], state()[0]
    yield from ctrl_z()
    yield from settle()
    same(state(), s1, "Ctrl+Z of Reverse Colors")

    # a percent stop after the middle stop, the middle point dissolved (its span joins the one before); Ctrl+Z: the
    # percent stop is after the middle one again, Ctrl+Shift+Z: joined again
    yield from run_key('F9', "+ on the middle stop's row")
    yield from settle()
    select({2})
    bpy.ops.ed.undo_push(message="middle selected")
    yield from settle()
    s2 = state()
    assert [k for k, _ in s2[0]] == ['PINNED', 'PINNED', 'PERCENT', 'PINNED'], s2[0]
    yield from run_key('F5', "Dissolve Vertices")
    yield from settle()
    joined = state()
    assert [k for k, _ in joined[0]] == ['PINNED', 'PERCENT', 'PINNED'], joined[0]
    yield from ctrl_z()
    yield from settle()
    same(state(), s2, "Ctrl+Z of a Dissolve with a percent stop after the point")
    yield from ctrl_z(redo=True)
    yield from settle()
    same(state(), joined, "Ctrl+Shift+Z of it")

    # a Path setting changed in Edit Mode and a Dissolve right after it (one step, or two: the setting's own push
    # waits 0.4 s): whatever Ctrl+Z restores, nodes and model agree
    grad().vertx_gradient.path = 'ROUNDED'
    yield from run_key('F5', "Dissolve Vertices")
    yield from ctrl_z()
    yield from settle()
    state()  # (asserts the nodes hold the model)
    yield from ctrl_z(redo=True)
    state()

    # deleted in the viewport (Object Mode, Delete): out of the scene, its effect stays and shows nothing; Ctrl+Z
    # brings it back, Ctrl+Shift+Z deletes it again
    key('TAB', 700, 450)
    yield from wait_until(lambda: bpy.context.mode == 'OBJECT', "Object Mode")
    yield from settle()
    name, shown = grad().name, state()[1]
    stored = vx.read_u8(bpy.data.objects["Crocodile"], LAYER)
    yield from run_key('DEL', "Delete")
    yield from settle()
    croc = bpy.data.objects["Crocodile"]
    effects = vx.mod("stack.members").stack_of(croc).vertx_stack.effects
    assert not bpy.data.objects[name].users_collection and len(effects) == 1 and effects[0].gone()
    assert (vx.evaluated(croc, LAYER) == stored).all(), "the deleted gradient still applies"
    yield from ctrl_z()
    yield from settle()
    assert name in bpy.data.objects and grad().users_collection, "Ctrl+Z did not bring the gradient back"
    assert (vx.evaluated(bpy.data.objects["Crocodile"], LAYER) == shown).all(), "the gradient does not apply again"
    assert len(vx.mod("stack.members").stack_of(bpy.data.objects["Crocodile"]).vertx_stack.effects) == 1, "Ctrl+Z gave the gradient a second effect"
    yield from ctrl_z(redo=True)
    yield from settle()
    assert not bpy.data.objects[name].users_collection
    assert (vx.evaluated(bpy.data.objects["Crocodile"], LAYER) == stored).all()
    print("gradient path in Edit Mode: dissolve / delete / extrude / colour / reverse undone exactly; viewport delete: ok")


start(scenario)
