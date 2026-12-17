"""Reduce Colors, real input, in Edit Mode then Object Mode on the crocodile: the box draws (screenshots); Show Color
Space, a preset (Flatten), a slider typed in, Apply and Cluster are one Ctrl+Z each and redo brings them back; the
Previews (Object Mode) show what Cluster and Apply then write, are one Ctrl+Z on, off and when switched, Cluster and
Apply turn them off in their own step, they are greyed in Edit Mode and leave nothing behind; the markers toggle; the
Color Space follows every change and undo; the viewport button makes that viewport show the dots alone, in their true
colours (checked on the screenshot; X-Ray just under 1, overlays off), and puts its shading, overlays and view back: on
a second click, after Ctrl+Z of Show Color Space, and when the collection is deleted by hand (showing it again then
clears the leftover objects)."""
import os
import sys

import bmesh

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

LAYER = "Main Color"
# Offsets (dx, dy) from the colour UI region's top left, measured on screenshots of the crocodile with Manual open
# (the tool region TOOLS_WIDTH wide; the sidebar with Color Palettes closed).
POS = {'TOOLS': dict(flatten=(148, 288), value=(81, 446), apply=(82, 475), apply_preview=(218, 475),
                     cluster=(81, 556), preview=(218, 556), space=(139, 585), groups=(255, 585), viewport=(276, 585)),
       'NPANEL': dict(flatten=(134, 269), value=(75, 415), apply=(75, 441), apply_preview=(204, 441),
                      cluster=(75, 516), preview=(204, 516), space=(124, 542), groups=(223, 542), viewport=(245, 542))}


def xy(name):
    r = region(view3d(), 'TOOLS' if LOCATION == 'TOOLS' else 'UI')
    dx, dy = POS[LOCATION][name]
    return r.x + dx, r.y + r.height - dy


def click(name):
    x, y = xy(name)
    move(x, y); yield PACE
    press(x, y); yield PACE
    release(x, y); yield PACE


def run(name, what):
    before = last_op()
    yield from click(name)
    yield from op_ran(before, what)


def type_value(name, text):
    """Click a slider (a click without a drag edits its text), type `text`, Enter."""
    names = "ZERO ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT NINE".split()
    x, y = xy(name)
    yield from click(name)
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


def follows():
    """The Color Space (when shown) shows the colours in scope, laid out for the current settings."""
    view, model, table = vx.mod("reduce.view"), vx.mod("reduce.model"), vx.mod("core.table")
    me = view.mesh()
    if me is None:
        return not view.shown()
    keys = model.source(table.peek())[0]
    return list(me["vx_keys"]) == keys.tolist() and me.get("vx_layout") == view._layout_tag()


def matching_pixels(img, rgbs):
    """Pixels of the viewport showing one of `rgbs` exactly (within 2)."""
    r = region(view3d(), 'WINDOW')
    sub = img[900 - r.y - r.height:900 - r.y, r.x:r.x + r.width].astype(int)
    return sum(int((np.abs(sub - np.array(c)).max(axis=2) <= 2).sum()) for c in rgbs)


def undo_redo(check_before, check_after, what):
    yield from ctrl_z()
    yield from wait_settled()
    assert check_before(), f"Ctrl+Z of {what}"
    yield from wait_until(follows, f"the Color Space after Ctrl+Z of {what}")
    yield from ctrl_z(redo=True)
    yield from wait_settled()
    assert check_after(), f"redo of {what}"
    yield from wait_until(follows, f"the Color Space after redo of {what}")


