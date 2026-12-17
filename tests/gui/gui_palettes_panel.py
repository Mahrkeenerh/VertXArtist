"""The Color Palettes block draws without errors in both display modes (list with names, swatch grid), in Edit Mode
and Object Mode, also where its check marks cannot act (greyed out, the palettes still shown); a real click on a check
mark applies that colour to the selection, Ctrl+Z takes it back. Screenshots of each state."""
import os
import sys

import bmesh

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

LAYER = "Main Color"
COLOURS = [(240, 120, 10), (20, 170, 200), (120, 40, 200)]  # none on the crocodile; no picker hues
HEADER = {'NPANEL': (64, 93)}  # the closed Color Palettes panel's header, from the sidebar's top left


def croc():
    return bpy.data.objects["Crocodile Ce 6/8"]


def tick_xy(rgb, img):
    """Window coordinates of the check mark right of the colour field showing `rgb`."""
    x, y = find_swatch(rgb, img)
    r = region(view3d(), 'TOOLS' if LOCATION == 'TOOLS' else 'UI')
    row = img[900 - y, x:r.x + r.width].astype(int)
    right = x + np.flatnonzero(np.abs(row - np.array(rgb)).max(axis=1) <= 1).max()  # the field's right edge
    return right + 11, y


def selected_corners():
    bm = bmesh.from_edit_mesh(croc().data)
    return np.array([f.select for f in bm.faces for _ in f.loops])


def apply_by_click(rgb, img):
    base = vx.read_u8(croc(), LAYER)
    sel = selected_corners()
    before = last_op()
    x, y = tick_xy(rgb, img)
    move(x, y); yield PACE
    press(x, y); yield PACE
    release(x, y)
    yield from op_ran(before, "the check mark")
    after = vx.read_u8(croc(), LAYER)
    assert (after[sel][:, :3] == rgb).all() and (after[~sel] == base[~sel]).all(), "the check mark's colour"
    yield from ctrl_z()
    assert (vx.read_u8(croc(), LAYER) == base).all(), "Ctrl+Z after the check mark"


def all_shown(img, what):
    for rgb in COLOURS:
        assert find_swatch(rgb, img) is not None, f"{what}: {rgb} not drawn"


def scenario():
    yield from setup_panel()
    draws, errors = watch_draws()
    m = vx.mod("palettes.model")
    p = m.new("Warm")
    m.fill(p, [("Orange", np.array(COLOURS[0]) / 255), ("Teal", np.array(COLOURS[1]) / 255)])
    m.fill(m.new("Cool"), [("Violet", np.array(COLOURS[2]) / 255)])
    if LOCATION == 'NPANEL':
        x0, top = harness_origin()
        x, y = x0 + HEADER['NPANEL'][0], top - HEADER['NPANEL'][1]
        move(x, y); yield PACE
        press(x, y); yield PACE
        release(x, y); yield PACE
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.mesh.select_random(ratio=0.3, seed=4)
    bpy.ops.ed.undo_push(message="select")
    pr = vx.mod("prefs").get()
    for cols in (1, 3):
        pr.color_grid_columns = cols
        yield from wait_settled()
        img = yield from fresh_screen()
        all_shown(img, f"Edit Mode, {cols} columns")
        shot(f"palettes_edit_{cols}")
        yield from apply_by_click(COLOURS[1], img)
        yield from wait_settled()

    bpy.ops.object.mode_set(mode='OBJECT')
    vx.activate(croc())
    yield from wait_settled()
    img = yield from fresh_screen()
    all_shown(img, "Object Mode")
    assert vx.mod("ui.palettes").VERTX_UL_palette.can  # (what the panel last drew its check marks with)
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    yield from wait_settled()
    img = yield from fresh_screen()
    all_shown(img, "Object Mode, nothing selected")
    assert not vx.mod("ui.palettes").VERTX_UL_palette.can
    shot("palettes_object_none")
    pr.color_grid_columns = 1
    yield from drawn()
    assert draws[0] > 0 and not errors, errors[:1]
    print("palettes panel: list and grid, Edit and Object Mode, check mark by click: ok", flush=True)


def harness_origin():
    import harness
    return harness._origin()


start(scenario)
