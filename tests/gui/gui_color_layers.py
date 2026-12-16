"""The Color Layers panel with real input: it draws without errors in Properties > Object Data (above Effects) in Edit
and Object Mode; in its list a double-click on a row renames that layer on the active object's mesh only (the rails
share "Main Color" with the crocodile and keep it, as does the stack's base), a click on the view toggle shows the
channel as grey, the tag menu (the tag itself, after the lock's warning, confirmed; the current tag checked) changes the
tag; each is one Ctrl+Z; Bake Alpha folds an old "<name>_alpha" layer. The list is drawn by a copy of the panel in the
sidebar (same draw code) so that its rows sit where they were measured. Saves screenshots."""
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

# run_all: TOOLS only (the test panel sets its own place)
VIEW = (700, 450)


def sidebar_copy():
    """The Color Layers panel's class, drawn in the sidebar's VXTEST tab."""
    panel = vx.mod("ui.layers").VERTX_PT_color_layers
    return type("VXTEST_PT_layers", (bpy.types.Panel,),
                dict(bl_idname="VXTEST_PT_layers", bl_label="Color Layers", bl_space_type='VIEW_3D',
                     bl_region_type='UI', bl_category="VXTEST", poll=panel.poll, draw=lambda self, c: panel.draw(self, c)))


def croc():
    return bpy.data.objects["Crocodile Ce 6/8"]


def rails():
    return bpy.data.objects["Rails"]


# Window coordinates in the sidebar copy (measured on screenshots, 1600 x 900, sidebar open on VXTEST)
ROW_Y, ROW_STEP = 900 - 133, 21  # first row, spacing
NAME_X, TAG_X, VIEW_X = 1100, 1185, 1205
ADD, REMOVE, LOCK = (1264, 900 - 127), (1264, 900 - 168), (1264, 900 - 196)
BELOW = (1165, 900 - 258)  # Bake Alpha (five rows in the list)
MENU_X, MENU_Y = 1190, {'RGBA': 900 - 157, 'RGB': 900 - 179, 'R': 900 - 201, 'A': 900 - 267}  # row 0's tag menu


def settle():
    yield from wait_settled()
    yield from drawn("viewport")


def click(x, y, ctrl=False):
    move(x, y); yield PACE
    press(x, y, ctrl=ctrl); yield PACE
    release(x, y, ctrl=ctrl); yield 0.2


def layers(ob):
    return list(ob.data.color_attributes.keys())


def tag_of(ob, name):
    return vx.mod("core.channels").get(ob.data, name)


def view_on():
    md = vx.mod("layers.views").modifier(croc())
    return md is not None and md.show_viewport


def undo_redo(check_before, check_after, what):
    """Ctrl+Z gives the state before, Ctrl+Shift+Z the state after."""
    yield from ctrl_z(*VIEW)
    yield from settle()
    assert check_before(), f"{what}: Ctrl+Z"
    yield from ctrl_z(*VIEW, redo=True)
    yield from settle()
    assert check_after(), f"{what}: Ctrl+Shift+Z"


