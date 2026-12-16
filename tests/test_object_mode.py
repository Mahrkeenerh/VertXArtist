"""Object Mode colour editing: scope (the selected meshes, each shared mesh once, no library meshes), the table of whole
meshes, Set Color, HSV Adjust and live swatch edits on every corner, channel tags and views, stacks, and the panel.

References are computed here from the layer values with numpy / colorsys, never through the add-on's channel code."""
import colorsys
import os
import tempfile

import bpy
import numpy as np
import vx

table = vx.mod("core.table")
live = vx.mod("colors.live")
undo = vx.mod("core.undo")
channels = vx.mod("core.channels")
members = vx.mod("stack.members")
ui = vx.mod("ui")

N = 256
PALETTE = np.array([(200, 40, 40, 20), (40, 180, 60, 90), (30, 60, 220, 160), (240, 240, 240, 250)], np.uint8)
PAINT = np.repeat(PALETTE, N // 4, axis=0)
OTHER = np.repeat(np.array([(10, 20, 30, 40), (200, 40, 40, 77)], np.uint8), N // 2, axis=0)  # shares one colour


def library_mesh():
    """A mesh linked from another file (read-only)."""
    me = bpy.data.meshes.new("LibMesh")
    me.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    me.color_attributes.new("Paint", 'BYTE_COLOR', 'CORNER')
    path = os.path.join(tempfile.mkdtemp(), "lib.blend")
    bpy.data.libraries.write(path, {me})
    bpy.data.meshes.remove(me)
    with bpy.data.libraries.load(path, link=True) as (src, dst):
        dst.meshes = ["LibMesh"]
    return dst.meshes[0]


def scene():
    """A and its linked duplicate A2 (one mesh), C (own mesh), D (active, not selected), L (a library mesh); A, A2, C
    and L selected, Object Mode."""
    vx.reset_file()
    a = vx.strip("A", {"Paint": PAINT})
    a2 = bpy.data.objects.new("A2", a.data)
    bpy.context.scene.collection.objects.link(a2)
    c = vx.strip("C", {"Paint": OTHER})
    d = vx.strip("D", {"Paint": PAINT})
    lib = bpy.data.objects.new("L", library_mesh())
    bpy.context.scene.collection.objects.link(lib)
    for ob in (a, a2, c, lib):
        ob.select_set(True)
    bpy.context.view_layer.objects.active = d
    bpy.context.view_layer.update()
    return a, c, d, lib


def u8(ob):
    return vx.read_u8(ob, "Paint")


def settle():
    bpy.context.view_layer.update()


class Layout:
    """Stands in for a UI layout: records the operators and labels drawn."""

    def __init__(self, log):
        self.log = log

    def __getattr__(self, name):
        def call(*args, **kw):
            if name == "operator":
                self.log.append(args[0])
            elif name == "label":
                self.log.append("label:" + kw.get("text", ""))
            return Layout(self.log)
        return call


def drawn(draw, **kw):
    log = []
    draw(Layout(log), bpy.context, **kw)
    return log


# --- scope and table ------------------------------------------------------------------------------------------------
def test_scope_is_the_selected_meshes_once_without_library_meshes():
    a, c, d, lib = scene()
    assert bpy.context.mode == 'OBJECT'
    objs = table.objects()
    assert set(objs) == {a.data.session_uid, c.data.session_uid}, [o.name for o in objs.values()]
    assert lib.data.library is not None and lib.data.session_uid not in objs
    t = table.get()
    assert set(t.scans) == {a.data.session_uid, c.data.session_uid} and not t.skipped
    assert bpy.ops.vertx_artist.set_color.poll() and bpy.ops.vertx_artist.adjust_hsv.poll()
    assert not bpy.ops.vertx_artist.select_by_color.poll()  # never in Object Mode
    for ob in bpy.context.view_layer.objects:  # nothing selected (D stays active): nothing in scope
        ob.select_set(False)
    settle()
    assert table.objects() == {} and not table.usable_in(bpy.context)
    assert not bpy.ops.vertx_artist.set_color.poll() and not bpy.ops.vertx_artist.adjust_hsv.poll()
    assert table.get().entries == [] and vx.shown_swatches() == []


def test_table_lists_whole_meshes():
    a, c, d, lib = scene()
    t = table.get()
    want = {}
    for rgba in (PAINT, OTHER):  # A's mesh once (A2 shares it), C; D is not selected
        for col in rgba[:, :3].tolist():
            want[tuple(col)] = want.get(tuple(col), 0) + 1
    assert {e.rgb: e.count for e in t.entries} == want
    assert all(e.selected == 0 for e in t.entries)
    for s in t.scans.values():
        assert s.sel is None and s.cverts is None and s.vis is None and s.starts is None
    assert [tuple(round(x * 255) for x in sw.color) for sw in vx.shown_swatches()] == [e.rgb for e in t.entries]


def test_skipped_line_counts_selected_meshes_without_a_usable_layer():
    a, c, d, lib = scene()
    bare = vx.strip("Bare")
    bare.select_set(True)
    settle()
    t = table.get()
    assert t.skipped == ["Bare"] and len(t.scans) == 2
    log = drawn(ui.draw_skipped)
    assert "label:1 skipped, no usable layer" in log and "vertx_artist.add_color_layer" in log


# --- Set Color, HSV -------------------------------------------------------------------------------------------------
def test_set_color_writes_every_corner_of_the_selected_meshes():
    a, c, d, lib = scene()
    assert bpy.ops.vertx_artist.set_color('EXEC_DEFAULT', color=(0.2, 0.4, 0.6)) == {'FINISHED'}
    for ob, before in ((a, PAINT), (c, OTHER)):
        got = u8(ob)
        assert (got[:, :3] == (51, 102, 153)).all() and (got[:, 3] == before[:, 3]).all(), ob.name
    assert (u8(d) == PAINT).all(), "an unselected object changed"
    t = table.get()
    assert [e.rgb for e in t.entries] == [(51, 102, 153)] and t.entries[0].count == 2 * N


def test_set_color_follows_tags_and_views():
    a, c, d, lib = scene()
    channels.put(a.data, "Paint", tag='G')
    channels.put(c.data, "Paint", view=True)  # RGBA with its view on: the alpha, as grey
    bpy.ops.vertx_artist.set_color('EXEC_DEFAULT', color=(0.2, 0.4, 0.6))
    want = PAINT.copy()
    want[:, 1] = 102
    assert (u8(a) == want).all()
    want = OTHER.copy()
    want[:, 3] = 153  # the colour's brightest channel
    assert (u8(c) == want).all()
    t = table.get()  # the table lists what the tags show
    assert {e.rgb for e in t.entries} == {(0, 102, 0), (153, 153, 153)}


def test_hsv_adjust_shifts_every_corner():
    a, c, d, lib = scene()
    assert bpy.ops.vertx_artist.adjust_hsv(hue_change=30, value_change=-10) == {'FINISHED'}
    for ob, before in ((a, PAINT), (c, OTHER)):
        got = u8(ob)
        for row_before, row in zip(before[::32].tolist(), got[::32].tolist()):
            h, s, v = colorsys.rgb_to_hsv(*(x / 255 for x in row_before[:3]))
            want = colorsys.hsv_to_rgb((h + 30 / 360) % 1, s, max(0.0, v - 0.1))
            assert all(abs(round(w * 255) - g) <= 1 for w, g in zip(want, row[:3])), (row_before, row)
            assert row[3] == row_before[3]
    assert (u8(d) == PAINT).all()
    channels.put(a.data, "Paint", tag='A')
    before = u8(a)
    bpy.ops.vertx_artist.adjust_hsv(value_change=10)
    got = u8(a)
    assert (got[:, :3] == before[:, :3]).all()
    ref = np.minimum(before[:, 3].astype(int) + 26, 255)  # +10 % of 255 on the alpha shown as grey
    assert (np.abs(got[:, 3].astype(int) - ref) <= 1).all()


# --- swatches -------------------------------------------------------------------------------------------------------
def test_swatch_edit_recolours_its_colour_on_every_selected_mesh():
    a, c, d, lib = scene()
    table.get()
    shared = (200, 40, 40)  # on A's mesh and C
    sw = next(s for s in vx.shown_swatches() if tuple(round(x * 255) for x in s.color) == shared)
    gen = table.generation()
    for new in ((10, 250, 30), (5, 6, 7)):
        sw.color = [x / 255 for x in new]
        for ob, before in ((a, PAINT), (c, OTHER)):
            want = before.copy()
            want[(before[:, :3] == shared).all(axis=1), :3] = new
            assert (u8(ob) == want).all(), (ob.name, new)
        assert bpy.app.timers.is_registered(undo._push), "no undo step armed for the drag"
        settle()
    assert table.generation() == gen, "our own writes were taken for outside edits"
    assert (u8(d) == PAINT).all()
    part = live._session.parts[0]
    assert isinstance(part, live.ObjectPart) and part.buf.dtype == np.float32


def test_swatch_edit_writes_the_tags_channel_only():
    a, c, d, lib = scene()
    c.select_set(False)
    channels.put(a.data, "Paint", tag='A')
    settle()
    t = table.get()
    assert {e.rgb for e in t.entries} == {(x,) * 3 for x in PALETTE[:, 3].tolist()}
    sw = next(s for s in vx.shown_swatches() if round(s.color[0] * 255) == 90)
    sw.color = (0.2, 0.6, 0.4)
    want = PAINT.copy()
    want[64:128, 3] = 153
    assert (u8(a) == want).all()
    assert tuple(round(x * 255) for x in sw.color) == (153, 153, 153)  # the swatch shows what the layer shows


def test_mode_switch_ends_the_session():
    a, c, d, lib = scene()
    table.get()
    vx.shown_swatches()[0].color = (0.1, 0.2, 0.3)
    assert live._session is not None
    settle()
    vx.activate(a)
    bpy.ops.object.mode_set(mode='EDIT')
    settle()
    table.get()
    assert live._session is None or not live._session.valid()
    bpy.ops.object.mode_set(mode='OBJECT')


# --- stacks and views -----------------------------------------------------------------------------------------------
def test_stored_layer_is_edited_under_a_stack_and_a_view():
    """A mesh in an effect stack: the tools edit the stored base, the viewport shows the effect over it. A mesh with the
    Channel View modifier: the tools edit the alpha it shows."""
    vx.reset_file()
    a = vx.strip("A", {"Paint": PAINT})
    vx.activate(a)
    assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}
    assert bpy.ops.vertx_artist.effect_add(kind='SOLID') == {'FINISHED'}
    e = members.stack_of(a).vertx_stack.effects[0]
    e.color, e.target = (1.0, 1.0, 1.0), 'R'
    settle()
    bpy.ops.vertx_artist.set_color('EXEC_DEFAULT', color=(0.2, 0.4, 0.6))
    assert (u8(a)[:, :3] == (51, 102, 153)).all()
    shown = vx.evaluated(a, "Paint")
    assert (shown[:, :3] == (255, 102, 153)).all() and (shown[:, 3] == PAINT[:, 3]).all()
    table.get()
    vx.shown_swatches()[0].color = (0.0, 0.0, 0.0)
    assert (u8(a)[:, :3] == 0).all() and (vx.evaluated(a, "Paint")[:, :3] == (255, 0, 0)).all()
    assert bpy.ops.vertx_artist.layer_view(layer="Paint") == {'FINISHED'}  # alpha as grey (last, after the stack)
    settle()
    bpy.ops.vertx_artist.set_color('EXEC_DEFAULT', color=(0.5, 0.5, 0.5))
    got = u8(a)
    assert (got[:, 3] == 128).all() and (got[:, :3] == 0).all()
    assert (vx.evaluated(a, "Paint")[:, :3] == 128).all()


# --- panel ----------------------------------------------------------------------------------------------------------
def test_panel_in_object_mode():
    """No Active Color row and no select buttons; the tools' tooltips say they act on whole objects; nothing selected:
    the header only, Set Color disabled."""
    a, c, d, lib = scene()
    table.get()
    log = drawn(ui.draw_object_colors)
    assert "label:Active Color:" not in log and "vertx_artist.select_by_color" not in log
    assert "label:Object Colors:" in log
    tools = []
    ui.draw_tools(type("P", (), {"layout": Layout(tools)})(), bpy.context)
    assert "vertx_artist.set_color" in tools and "vertx_artist.adjust_hsv" in tools
    desc = vx.mod("colors.ops").VERTX_OT_set_color.description(bpy.context, None)
    assert "whole of every selected object" in desc
    assert "whole of every selected object" in vx.mod("colors.ops").VERTX_OT_adjust_hsv.description(bpy.context, None)
    for ob in bpy.context.view_layer.objects:
        ob.select_set(False)
    settle()
    tools = []
    ui.draw_tools(type("P", (), {"layout": Layout(tools)})(), bpy.context)
    assert "vertx_artist.set_color" in tools and "vertx_artist.adjust_hsv" not in tools
    assert "label:Object Colors:" not in tools


def test_first_run_button_in_object_mode():
    """The header offers Add Color Layer for an active mesh without a layer; one click and the tools work on it."""
    vx.reset_file()
    bare = vx.strip("Bare")
    vx.activate(bare)
    settle()
    assert not table.usable_in(bpy.context)
    assert "vertx_artist.add_color_layer" in drawn(ui.draw_header)
    assert bpy.ops.vertx_artist.add_color_layer() == {'FINISHED'}
    assert "vertx_artist.add_color_layer" not in drawn(ui.draw_header)
    assert table.usable_in(bpy.context) and [e.rgb for e in table.get().entries] == [(255, 255, 255)]


def test_objects_hidden_with_their_collection_are_left_out():
    """The Outliner eye of a collection hides its objects but leaves them selected: the tools must not touch them."""
    a, c, d, lib = scene()
    col = bpy.data.collections.new("Hidden")
    bpy.context.scene.collection.children.link(col)
    bpy.context.scene.collection.objects.unlink(c)
    col.objects.link(c)
    bpy.context.view_layer.update()
    c.select_set(True)
    bpy.context.view_layer.layer_collection.children["Hidden"].hide_viewport = True
    bpy.context.view_layer.update()
    assert c.select_get() and not c.visible_get()
    assert set(table.objects()) == {a.data.session_uid}
    before = u8(c).copy()
    assert bpy.ops.vertx_artist.set_color('EXEC_DEFAULT', color=(1, 0, 0)) == {'FINISHED'}
    assert (u8(c) == before).all() and (u8(a)[:, :3] == (255, 0, 0)).all()


def test_add_color_layer_reaches_the_active_mesh_when_it_is_not_selected():
    """The Properties panels show the button for the active mesh, selected or not; a linked mesh is never touched."""
    a, c, d, lib = scene()
    bare = bpy.data.objects.new("Bare", bpy.data.meshes.new("Bare"))
    bare.data.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    bpy.context.scene.collection.objects.link(bare)
    bpy.ops.object.select_all(action='DESELECT')
    lib.select_set(True)
    bpy.context.view_layer.objects.active = bare
    bpy.context.view_layer.update()
    n_lib = len(lib.data.color_attributes)
    assert bpy.ops.vertx_artist.add_color_layer.poll()
    assert bpy.ops.vertx_artist.add_color_layer() == {'FINISHED'}
    assert table.layer_of(bare) is not None and len(lib.data.color_attributes) == n_lib
