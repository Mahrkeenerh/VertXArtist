"""Real input on effects over the selection in Edit Mode, on a stack of two meshes (the crocodile in Edit Mode, a cube
in Object Mode): Add Gradient with Selection Only masks it to the selection; Ctrl+Z takes back the effect, the gradient
object and the mask; Ctrl+Shift+Z brings them back; after Ctrl+Z a new add works the same. Mask Replace and Remove
are undone the same way; Subtract on an effect without a mask also writes the cube (not in Edit Mode), and Ctrl+Z
takes that back too."""
import os
import sys

import bmesh
import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

# run_all: TOOLS only (the panel location only moves the colour tools; the Effects panel is in Properties)
LAYER = "Main Color"


def objs():
    """(crocodile, cube, stack), looked up again: an undo step reloads them."""
    croc = bpy.data.objects["Crocodile"]
    return croc, bpy.data.objects["Cube"], vx.mod("stack.members").stack_of(croc)


def state():
    croc, cube, ng = objs()
    effects = [(e.kind, e.mask, e.mask_made) for e in ng.vertx_stack.effects]
    grads = sorted(o.name for o in bpy.data.objects if o.vertx_gradient.core)
    return effects, grads, stored_and_shown(croc, LAYER), stored_and_shown(cube, LAYER)


def croc_mask(name="Mask"):
    """The alpha of the crocodile's mask layer (None: no such layer)."""
    croc = objs()[0]
    return vx.read_u8(croc, name)[:, 3] if name in croc.data.color_attributes else None


def covered():
    """Reference: corners of the selected faces (face select mode), from the bmesh."""
    bm = bmesh.from_edit_mesh(objs()[0].data)
    return np.array([f.select for f in bm.faces for _ in f.loops])


