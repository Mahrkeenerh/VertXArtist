"""Real input on the effect operators in Edit Mode: add a gradient over the selection, Ctrl+Z takes it back (effect,
gradient object and colours), Ctrl+Shift+Z brings it back; the eye hides and shows an effect, each an undo step; remove
deletes the gradient object (no dialog), Ctrl+Z brings both back. The Effects panel draws throughout."""
import os
import sys

import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

# run_all: TOOLS only (the panel location only moves the colour tools; the Effects panel is in Properties)
LAYER = "Main Color"


def active():
    """(the active mesh, its stack), looked up again: an undo step reloads them."""
    ob = bpy.context.view_layer.objects.active
    return ob, vx.mod("stack.members").stack_of(ob)


def state():
    """(effect kinds, gradient object names, stored colours, shown colours)."""
    ob, ng = active()
    stored, shown = stored_and_shown(ob, LAYER)
    return ([e.kind for e in ng.vertx_stack.effects], sorted(o.name for o in bpy.data.objects if o.vertx_gradient.core),
            stored, shown)


def scenario():
    yield from setup_panel()
    members = vx.mod("stack.members")
    draws, errors = show_effects_panel()
    bind_keys({'F5': ("vertx_artist.effect_add", {"kind": 'GRADIENT'}),
               'F6': ("vertx_artist.effect_eye", {"index": 0}),
               'F7': ("vertx_artist.effect_remove", {})})
    bpy.ops.vertx_artist.stack_create()  # from Python: no undo step of its own, hence the push below
    ob, ng = active()
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.mesh.select_random(ratio=0.2, seed=4)
    bpy.ops.ed.undo_push(message="stack, selection")
    yield from wait_settled()
    yield from drawn("viewport")
    kinds0, grads0, stored0, shown0 = state()
    assert kinds0 == [] and grads0 == [] and (shown0 == stored0).all()
    sel = vx.mod("core.table").get().scans[ob.data.session_uid].sel.copy()

    # add a gradient in Edit Mode, then Ctrl+Z
    yield from run_key('F5', "Add Effect (Gradient)")
    kinds, grads, stored, shown = state()
    assert kinds == ['GRADIENT'] and len(grads) == 1 and (stored == stored0).all()
    assert (shown[:, :3] != stored[:, :3]).any(), "the new gradient shows nothing"
    assert members.modifier(ob).show_in_editmode and bpy.context.mode == 'EDIT_MESH'
    yield from drawn()
    shot("effects_gradient_added")
    yield from ctrl_z()
    kinds, grads, stored, shown = state()
    assert kinds == [] and grads == [], f"Ctrl+Z left {kinds} {grads}"
    assert (stored == stored0).all() and (shown == stored0).all() and bpy.context.mode == 'EDIT_MESH'
    assert (vx.mod("core.table").get().scans[active()[0].data.session_uid].sel == sel).all(), "Ctrl+Z changed the selection"
    yield from ctrl_z(redo=True)
    kinds, grads, _, shown_redo = state()
    assert kinds == ['GRADIENT'] and len(grads) == 1 and (shown_redo[:, :3] != stored0[:, :3]).any(), "redo"

    # the eye: hidden shows the stored colours exactly; each click is a step
    yield from run_key('F6', "the eye (effect_eye)")
    _, _, stored, shown = state()
    assert not active()[1].vertx_stack.effects[0].visible and (shown == stored).all()
    assert not members.modifier(active()[0]).show_in_editmode  # nothing shown: off in Edit Mode
    yield from run_key('F6', "the eye again")
    assert active()[1].vertx_stack.effects[0].visible and (state()[3] == shown_redo).all()
    yield from ctrl_z()
    assert not active()[1].vertx_stack.effects[0].visible and (state()[3] == stored0).all(), "Ctrl+Z of the eye"
    yield from ctrl_z(redo=True)
    assert active()[1].vertx_stack.effects[0].visible

    # remove: the effect and its gradient object go
    gname = state()[1][0]
    yield from run_key('F7', "Remove Effect")
    kinds, grads, stored, shown = state()
    assert kinds == [] and gname not in grads and gname not in bpy.data.objects and (shown == stored0).all()
    yield from ctrl_z()
    kinds, grads, _, shown = state()
    assert kinds == ['GRADIENT'] and grads == [gname] and (shown == shown_redo).all(), "Ctrl+Z of the remove"
    yield from drawn()
    assert draws[0] > 0 and not errors, errors[:1]
    print("effects in Edit Mode: add / Ctrl+Z / redo, eye, remove: ok")
start(scenario)
