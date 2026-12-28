"""Modal operators. A pass-through one that some add-ons keep running for good must not hold back the undo push of a
swatch edit (one Ctrl+Z undoes the edit alone) nor the Color Space's points joining Edit Mode. During a real Grab of a
vertex, also one held still, nothing reads the whole mesh: no rescan, no mask check of the Effects panel; both catch up
after it."""
import os
import sys

import bmesh

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

LAYER = "Main Color"


class VXTEST_OT_background(bpy.types.Operator):
    bl_idname = "vxtest.background"
    bl_label = "Background"

    def invoke(self, context, event):
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        return {'PASS_THROUGH'}


def croc():
    return bpy.context.view_layer.objects.active


def n_selected():
    return sum(f.select for f in bmesh.from_edit_mesh(croc().data).faces)


def scenario():
    yield from setup_panel()
    undo, table, masks = vx.mod("core.undo"), vx.mod("core.table"), vx.mod("stack.masks")
    view = vx.mod("reduce.view")
    draws, errors = show_effects_panel()

    # --- Grab: an effect with an RGBA mask layer, so that the panel checks the mask
    bpy.ops.vertx_artist.stack_create()
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.vertx_artist.effect_add(kind='SOLID')
    e = vx.mod("stack.members").stack_of(croc()).vertx_stack.effects[0]
    assert e.mask
    bpy.ops.mesh.select_all(action='DESELECT')
    bm = bmesh.from_edit_mesh(croc().data)
    bm.faces.ensure_lookup_table()
    bm.faces[0].select_set(True)
    bmesh.update_edit_mesh(croc().data)
    calls = {"rescan": 0, "mask": 0}

    def counted(module, name, key_):
        fn = getattr(module, name)

        def wrapped(*args, **kw):
            calls[key_] += 1
            return fn(*args, **kw)
        setattr(module, name, wrapped)
    counted(table, "build", "rescan")
    counted(masks, "_in_rgb", "mask")
    yield from wait_settled()
    yield from drawn()
    calls.update(rescan=0, mask=0)
    n = draws[0]
    move(700, 450); yield PACE
    key('G', 700, 450)
    yield from wait_until(lambda: any(w.modal_operators for w in bpy.context.window_manager.windows), "Grab running")
    for i in range(10):
        move(700 + 4 * i, 450); yield PACE
    yield 0.6  # held still, longer than table.QUIET: must NOT rescan
    assert draws[0] > n, "the Effects panel was not redrawn: nothing tested"
    assert calls == {"rescan": 0, "mask": 0}, f"whole-mesh reads during a Grab: {calls}"
    press(736, 450); yield PACE
    release(736, 450)
    yield from wait_until(lambda: calls["rescan"] and calls["mask"], "the rescan and the mask check after the Grab")
    yield from wait_settled()

    # --- a background modal: the swatch edit still gets its own undo step
    bpy.utils.register_class(VXTEST_OT_background)
    with bpy.context.temp_override(**undo.view3d_override()):
        bpy.ops.vxtest.background('INVOKE_DEFAULT')
    assert len(win().modal_operators) == 1
    bpy.ops.mesh.select_all(action='DESELECT')
    bpy.ops.ed.undo_push(message="deselect")
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.ed.undo_push(message="select all")
    yield from wait_settled()
    before, n = vx.read_u8(croc(), LAYER), n_selected()
    assert n
    bpy.context.window_manager.vertx_swatches[2].color = (0.1, 0.9, 0.3)
    yield from wait_until(push_done, "the undo push with a background modal operator running")
    assert (vx.read_u8(croc(), LAYER) != before).any()
    yield from ctrl_z()
    assert (vx.read_u8(croc(), LAYER) == before).all(), "Ctrl+Z did not undo the swatch edit"
    assert n_selected() == n, "Ctrl+Z also undid the step before the swatch edit"

    # --- and the Color Space's points join on Tab
    yield from wait_settled()
    move(700, 450); yield PACE
    key('TAB', 700, 450)
    yield from wait_until(lambda: bpy.context.mode == 'OBJECT', "Object Mode")
    bpy.ops.vertx_artist.color_space()
    yield from wait_settled()
    key('TAB', 700, 450)
    yield from wait_until(view.joined, "the Color Space's points in Edit Mode")
    assert not errors, errors
start(scenario)