def scenario():
    yield from setup_panel('NPANEL')
    props = next(a for a in win().screen.areas if a.type == 'PROPERTIES')
    props.spaces[0].context = 'DATA'
    LAYERS = vx.mod("ui.layers")
    errors = []
    panel_draw, item_draw = LAYERS.VERTX_PT_color_layers.draw, LAYERS.VERTX_UL_color_layers.draw_item

    def draw(self, context):
        try:
            panel_draw(self, context)
        except Exception:
            errors.append(traceback.format_exc())
            raise

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        try:
            item_draw(self, context, layout, data, item, icon, active_data, active_propname, index)
        except Exception:
            errors.append(traceback.format_exc())
            raise
    LAYERS.VERTX_PT_color_layers.draw, LAYERS.VERTX_UL_color_layers.draw_item = draw, draw_item
    bpy.utils.register_class(sidebar_copy())
    vx.activate(croc())
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.ops.vertx_artist.stack_create()
    vx.activate(croc())
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.ed.undo_push(message="setup")
    yield from drawn("viewport")
    region(view3d(), 'UI').active_panel_category = "VXTEST"
    yield from settle()
    shot("color_layers_edit")
    stack = vx.mod("stack.members").stack_of

    # rename: Ctrl+click the active row's name (a double-click does the same; simulated input cannot make one)
    yield from click(NAME_X, ROW_Y, ctrl=True)
    for ch in "hull":
        win().event_simulate(type=ch.upper(), value='PRESS', unicode=ch, x=NAME_X, y=ROW_Y)
        win().event_simulate(type=ch.upper(), value='RELEASE', x=NAME_X, y=ROW_Y)
        yield PACE
    key('RET', NAME_X, ROW_Y)
    yield from wait_until(lambda: layers(croc())[0] == "hull", "the rename")
    yield from settle()
    renamed = lambda: (layers(croc())[0] == "hull"
                       and layers(rails())[0] == stack(croc()).vertx_stack.base == "Main Color")
    assert renamed()
    yield from undo_redo(lambda: layers(croc())[0] == layers(rails())[0] == "Main Color", renamed, "rename")

    # view toggle (RGBA: alpha as grey)
    yield from click(VIEW_X, ROW_Y)
    yield from wait_until(view_on, "the view on")
    yield from settle()
    stored, shown = stored_and_shown(croc(), "hull")
    assert (shown[:, :3] == stored[:, 3:4]).all() and (shown[:, 3] == stored[:, 3]).all()
    yield from undo_redo(lambda: not view_on(), view_on, "view toggle")
    yield from click(VIEW_X, ROW_Y)
    yield from wait_until(lambda: not view_on(), "the view off")

    # the lock (its warning, confirmed), then the tag menu: A on both meshes, shown as grey at once
    yield from click(*LOCK)
    yield from wait_until(lambda: last_op() is not None, "the dialog")
    key('RET', *VIEW)
    yield from wait_until(lambda: bpy.context.scene.vertx_edit_tags, "the lock off")
    yield from settle()
    shot("color_layers_unlocked")
    yield from click(TAG_X, ROW_Y)
    yield 0.3
    shot("color_layers_tag_menu")
    yield from click(MENU_X, MENU_Y['A'])
    yield from wait_until(lambda: tag_of(croc(), "hull") == 'A', "the tag A")
    yield from settle()
    assert view_on()
    yield from undo_redo(lambda: tag_of(croc(), "hull") == 'RGBA' and not view_on(),
                         lambda: tag_of(croc(), "hull") == 'A' and view_on(), "tag")
    yield from click(TAG_X, ROW_Y)
    yield 0.3
    yield from click(MENU_X, MENU_Y['RGBA'])
    yield from wait_until(lambda: tag_of(croc(), "hull") == 'RGBA', "the tag RGBA")
    yield from settle()

    # add, remove
    n = len(layers(croc()))
    yield from click(*ADD)
    yield from wait_until(lambda: len(layers(croc())) == n + 1, "a layer added")
    yield from settle()
    assert croc().data.color_attributes.active_color_name == "Color"
    yield from click(*REMOVE)
    yield from wait_until(lambda: len(layers(croc())) == n, "the layer removed")
    yield from settle()

    # Bake Alpha of an old v3.5.3 layer "hull_alpha" (its value as grey in RGB) into "hull"
    cas = croc().data.color_attributes
    cas.new("hull_alpha", 'BYTE_COLOR', 'CORNER')
    old = vx.read_u8(croc(), "hull").copy()
    old[:, :3], old[:, 3] = 77, 255
    vx.mod("core.attrs").write_all(croc(), "hull_alpha", old)
    cas.active_color_name = "hull_alpha"
    yield from settle()
    shot("color_layers_old_alpha")
    yield from click(*BELOW)  # baked into "hull" at once, no dialog
    yield from wait_until(lambda: "hull_alpha" not in layers(croc()), "Bake Alpha")
    yield from settle()
    assert croc().data.color_attributes.active_color_name == "hull" and (vx.read_u8(croc(), "hull")[:, 3] == 77).all()

    key('TAB', *VIEW)
    yield from wait_until(lambda: bpy.context.mode == 'OBJECT', "Object Mode")
    yield from settle()
    shot("color_layers_object")
    assert not errors, errors[0]
    print("Color Layers panel: rename, view, lock, tag, add, remove, bake by real clicks: ok", flush=True)


start(scenario)
