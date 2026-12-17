"""Real input on Bake: in Object Mode (no hidden effect: no dialog) the stack's result lands in "Baked", the active
layer, and the stack goes off; one Ctrl+Z takes it all back, Ctrl+Shift+Z brings it back. In Edit Mode with a hidden
effect the dialog asks All / Only Visible (Enter: All); one Ctrl+Z takes the new layer away and switches the stack
on again, redo brings it back. The Effects panel draws throughout."""
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

# run_all: TOOLS only (the Effects panel is in Properties)
LAYER = "Main Color"


def active():
    """(the active mesh, its stack), looked up again: an undo step reloads them."""
    ob = bpy.context.view_layer.objects.active
    return ob, vx.mod("stack.members").stack_of(ob)


def state():
    """(stack on, "Baked" bytes or None, active layer name, base bytes)."""
    ob, ng = active()
    cas = ob.data.color_attributes
    return (ng.vertx_stack.enabled, vx.read_u8(ob, "Baked") if "Baked" in cas else None, cas.active_color_name,
            vx.read_u8(ob, LAYER))


def scenario():
    yield from setup_panel()
    draws, errors = show_effects_panel()
    bind_keys({'F8': ("vertx_artist.stack_bake", {})})
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.ops.vertx_artist.stack_create()  # from Python: no undo step of its own, hence the push below
    bpy.ops.vertx_artist.effect_add(kind='SOLID')
    ob, ng = active()
    ng.vertx_stack.effects[0].color = (0.9, 0.3, 0.1)
    ng.vertx_stack.effects[0].strength = 0.6
    bpy.ops.ed.undo_push(message="stack")
    yield from wait_settled()
    yield from drawn("viewport")
    on0, baked0, layer0, base0 = state()
    assert on0 and baked0 is None and layer0 == LAYER
    want = vx.evaluated(ob, LAYER)

    # Object Mode
    yield from run_key('F8', "Bake (Object Mode)", dialog=False)
    on, baked, layer, base = state()
    assert not on and layer == "Baked" and (baked == want).all() and (base == base0).all()
    yield from drawn()
    shot("bake_object_mode")
    yield from ctrl_z()
    on, baked, layer, base = state()
    assert on and baked is None and layer == LAYER and (base == base0).all(), "Ctrl+Z of the bake"
    yield from ctrl_z(redo=True)
    on, baked1, layer, _ = state()
    assert not on and layer == "Baked" and (baked1 == want).all(), "redo of the bake"

    # Edit Mode, a hidden effect: the dialog. No "Baked" yet: the bake makes it there
    ob, ng = active()
    ob.data.color_attributes.remove(ob.data.color_attributes["Baked"])
    ob.data.color_attributes.active_color_name = LAYER
    bpy.ops.object.mode_set(mode='EDIT')
    ob, ng = active()
    st = ng.vertx_stack
    st.enabled = True
    st.effects[0].color = (0.1, 0.4, 0.9)
    bpy.ops.vertx_artist.effect_add(kind='SOLID', selection_only=False)
    bpy.ops.vertx_artist.effect_eye(index=1)
    bpy.ops.ed.undo_push(message="edit mode, a hidden effect")
    yield from wait_settled()
    yield from run_key('F8', "Bake (Edit Mode, All)", dialog=True)
    on, baked2, layer, _ = state()
    assert not on and layer == "Baked" and (baked2 != baked1).any() and bpy.context.mode == 'EDIT_MESH'
    assert not active()[1].vertx_stack.effects[1].visible
    yield from ctrl_z()
    on, baked, layer, _ = state()
    assert on and baked is None and layer == LAYER and bpy.context.mode == 'EDIT_MESH', "Ctrl+Z (Edit Mode)"
    yield from ctrl_z(redo=True)
    on, baked, _, _ = state()
    assert not on and (baked == baked2).all(), "redo of the Edit Mode bake"
    yield from drawn()
    assert draws[0] > 0 and not errors, errors[:1]
    print("bake in Object and Edit Mode: one Ctrl+Z each, redo: ok")


start(scenario)