def scenario():
    yield from setup_panel()
    draws, errors = show_effects_panel()
    bind_keys({'F5': ("vertx_artist.effect_add", {"kind": 'GRADIENT', "selection_only": True}),
               'F7': ("vertx_artist.effect_remove", {}),
               'F8': ("vertx_artist.effect_mask", {"mode": 'REPLACE'}),
               'F9': ("vertx_artist.effect_mask", {"mode": 'CLEAR'}),
               'F10': ("vertx_artist.effect_mask", {"mode": 'SUBTRACT'})})
    croc = bpy.context.view_layer.objects.active
    croc.name = "Crocodile"
    me = bpy.data.meshes.new("Cube")
    me.from_pydata([(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)], [],
                   [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
    me.color_attributes.new(LAYER, 'BYTE_COLOR', 'CORNER')
    cube = bpy.data.objects.new("Cube", me)
    cube.location = (3, 0, 0)
    croc.users_collection[0].objects.link(cube)
    bpy.ops.vertx_artist.stack_create()  # from Python: no undo step of its own, hence the push below
    bpy.context.view_layer.update()
    assert objs()[2] is not None and vx.mod("stack.members").stack_of(cube) == objs()[2], "the cube joined"
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.mesh.select_all(action='DESELECT')
    bpy.ops.mesh.select_random(ratio=0.2, seed=4)
    bpy.ops.ed.undo_push(message="stack, cube, selection")
    yield from wait_settled()
    yield from drawn("viewport")
    effects0, grads0, (stored0, shown0), (cube_stored, cube_shown0) = state()
    assert effects0 == [] and grads0 == [] and (shown0 == stored0).all() and (cube_shown0 == cube_stored).all()
    on = covered()
    assert 0 < on.sum() < len(on)

    # add a gradient on the selection: masked to it
    yield from run_key('F5', "Add Effect (Gradient), Selection Only", dialog=False)  # (no question asked)
    effects, grads, (stored, shown), (_, cube_shown) = state()
    assert effects == [('GRADIENT', "Mask", True)] and len(grads) == 1 and (stored == stored0).all()
    assert (croc_mask() == np.where(on, 255, 0)).all(), "the mask is not the selection"
    assert (shown[~on] == stored[~on]).all(), "the gradient shows outside the selection"
    assert (shown[on, :3] != stored[on, :3]).any(), "the gradient shows nothing on the selection"
    assert (cube_shown == cube_stored).all() and "Mask" not in objs()[1].data.color_attributes
    yield from drawn()
    shot("mask_gradient_added")
    shown_added = shown

    # Ctrl+Z: no effect, no gradient object, no mask; Ctrl+Shift+Z: all back
    yield from ctrl_z()
    effects, grads, (stored, shown), _ = state()
    assert effects == [] and grads == [], f"Ctrl+Z left {effects} {grads}"
    assert croc_mask() is None, "Ctrl+Z left the mask attribute"
    assert (stored == stored0).all() and (shown == stored0).all() and bpy.context.mode == 'EDIT_MESH'
    assert (covered() == on).all(), "Ctrl+Z changed the selection"
    yield from ctrl_z(redo=True)
    effects, grads, (_, shown), _ = state()
    assert effects == [('GRADIENT', "Mask", True)] and len(grads) == 1 and (shown == shown_added).all(), "redo"

    # Ctrl+Z, then the same add again: same result, nothing left over from the undone one
    yield from ctrl_z()
    yield from run_key('F5', "Add Effect (Gradient) again")
    effects, grads, (_, shown), _ = state()
    assert effects == [('GRADIENT', "Mask", True)] and len(grads) == 1, (effects, grads)
    assert (croc_mask() == np.where(on, 255, 0)).all() and (shown == shown_added).all()

    # Replace with another selection, Ctrl+Z: the first mask is back
    bpy.ops.mesh.select_all(action='DESELECT')
    bpy.ops.mesh.select_random(ratio=0.1, seed=9)
    bpy.ops.ed.undo_push(message="another selection")
    on2 = covered()
    yield from run_key('F8', "Mask Replace")
    assert (croc_mask() == np.where(on2, 255, 0)).all()
    yield from ctrl_z()
    assert (croc_mask() == np.where(on, 255, 0)).all() and state()[0] == [('GRADIENT', "Mask", True)]

    # Clear, then Subtract (no mask: everywhere but the selection): the cube, not in Edit Mode, is all on
    yield from run_key('F9', "Mask Clear")
    assert state()[0] == [('GRADIENT', "", False)] and croc_mask() is None
    yield from run_key('F10', "Mask Subtract")
    effects, _, (stored, shown), (cube_stored, cube_shown) = state()
    assert effects == [('GRADIENT', "Mask", True)] and (croc_mask() == np.where(on2, 0, 255)).all()
    assert (vx.read_u8(objs()[1], "Mask")[:, 3] == 255).all() and (shown[on2] == stored[on2]).all()
    yield from ctrl_z()
    effects, _, _, (cube_stored, cube_shown) = state()
    assert effects == [('GRADIENT', "", False)] and croc_mask() is None, effects
    assert "Mask" not in objs()[1].data.color_attributes, "Ctrl+Z left the cube's mask (not in Edit Mode)"

    # remove the effect (and its gradient), then Ctrl+Z
    yield from ctrl_z()  # back to the masked gradient of the second add
    assert state()[0] == [('GRADIENT', "Mask", True)] and (croc_mask() == np.where(on, 255, 0)).all()
    yield from run_key('F7', "Remove Effect")
    assert state()[0] == [] and croc_mask() is None, "the mask outlived its effect"
    yield from ctrl_z()
    assert state()[0] == [('GRADIENT', "Mask", True)] and (croc_mask() == np.where(on, 255, 0)).all()
    yield from drawn()
    assert draws[0] > 0 and not errors, errors[:1]
    print("effects on the selection: add / Ctrl+Z / redo / add again, Replace, Clear + Subtract, remove: ok")


start(scenario)
