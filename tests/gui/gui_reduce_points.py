"""Reduce Colors, picking points in Edit Mode, simulated input on the crocodile, two viewports (the crocodile on the
left with the panel, the Color Space isolated on the right): Show Color Space clicked in Edit Mode puts the dots into
the Edit Mode session (one Ctrl+Z); Blender's own click, Shift click (vertex select mode) and box select pick dots on
the right, always whole, while the crocodile's selection, the active object, the selected objects and the select mode
stay; a slider keeps the picks; Set Color (the header's check mark) gives the picked colours one colour on the
selection and the dots follow, the new colour picked; leaving Edit Mode takes the dots out (unselected, unselectable,
hidden); Enable Color Selection joins them again; turning the Color Space off while joined leaves the crocodile in Edit Mode as
it was. Every step is one Ctrl+Z and comes back with redo, the dots whole. Screenshots of the panel's points line and
the dots in Edit Mode (their colours in front, the picked ones ringed in orange)."""
import os
import sys

import bmesh
from bpy_extras import view3d_utils

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness
from harness import *

LAYER = "Main Color"
# Offsets (dx, dy) from the colour UI region's top left, measured on screenshots of the crocodile in Edit Mode with
# Manual open and the Color Space shown (as gui_reduce.py's).
POS = {'TOOLS': dict(value=(81, 446), space=(139, 585), points=(215, 614)),
       'NPANEL': dict(value=(75, 415), space=(124, 542), points=(189, 568))}


def xy(name):
    r = region(PANEL[0], 'TOOLS' if LOCATION == 'TOOLS' else 'UI')
    dx, dy = POS[LOCATION][name]
    return r.x + dx, r.y + r.height - dy


def click_at(x, y):
    move(x, y); yield PACE
    press(x, y); yield PACE
    release(x, y); yield PACE


def run(name, what):
    before = last_op()
    yield from click_at(*xy(name))
    yield from op_ran(before, what)


def type_value(name, text):
    names = "ZERO ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT NINE".split()
    x, y = xy(name)
    yield from click_at(x, y)
    key('A', x, y, ctrl=True); yield PACE
    for ch in text:
        win().event_simulate(type=names[int(ch)], value='PRESS', unicode=ch, x=x, y=y)
        win().event_simulate(type=names[int(ch)], value='RELEASE', x=x, y=y)
        yield PACE
    key('RET', x, y); yield PACE


def croc():
    return bpy.data.objects["Crocodile Ce 6/8"]


def colours():
    return vx.read_u8(croc(), LAYER)


def model_state():
    """What picking must never change: active object, selected objects, select mode, the crocodile's face selection."""
    sel = [f.select for f in bmesh.from_edit_mesh(croc().data).faces] if croc().mode == 'EDIT' else None
    return (bpy.context.view_layer.objects.active.name, sorted(o.name for o in bpy.context.selected_objects),
            tuple(bpy.context.tool_settings.mesh_select_mode), croc().mode, sel)


def dots_view():
    return next(a for a in win().screen.areas if a.type == 'VIEW_3D' and a != PANEL[0])


PANEL = [None]  # the 3D View with the colour UI (the one split): harness.view3d() is pointed at it


def dot_xy(view, i):
    """Window coordinates of dot i in the dots' viewport."""
    me = view.mesh()
    bm = bmesh.from_edit_mesh(me)
    bm.verts.ensure_lookup_table()
    c = bm.verts[3 * i].co
    area = dots_view()
    r = region(area, 'WINDOW')
    p = view3d_utils.location_3d_to_region_2d(r, area.spaces.active.region_3d, view.dots_object().matrix_world @ c)
    return r.x + int(p.x), r.y + int(p.y)


def whole(view):
    """Every dot picked whole (its three vertices, edges and its face) or not at all."""
    bm = bmesh.from_edit_mesh(view.mesh())
    return all(len({f.select, *(v.select for v in f.verts), *(e.select for e in f.edges)}) == 1 for f in bm.faces)


def in_model_view():
    """A point in the crocodile's viewport, clear of its panel (tool region on the left, or sidebar on the right)."""
    r = region(PANEL[0], 'WINDOW')
    return r.x + (r.width - 150 if LOCATION == 'TOOLS' else 120), r.y + r.height // 3


