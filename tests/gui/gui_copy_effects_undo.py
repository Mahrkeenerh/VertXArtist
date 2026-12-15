"""Real input on Copy Effects From... in Edit Mode: its dialog confirmed with Enter, Replace then Add, each one Ctrl+Z
(the effects, the gradient copy and the colours shown as before) and Ctrl+Shift+Z gives back exactly what was seen.
The source has a selection-made mask: the copies come without it."""
import os
import sys

import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

# run_all: TOOLS only (the Effects panel is in Properties; the panel location does not matter)
LAYER = "Main Color"
VIEW = (700, 450)


def croc():
    return bpy.data.objects["Crocodile Ce 6/8"]


def state():
    """(effects of the crocodile's stack as (kind, name, mask), gradient object names, colours shown)."""
    st = vx.mod("stack.members").stack_of(croc()).vertx_stack
    return ([(e.kind, e.name, e.mask) for e in st.effects],
            sorted(o.name for o in bpy.data.objects if o.vertx_gradient.core),
            vx.evaluated(croc(), LAYER).tobytes())


def check(want, what):
    got = state()
    assert got[:2] == want[:2], f"{what}: {got[:2]} != {want[:2]}"
    assert got[2] == want[2], f"{what}: the colours shown differ"


def copy_with_dialog(k, what):
    """Press `k` (Copy Effects, its dialog opens), confirm it with Enter, wait for the operator."""
    before = last_op()
    key(k, *VIEW)
    yield 0.5  # (the dialog opens: nothing to wait on from Python)
    key('RET', *VIEW)
    yield from op_ran(before, what)
    yield from wait_settled()
    yield from drawn("viewport")


def source_mesh():
    """A quad in a collection "Src" with the layer LAYER, in Edit Mode beside the crocodile."""
    me = bpy.data.meshes.new("Src")
    me.from_pydata([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [], [(0, 1, 2, 3)])
    a = me.color_attributes.new(LAYER, 'BYTE_COLOR', 'CORNER')
    a.data.foreach_set("color_srgb", np.full(16, 0.5, np.float32))
    me.color_attributes.active_color = a
    c = bpy.data.collections.new("Src")
    bpy.context.scene.collection.children.link(c)
    ob = bpy.data.objects.new("Src", me)
    c.objects.link(ob)
    return ob


def scenario():
    yield from setup_panel('TOOLS')
    draws, errors = show_effects_panel()
    members = vx.mod("stack.members")
    bpy.ops.object.mode_set(mode='OBJECT')
    src = source_mesh()
    vx.activate(src)
    bpy.ops.vertx_artist.stack_create()
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.vertx_artist.effect_add(kind='SOLID')  # (Selection Only: a mask "Mask" made from the selection)
    bpy.ops.vertx_artist.effect_add(kind='GRADIENT', selection_only=False)
    sst = members.stack_of(src).vertx_stack
    assert sst.effects[0].mask == "Mask" and sst.effects[0].mask_made
    sst.effects[0].color = (1.0, 0.0, 0.0)
    bpy.ops.object.mode_set(mode='OBJECT')
    vx.activate(croc())
    bpy.ops.vertx_artist.stack_create()
    bpy.ops.vertx_artist.effect_add(kind='SOLID', selection_only=False)
    members.stack_of(croc()).vertx_stack.effects[0].color = (0.0, 0.0, 1.0)
    bpy.ops.object.mode_set(mode='EDIT')
    bind_keys({'F5': ("vertx_artist.stack_copy", {"mode": 'REPLACE'}),
               'F6': ("vertx_artist.stack_copy", {"mode": 'ADD'})})
    bpy.ops.ed.undo_push(message="setup")  # (operators called from Python push no step)
    yield from wait_settled()
    yield from drawn("viewport")
    assert bpy.context.mode == 'EDIT_MESH'

    states = [state()]
    yield from copy_with_dialog('F5', "Copy Effects (Replace)")
    states.append(state())
    kinds = [x[0] for x in states[-1][0]]
    assert kinds == ['SOLID', 'GRADIENT'], states[-1][0]
    assert states[-1][0][0][2] == "", "a selection mask was copied"
    assert len(states[-1][1]) == 2 and states[-1][2] != states[0][2]
    yield from copy_with_dialog('F6', "Copy Effects (Add)")
    states.append(state())
    assert [x[0] for x in states[-1][0]] == ['SOLID', 'GRADIENT', 'SOLID', 'GRADIENT'] and len(states[-1][1]) == 3
    assert bpy.context.mode == 'EDIT_MESH'

    for i in (1, 0):
        yield from ctrl_z(*VIEW)
        yield from wait_settled()
        yield from drawn("viewport")
        check(states[i], f"Ctrl+Z to state {i}")
    for i in (1, 2):
        yield from ctrl_z(*VIEW, redo=True)
        yield from wait_settled()
        yield from drawn("viewport")
        check(states[i], f"Ctrl+Shift+Z to state {i}")
    yield from drawn()
    assert draws[0] > 0 and not errors, errors[:1]
    print("Copy Effects Replace / Add in Edit Mode: one undo step each, redo exact: ok", flush=True)


start(scenario)