def scenario():
    yield from setup_panel()
    view = vx.mod("reduce.view")
    s = lambda: bpy.context.scene.vertx_reduce
    draws, errors = watch_draws()
    ui = vx.mod("ui")
    reduce_draw = ui.reduce.draw_reduce

    def counted(*args, **kw):
        try:
            return reduce_draw(*args, **kw)
        except Exception:
            errors.append(traceback.format_exc())
            raise
    ui.reduce.draw_reduce = counted
    bpy.context.window_manager.vertx_reduce_manual = True
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.ed.undo_push(message="select")
    yield from wait_settled()
    yield from drawn()
    shot("reduce_edit_closed_space")

    # --- Show Color Space
    yield from run('space', "Show Color Space")
    assert view.shown()
    yield from wait_until(follows, "the Color Space laid out")
    yield from wait_settled()
    t = vx.mod("core.table").peek()
    yield 1.0  # time for a rescan loop to show (the dots' own updates must not start one)
    assert vx.mod("core.table").peek() is t and settled(), "the dots made the table rescan"
    yield from undo_redo(lambda: not view.shown(), view.shown, "Show Color Space")
    yield from drawn()
    shot("reduce_edit_space_on")

    # --- the viewport button: the dots alone, in their true colours
    rgbs = [tuple(int(x) for x in c) for c in np.unique(colours()[:, :3], axis=0)
            if int(c.max()) - int(c.min()) > 60]  # (the panel over the viewport has greys of its own)
    before = matching_pixels((yield from fresh_screen()), rgbs)
    sp = view3d().spaces.active

    def state():
        r = sp.region_3d
        return (sp.shading.light, sp.shading.color_type, sp.shading.show_xray, round(sp.shading.xray_alpha, 4),
                sp.overlay.show_overlays, tuple(round(x, 4) for x in r.view_location),
                round(r.view_distance, 4), tuple(round(x, 4) for x in r.view_rotation), r.view_perspective)
    original = state()
    yield from click('viewport')
    yield from wait_until(lambda: view.isolated(win(), view3d()), "the viewport isolating the Color Space")
    img = yield from fresh_screen()
    shot("reduce_edit_viewport_dots")
    after = matching_pixels(img, rgbs)
    assert after > before + 50, (before, after)
    assert sp.shading.show_xray and sp.shading.xray_alpha < 1  # (select through)
    assert not sp.overlay.show_overlays  # (no Edit Mode marks over the colours)
    yield from click('viewport')
    yield from wait_until(lambda: not view.isolated(win(), view3d()), "the viewport back")
    assert state() == original and not sp.use_local_collections, (state(), original)  # shading and view back
    # isolated, then Ctrl+Z (of Show Color Space: the button records no step): the viewport is put back too
    yield from click('viewport')
    yield from wait_until(lambda: view.isolated(win(), view3d()), "the viewport isolating the Color Space again")
    yield from ctrl_z()
    yield from wait_settled()
    assert not view.shown()
    yield from wait_until(lambda: not sp.use_local_collections, "the viewport back after Ctrl+Z")
    assert state() == original, (state(), original)
    yield from ctrl_z(redo=True)
    yield from wait_settled()
    yield from wait_until(follows, "the Color Space after redo")
    assert view.shown() and not sp.use_local_collections

    # --- Flatten
    base = colours()
    yield from run('flatten', "Flatten")
    yield from drawn("viewport", "the redo panel drawn")
    r = region(view3d(), 'HUD')  # (bottom left of the viewport, folded): expand it
    small = r.height
    x, y = r.x + 30, r.y + r.height - 12
    move(x, y); yield PACE
    press(x, y); yield PACE
    release(x, y); yield PACE
    yield from wait_until(lambda: region(view3d(), 'HUD').height > small, "the redo panel expanded")
    yield from drawn("viewport")
    shot("reduce_edit_flatten_redo_panel")
    flat = colours()
    n = len(np.unique(flat[:, :3], axis=0))
    assert n < len(np.unique(base[:, :3], axis=0))
    assert bpy.context.window_manager.operators[-1].count == n  # the redo panel's Colors: the number found, not 0
    yield from wait_until(follows, "the Color Space after Flatten")
    yield from undo_redo(lambda: (colours() == base).all(), lambda: (colours() == flat).all(), "Flatten")
    yield from ctrl_z()
    yield from wait_settled()

    # --- a slider (Edit Mode: the add-on's undo push)
    yield from type_value('value', "100")
    yield from wait_until(lambda: s().value == 100, "Value at 100 %")
    yield from wait_until(push_done, "the undo push after the slider")
    yield from wait_until(follows, "the dots moved")
    shot("reduce_edit_value_100")
    yield from undo_redo(lambda: s().value == 0, lambda: s().value == 100, "the Value slider")

    # --- Apply: every selected colour one value
    yield from run('apply', "Apply")
    applied = colours()
    c = base[:, :3].astype(int)
    col = (c.max(1) - c.min(1) >= 8) & (c.max(1) - c.min(1) > 0.15 * c.max(1))  # colours (no greys, no noise near black)
    assert np.ptp(applied[col, :3].max(1)) <= 1 and (applied[~col] == base[~col]).all() and col.any() and (~col).any()
    assert (applied[:, 3] == base[:, 3]).all()
    yield from undo_redo(lambda: (colours() == base).all(), lambda: (colours() == applied).all(), "Apply")
    yield from ctrl_z()
    yield from wait_settled()

    # --- Cluster
    yield from run('cluster', "Cluster")
    clustered = colours()
    assert len(np.unique(clustered[:, :3], axis=0)) < len(np.unique(base[:, :3], axis=0))
    yield from undo_redo(lambda: (colours() == base).all(), lambda: (colours() == clustered).all(), "Cluster")
    yield from ctrl_z()
    yield from wait_settled()
    assert bpy.context.mode == 'EDIT_MESH'

    # --- Object Mode
    bpy.ops.object.mode_set(mode='OBJECT')
    vx.activate(croc())
    bpy.ops.ed.undo_push(message="object mode")
    yield from wait_settled()
    yield from drawn()
    shot("reduce_object_mode")
    yield from type_value('value', "50")
    yield from wait_until(lambda: s().value == 50, "Value at 50 %")
    yield from wait_until(follows, "the dots moved")
    yield from undo_redo(lambda: s().value == 100, lambda: s().value == 50, "the Value slider in Object Mode")
    yield from ctrl_z()
    yield from wait_settled()
    assert s().value == 100
    yield from run('cluster', "Cluster")
    clustered = colours()
    assert len(np.unique(clustered[:, :3], axis=0)) < len(np.unique(base[:, :3], axis=0))
    yield from undo_redo(lambda: (colours() == base).all(), lambda: (colours() == clustered).all(),
                         "Cluster in Object Mode")

    # --- the Preview (Object Mode): what Cluster would write, on the mesh, the stored colours untouched
    preview = vx.mod("reduce.preview")
    shown = lambda: vx.evaluated(croc(), LAYER)
    leftovers = lambda: (any(preview.modifier(o) for o in bpy.data.objects) or preview.tree() is not None
                         or any(preview.NEW in m.attributes for m in bpy.data.meshes))
    yield from ctrl_z()  # (Cluster)
    yield from wait_settled()
    assert (colours() == base).all()
    yield from run('preview', "Preview")
    assert preview.shown() and preview.modifier(croc()) == croc().modifiers[0]
    yield from wait_settled()
    t = vx.mod("core.table").peek()
    yield 1.0
    assert vx.mod("core.table").peek() is t and settled(), "the preview made the table rescan"
    previewed = shown()
    assert (colours() == base).all() and not (previewed == base).all()
    yield from drawn("viewport")
    shot("reduce_object_preview")
    yield from ctrl_z()
    yield from wait_settled()
    assert not preview.shown() and not leftovers(), "Ctrl+Z of Preview"
    yield from ctrl_z(redo=True)
    yield from wait_settled()
    assert preview.shown() and (shown() == previewed).all(), "redo of Preview"
    # a slider with the Preview on: one step, the preview follows
    yield from type_value('value', "0")
    yield from wait_until(lambda: s().value == 0, "Value at 0 %")
    assert not (shown() == previewed).all()
    yield from ctrl_z()
    yield from wait_settled()
    assert s().value == 100 and preview.shown() and (shown() == previewed).all(), "Ctrl+Z of the slider, previewed"
    # Cluster writes what was shown and turns the Preview off, in one step
    yield from run('cluster', "Cluster with the Preview")
    assert (colours() == previewed).all() and not preview.shown() and not leftovers()
    yield from ctrl_z()
    yield from wait_settled()
    assert (colours() == base).all() and preview.shown() and (shown() == previewed).all(), "Ctrl+Z of Cluster"
    # Apply's preview: one preview at a time (a click switches); Apply writes what it showed and turns it off
    yield from run('apply_preview', "Preview of Apply")
    assert preview.mode() == 'APPLY'
    flat_shown = shown()
    assert not (flat_shown == previewed).all() and (colours() == base).all()
    yield from drawn("viewport")
    shot("reduce_object_preview_apply")
    yield from run('apply', "Apply with its Preview")
    assert (colours() == flat_shown).all() and not preview.shown() and not leftovers()
    yield from ctrl_z()
    yield from wait_settled()
    assert (colours() == base).all() and preview.mode() == 'APPLY' and (shown() == flat_shown).all(), "Ctrl+Z of Apply"
    yield from ctrl_z()
    yield from wait_settled()
    assert preview.mode() == 'CLUSTER' and (shown() == previewed).all(), "Ctrl+Z of the switch to Apply's preview"
    # Edit Mode: greyed, nothing previewed
    r = region(view3d(), 'WINDOW')
    at = r.x + r.width - 150, r.y + r.height // 3
    if LOCATION == 'NPANEL':
        at = r.x + 150, at[1]
    key('TAB', *at)
    yield from wait_until(lambda: croc().mode == 'EDIT' and view.joined(), "Edit Mode, the points joined")
    yield from wait_settled()
    yield from drawn()
    assert not bpy.ops.vertx_artist.reduce_preview.poll() and not preview.modifier(croc()).show_in_editmode
    key('TAB', *at)
    yield from wait_until(lambda: croc().mode == 'OBJECT', "Object Mode")
    yield from wait_settled()
    # off: nothing left; Ctrl+Z: on again
    yield from run('preview', "Preview (off)")
    assert not preview.shown() and not leftovers() and (shown() == base).all()
    yield from ctrl_z()
    yield from wait_settled()
    assert preview.shown() and (shown() == previewed).all(), "Ctrl+Z of Preview off"
    yield from ctrl_z(redo=True)
    yield from wait_settled()
    assert not preview.shown() and not leftovers(), "redo of Preview off"
    yield from run('space', "Show Color Space (off)")
    assert not view.shown() and "Color Space" not in bpy.data.objects
    yield from ctrl_z()
    yield from wait_settled()
    assert view.shown(), "Ctrl+Z of turning the Color Space off"
    # deleted by hand (what the Outliner's Delete leaves: the objects in the Scene Collection) while isolated: the
    # viewport is put back; showing it again clears the leftovers
    yield from click('viewport')
    yield from wait_until(lambda: view.isolated(win(), view3d()), "the viewport isolating the Color Space")
    for ob in view.find().objects:
        bpy.context.scene.collection.objects.link(ob)
    bpy.data.collections.remove(view.find())
    yield from wait_until(lambda: not sp.use_local_collections, "the viewport back after the collection was deleted")
    assert state()[:2] == original[:2]
    yield from run('space', "Show Color Space (again)")
    assert len([o for o in bpy.data.objects if o.name.startswith("Color Space")]) == 3
    # the markers toggle: the group colours hidden, the outline kept; one Ctrl+Z
    marks = lambda: np.array([v.co for v in view.marks().vertices])[:6 * view.MARKS]  # (the marks)
    assert np.ptp(marks(), 0).max() > 0
    yield from click('groups')
    yield from wait_until(lambda: not s().show_groups, "Show Groups off")
    assert np.ptp(marks(), 0).max() == 0
    yield from ctrl_z()
    yield from wait_settled()
    assert s().show_groups and np.ptp(marks(), 0).max() > 0, "Ctrl+Z of Show Groups"
    yield from drawn()
    assert draws[0] and not errors, errors


start(scenario)