def scenario():
    yield from setup_panel()
    view = vx.mod("reduce.view")
    s = lambda: bpy.context.scene.vertx_reduce
    draws, errors = watch_draws()
    reduce_draw = vx.mod("ui").reduce.draw_reduce

    def counted(*args, **kw):
        try:
            return reduce_draw(*args, **kw)
        except Exception:
            errors.append(traceback.format_exc())
            raise
    vx.mod("ui").reduce.draw_reduce = counted
    bpy.context.window_manager.vertx_reduce_manual = True
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.mesh.select_all(action='SELECT')
    bm = bmesh.from_edit_mesh(croc().data)
    for f in bm.faces:
        f.select = f.index % 3 != 0  # a selection of the crocodile's own, which picking must leave alone
    bmesh.update_edit_mesh(croc().data)
    left = view3d()
    with bpy.context.temp_override(window=win(), area=left, region=region(left, 'WINDOW')):
        bpy.ops.screen.area_split(direction='VERTICAL', factor=0.5)
    PANEL[0] = left
    harness.view3d = lambda: left  # (the harness's helpers find the colour UI's region through it)
    bpy.ops.ed.undo_push(message="select")
    yield from wait_settled()
    yield from drawn()
    assert abs(region(left, 'TOOLS' if LOCATION == 'TOOLS' else 'UI').width - (TOOLS_WIDTH if LOCATION == 'TOOLS'
                                                                                 else region(left, 'UI').width)) <= 2
    base, state = colours(), model_state()

    def isolate():
        area = dots_view()
        if not view.isolated(win(), area):
            view.isolate(win(), area, True)
            area.spaces.active.show_region_toolbar = False
        yield from drawn("viewport")

    def same_model(what):
        assert model_state() == state, (what, model_state()[:4], state[:4])

    def undo_redo(before, after, what):
        yield from ctrl_z()
        yield from wait_settled()
        assert before(), f"Ctrl+Z of {what}"
        same_model(f"Ctrl+Z of {what}")
        assert not view.joined() or whole(view), f"Ctrl+Z of {what}: a dot picked in part"
        yield from ctrl_z(redo=True)
        yield from wait_settled()
        assert after(), f"redo of {what}"
        same_model(f"redo of {what}")
        assert not view.joined() or whole(view), f"redo of {what}: a dot picked in part"

    # --- Show Color Space in Edit Mode: the dots join, the crocodile's state stays
    yield from run('space', "Show Color Space")
    yield from wait_settled()
    assert view.joined() and not view.dots_object().select_get() and view.dots_object().hide_select
    same_model("Show Color Space")
    yield from undo_redo(lambda: not view.shown(), view.joined, "Show Color Space in Edit Mode")
    yield from isolate()
    yield from drawn()
    keys = np.array(view.mesh()["vx_keys"])
    sh = dots_view().spaces.active.shading
    assert view.picked().size == 0 and sh.show_xray and sh.xray_alpha < 1
    assert not dots_view().spaces.active.overlay.show_overlays
    shot("points_joined")

    # --- a click on a dot picks it (the biggest: most used), the crocodile untouched
    i = int(np.argmax(view.mesh()["vx_counts"]))
    yield from click_at(*dot_xy(view, i))
    yield from wait_until(lambda: view.picked().size > 0, "a dot picked by a click")
    assert view.picked().tolist() == [keys[i]], (view.picked(), keys[i])
    live = vx.mod("colors.live")
    assert live.key_of(live.active_swatch(bpy.context.window_manager.vertx_swatches)) == keys[i], "Active Color"
    assert whole(view)
    same_model("click")
    yield from undo_redo(lambda: view.picked().size == 0, lambda: view.picked().tolist() == [keys[i]], "the click")

    def select_mode(kind):
        bpy.context.tool_settings.mesh_select_mode = (kind == 'VERT', False, kind == 'FACE')
        bpy.ops.ed.undo_push(message="Select Mode")

    # --- vertex select mode (an undo step of its own): a click takes one vertex of three, the dot is picked whole;
    # Shift click takes one away (two left: none picked) and picks it again; then face select mode again
    mode = lambda: tuple(bpy.context.tool_settings.mesh_select_mode)
    select_mode('VERT')
    yield from wait_until(lambda: mode() == (True, False, False), "vertex select mode")
    yield from wait_settled()
    state = model_state()  # (a change of select mode converts the crocodile's selection)
    yield from shift_click(*dot_xy(view, i))
    yield from wait_until(lambda: view.picked().size == 0, "Shift click taking the dot away")
    assert whole(view)
    yield from shift_click(*dot_xy(view, i))
    yield from wait_until(lambda: view.picked().tolist() == [keys[i]], "Shift click picking the dot again")
    assert whole(view)
    same_model("Shift clicks")
    select_mode('FACE')
    yield from wait_until(lambda: mode() == (False, False, True), "face select mode")
    yield from wait_settled()
    state = model_state()
    # --- a box over every dot (B, then a drag: a simulated drag of the Select Box tool never started its box here; the
    # tool's drag was checked with real input, xdotool, instead)
    r = region(dots_view(), 'WINDOW')
    a, b = np.array((r.x + 20, r.y + r.height - 70)), np.array((r.x + r.width - 90, r.y + 30))
    move(*a); yield PACE
    key('B', *a); yield PACE
    yield from drag([tuple(a + (b - a) * k / 10) for k in range(11)])
    yield from wait_until(lambda: len(view.picked()) == len(keys), "every dot picked by a box")
    assert whole(view)
    same_model("box")
    yield from drawn()
    assert view.picked_count() == len(keys)
    yield from undo_redo(lambda: view.picked().tolist() == [keys[i]] and view.picked_count() == 1,
                         lambda: len(view.picked()) == len(keys) and view.picked_count() == len(keys), "the box")
    yield from ctrl_z()  # (back to the one dot)
    yield from wait_settled()
    yield from drawn()
    shot("points_picked")

    # --- a slider: the dots move, the pick stays
    yield from type_value('value', "100")
    yield from wait_until(lambda: s().value == 100, "Value at 100 %")
    yield from wait_until(push_done, "the undo push after the slider")
    assert view.picked().tolist() == [keys[i]]
    yield from undo_redo(lambda: s().value == 0 and view.picked().tolist() == [keys[i]],
                         lambda: s().value == 100 and view.picked().tolist() == [keys[i]], "the slider")

    # --- Set Color: the picked colour becomes magenta on the selection; the dots follow, magenta picked
    bpy.context.window_manager.vertx_settings.color = (1.0, 0.0, 1.0)
    before = last_op()
    yield from click_at(*button_xy('set'))
    yield from op_ran(before, "Set Color")
    yield from wait_settled()
    after = colours()
    rgb = base[:, :3].astype(np.int64)
    sel = np.repeat([f.select for f in bmesh.from_edit_mesh(croc().data).faces],
                    [len(f.verts) for f in bmesh.from_edit_mesh(croc().data).faces])
    hit = ((rgb[:, 0] | rgb[:, 1] << 8 | rgb[:, 2] << 16) == keys[i]) & sel
    assert hit.any() and (after[hit, :3] == (255, 0, 255)).all() and (after[~hit] == base[~hit]).all()
    magenta = 255 | 255 << 16
    yield from wait_until(lambda: view.picked().tolist() == [magenta], "the magenta dot picked")
    same_model("Set Color")
    yield from drawn()
    shot("points_set_color")
    yield from undo_redo(lambda: (colours() == base).all() and view.picked().tolist() == [keys[i]],
                         lambda: (colours() == after).all() and view.picked().tolist() == [magenta], "Set Color")

    # --- leaving Edit Mode: the dots leave with the crocodile, unselected, unselectable, hidden
    d = view.dots_object()
    lc = next(x for x in bpy.context.view_layer.layer_collection.children if x.collection == view.find())
    key('TAB', *in_model_view())
    yield from wait_until(lambda: croc().mode == 'OBJECT', "Object Mode")
    yield from wait_settled()
    assert d.mode == 'OBJECT' and not d.select_get() and d.hide_select and lc.hide_viewport
    yield from ctrl_z()
    yield from wait_settled()
    assert croc().mode == 'EDIT' and view.joined(), "Ctrl+Z of leaving Edit Mode"
    yield from ctrl_z(redo=True)
    yield from wait_settled()
    d = view.dots_object()  # (redo loaded the file again)
    assert croc().mode == 'OBJECT' and d.mode == 'OBJECT' and not d.select_get() and d.hide_select, "redo of leaving"
    yield from drawn()

    # --- Edit Mode again, with the Color Space already shown: the points join by themselves, as a step of their own;
    # after a Ctrl+Z of that, the button joins them
    key('TAB', *in_model_view())
    yield from wait_until(lambda: croc().mode == 'EDIT' and view.joined(), "Edit Mode, the points joined")
    yield from wait_settled()
    same_model("Edit Mode again")
    yield from ctrl_z()
    yield from wait_settled()
    assert croc().mode == 'EDIT' and view.shown() and not view.joined(), "Ctrl+Z of joining"
    yield from drawn()
    shot("points_select_points_button")
    yield from run('points', "Enable Color Selection")
    yield from wait_settled()
    assert view.joined()
    same_model("Enable Color Selection")
    yield from undo_redo(lambda: not view.joined() and view.shown(), view.joined, "Enable Color Selection")

    # --- off while joined: gone, the crocodile still in Edit Mode as it was
    yield from run('space', "Show Color Space (off)")
    yield from wait_settled()
    assert not view.shown() and croc().mode == 'EDIT'
    same_model("Color Space off")
    yield from undo_redo(lambda: view.joined(), lambda: not view.shown(), "turning the Color Space off")
    yield from drawn()
    assert draws[0] and not errors, errors


start(scenario)
