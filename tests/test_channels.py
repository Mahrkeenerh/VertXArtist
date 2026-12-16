"""Color Layers (plan 12.26): channel tags (what the colour tools show and write), channel views (a modifier showing
one channel as grey, stored colours untouched), rename (one mesh), the mask channel following the
tag, the layer operators (add, add from channels, remove, render, tag, view, lock, Bake Alpha). Headless.

References are written out by hand from the layer values (which channel holds what), never read back through the
add-on's own channel code."""
import colorsys

import bmesh
import bpy
import numpy as np
import vx

attrs = vx.mod("core.attrs")
channels = vx.mod("core.channels")
table = vx.mod("core.table")
members = vx.mod("stack.members")
masks = vx.mod("stack.masks")
views = vx.mod("layers.views")

N = 256
# Four colours with different alphas, in runs of 64 corners (16 faces each)
PALETTE = np.array([(200, 40, 40, 20), (40, 180, 60, 90), (30, 60, 220, 160), (240, 240, 240, 250)], np.uint8)
PAINT = np.repeat(PALETTE, N // 4, axis=0)
GREY = np.tile(np.array([100, 100, 100, 255], np.uint8), (N, 1))


def one(layers=None, name="S"):
    """A fresh file with one strip (default: "Paint" active, "Base" grey) in Object Mode, active."""
    vx.reset_file()
    ob = vx.strip(name, layers or {"Paint": PAINT, "Base": GREY})
    vx.activate(ob)
    return ob


def edit(ob):
    vx.activate(ob)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.context.view_layer.update()


def stacked():
    """Stack "Part": strips A and B ("Base" grey active, "Paint", "M"); stack "Other": strip C (same layers). A is
    active, Object Mode."""
    vx.reset_file()
    part, other = bpy.data.collections.new("Part"), bpy.data.collections.new("Other")
    for c in (part, other):
        bpy.context.scene.collection.children.link(c)
    layers = {"Base": GREY, "Paint": PAINT, "M": PAINT}
    obs = {n: vx.strip(n, layers, c) for n, c in (("A", part), ("B", part), ("C", other))}
    for n in ("C", "A"):
        vx.activate(obs[n])
        assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}
    return obs


def tag(name, t):
    assert bpy.ops.vertx_artist.layer_tag(layer=name, tag=t) == {'FINISHED'}


def activate_layer(ob, name):
    """As a click in a layer list does (by index: setting the name from Python sends no depsgraph update)."""
    ob.data.color_attributes.active_color_index = ob.data.color_attributes.find(name)
    bpy.context.view_layer.update()


def swatch_colours():
    return {tuple(int(x) for x in e.rgb) for e in table.get().entries}


# --- tags in the colour tools ---------------------------------------------------------------------------------------

def test_swatches_list_what_the_tag_means():
    ob = one()
    edit(ob)
    want = {'RGBA': {tuple(c[:3]) for c in PALETTE.tolist()}, 'RGB': {tuple(c[:3]) for c in PALETTE.tolist()},
            'R': {(c[0], 0, 0) for c in PALETTE.tolist()}, 'G': {(0, c[1], 0) for c in PALETTE.tolist()},
            'B': {(0, 0, c[2]) for c in PALETTE.tolist()}, 'A': {(c[3],) * 3 for c in PALETTE.tolist()}}
    for t, colours in want.items():
        tag("Paint", t)
        assert swatch_colours() == colours, t


def test_hsv_adjust_writes_the_tags_channel_only():
    ob = one()
    edit(ob)
    tag("Paint", 'A')
    assert bpy.ops.vertx_artist.adjust_hsv(value_change=10) == {'FINISHED'}
    got = vx.read_u8(ob, "Paint")
    assert (got[:, :3] == PAINT[:, :3]).all()
    ref = np.array([round(min(1.0, a / 255 + 0.1) * 255) for a in PAINT[:, 3].tolist()])
    assert (np.abs(got[:, 3].astype(int) - ref) <= 1).all(), (got[::64, 3], ref[::64])
    tag("Paint", 'G')
    before = vx.read_u8(ob, "Paint")
    assert bpy.ops.vertx_artist.adjust_hsv(value_change=-20) == {'FINISHED'}
    got = vx.read_u8(ob, "Paint")
    assert (got[:, [0, 2, 3]] == before[:, [0, 2, 3]]).all()
    ref = np.array([round(colorsys.hsv_to_rgb(*colorsys.rgb_to_hsv(0, g / 255, 0)[:2],
                                              max(0.0, g / 255 - 0.2))[1] * 255) for g in before[:, 1].tolist()])
    assert (np.abs(got[:, 1].astype(int) - ref) <= 1).all()


def test_swatch_edit_writes_the_tags_channel_only():
    ob = one()
    edit(ob)
    for t, colour, writes in (('A', (0.2, 0.2, 0.2), {3: 51}), ('R', (200 / 255, 30 / 255, 40 / 255), {0: 200}),
                              ('RGB', (10 / 255, 20 / 255, 30 / 255), {0: 10, 1: 20, 2: 30})):
        tag("Paint", t)
        table.get()
        before = vx.read_u8(ob, "Paint")
        first = {'A': PALETTE[1, 3:4].repeat(3), 'R': PALETTE[1] * (1, 0, 0, 0)}.get(t, before[64])[:3]
        sw = next(s for s in vx.shown_swatches() if tuple(attrs.to_u8(s.color)) == tuple(first.tolist()))
        sw.color = colour
        got = vx.read_u8(ob, "Paint")
        want = before.copy()
        for c, v in writes.items():
            want[64:128, c] = v
        assert (got == want).all(), t
        bpy.context.view_layer.update()


# --- views ----------------------------------------------------------------------------------------------------------

def grey_of(rgba, c):
    out = rgba.copy()
    out[:, :3] = rgba[:, c:c + 1]
    return out


def test_a_layer_shows_its_alpha_as_grey_while_active():
    ob = one()
    tag("Paint", 'A')
    assert views.modifier(ob) is not None and views.modifier(ob) == ob.modifiers[-1]
    shown = vx.evaluated(ob, "Paint")
    assert (shown == grey_of(PAINT, 3)).all()
    assert (vx.read_u8(ob, "Paint") == PAINT).all()  # stored as it was
    activate_layer(ob, "Base")
    assert not views.modifier(ob).show_viewport and (vx.evaluated(ob, "Paint") == PAINT).all()
    activate_layer(ob, "Paint")  # the handler follows the active layer
    assert (vx.evaluated(ob, "Paint") == grey_of(PAINT, 3)).all()
    edit(ob)
    assert (vx.evaluated(ob, "Paint") == grey_of(PAINT, 3)).all()
    assert (vx.read_u8(ob, "Paint") == PAINT).all()


def test_display_follows_the_tag_and_view():
    """What the viewport shows of the active layer: as stored, all channels (an R layer too: what the other channels
    hold stays visible), unless it is shown as grey: an A layer always, RGBA / R / G / B with the view toggle on."""
    ob = one()
    for t, on in (('RGBA', grey_of(PAINT, 3)), ('RGB', None), ('A', None), ('R', grey_of(PAINT, 0)),
                  ('G', grey_of(PAINT, 1)), ('B', grey_of(PAINT, 2)), ('RG', None), ('RB', None), ('GB', None)):
        tag("Paint", t)
        off = grey_of(PAINT, 3) if t == 'A' else PAINT
        assert (vx.evaluated(ob, "Paint") == off).all(), t
        assert (t in channels.VIEWABLE) == (on is not None), t
        assert (views.modifier(ob) is not None) == (t == 'A'), t  # only a layer shown as grey needs the modifier
        if on is not None:
            assert bpy.ops.vertx_artist.layer_view(layer="Paint") == {'FINISHED'}
            assert (vx.evaluated(ob, "Paint") == on).all(), t
            assert bpy.ops.vertx_artist.layer_view(layer="Paint") == {'FINISHED'}
        assert (vx.read_u8(ob, "Paint") == PAINT).all(), t  # stored as it was
    tag("Paint", 'RGB')
    channels.put(ob.data, "Paint", view=True)  # (the panel offers no toggle for RGB)
    assert views.wanted(ob) is None


def test_tools_follow_the_view():
    """A layer shown as grey (RGBA or R with its view on) lists that channel's values as greys and takes a colour's
    brightest channel into that channel alone; with the view off the tools work as the tag says."""
    ob = one()
    edit(ob)
    me = ob.data
    alphas = {(c[3],) * 3 for c in PALETTE.tolist()}
    assert bpy.ops.vertx_artist.layer_view(layer="Paint") == {'FINISHED'}  # RGBA: alpha
    assert swatch_colours() == alphas
    assert bpy.ops.vertx_artist.set_color(color=(0.5, 0.2, 0.1)) == {'FINISHED'}
    got = vx.read_u8(ob, "Paint")
    assert (got[:, :3] == PAINT[:, :3]).all() and (got[:, 3] == 128).all()
    attrs.write_all(ob, "Paint", PAINT)
    assert bpy.ops.vertx_artist.adjust_hsv(value_change=10) == {'FINISHED'}
    got = vx.read_u8(ob, "Paint")
    ref = np.array([round(min(1.0, a / 255 + 0.1) * 255) for a in PAINT[:, 3].tolist()])
    assert (got[:, :3] == PAINT[:, :3]).all() and (np.abs(got[:, 3].astype(int) - ref) <= 1).all()
    attrs.write_all(ob, "Paint", PAINT)
    table.get()
    sw = next(s for s in vx.shown_swatches() if tuple(attrs.to_u8(s.color)) == (90, 90, 90))
    sw.color = (0.2, 0.6, 0.4)
    got = vx.read_u8(ob, "Paint")
    want = PAINT.copy()
    want[64:128, 3] = 153
    assert (got == want).all()
    assert tuple(attrs.to_u8(sw.color)) == (153, 153, 153)
    bpy.context.view_layer.update()
    assert bpy.ops.vertx_artist.layer_view(layer="Paint") == {'FINISHED'}  # off again: the swatches follow
    assert swatch_colours() == {tuple(c[:3]) for c in want.tolist()}
    tag("Paint", 'R')
    attrs.write_all(ob, "Paint", PAINT)
    assert swatch_colours() == {(c[0], 0, 0) for c in PALETTE.tolist()}
    channels.put(me, "Paint", view=True)  # the view's own change (no operator): the swatches still follow
    assert swatch_colours() == {(c[0],) * 3 for c in PALETTE.tolist()}
    assert bpy.ops.vertx_artist.set_color(color=(10 / 255, 200 / 255, 30 / 255)) == {'FINISHED'}
    got = vx.read_u8(ob, "Paint")
    assert (got[:, 0] == 200).all() and (got[:, 1:] == PAINT[:, 1:]).all()


def test_view_is_the_last_stage_of_the_stack():
    obs = stacked()
    a = obs["A"]
    ng = members.stack_of(a)
    assert bpy.ops.vertx_artist.effect_add(kind='SOLID') == {'FINISHED'}
    e = ng.vertx_stack.effects[-1]
    e.color, e.strength = (1.0, 1.0, 1.0), 1.0
    assert (vx.evaluated(a, "Base")[:, :3] == 255).all()
    assert bpy.ops.vertx_artist.layer_view(layer="Base") == {'FINISHED'}  # RGBA: alpha (255) as grey
    assert views.modifier(a) == a.modifiers[-1] and members.modifier(a) == a.modifiers[0]
    assert (vx.evaluated(a, "Base") == 255).all()
    assert channels.viewing(obs["B"].data, "Base") and not channels.viewing(obs["C"].data, "Base")
    assert (vx.evaluated(obs["B"], "Base") == 255).all()
    tag("Base", 'R')  # a new tag switches the view off
    assert bpy.ops.vertx_artist.layer_view(layer="Base") == {'FINISHED'}
    assert (vx.evaluated(a, "Base")[:, :3] == 255).all()  # the effect's white, red as grey
    e.color = (0.4, 0.0, 0.0)
    assert (vx.evaluated(a, "Base")[:, :3] == 102).all()


# --- rename ---------------------------------------------------------------------------------------------------------

def test_rename_is_per_mesh():
    """A rename renames the layer on the active object's mesh only: its tag follows; the stack's other meshes and its
    effects (base, source, mask) keep the old name."""
    obs = stacked()
    a, b, c = obs["A"], obs["B"], obs["C"]
    st = members.stack_of(a).vertx_stack
    assert bpy.ops.vertx_artist.effect_add(kind='LAYER') == {'FINISHED'}
    st.effects[-1].source = "Paint"
    st.effects[-1].mask = "M"
    tag("M", 'A')
    activate_layer(a, "M")
    a.data.vertx_layer_name = "Mask Layer"
    assert "Mask Layer" in a.data.color_attributes and "M" not in a.data.color_attributes
    assert channels.get(a.data, "Mask Layer") == 'A'
    for ob in (b, c):
        assert "M" in ob.data.color_attributes and "Mask Layer" not in ob.data.color_attributes, ob.name
    assert channels.get(b.data, "M") == 'A'
    assert st.effects[-1].mask == "M" and st.effects[-1].source == "Paint"
    activate_layer(a, "Base")
    a.data.vertx_layer_name = "Ground"
    assert st.base == "Base" and b.data.color_attributes.active_color_name == "Base"
    assert (vx.evaluated(a, "Ground") == GREY).all()  # A lost the base: no effects on it (the panel warns)
    assert not (vx.evaluated(b, "Base") == GREY).all()  # B still has them
    a.data.vertx_layer_name = "Paint"  # taken: made unique (Blender would replace the other attribute)
    assert a.data.color_attributes.active_color_name == "Paint.001" and "Paint" in a.data.color_attributes


def test_rename_of_a_mesh_in_no_stack_and_in_edit_mode():
    vx.reset_file()
    x = vx.strip("X", {"Paint": PAINT})
    y = vx.strip("Y", {"Paint": PAINT})
    vx.activate(x)
    tag("Paint", 'R')
    x.data.vertx_layer_name = "Red"
    assert list(x.data.color_attributes.keys()) == ["Red"] and channels.get(x.data, "Red") == 'R'
    assert list(y.data.color_attributes.keys()) == ["Paint"]
    obs = stacked()
    for o in obs.values():
        o.select_set(o.name in ("A", "B"))
    bpy.ops.object.mode_set(mode='EDIT')
    obs["A"].data.vertx_layer_name = "Edited"
    bpy.context.view_layer.update()
    assert obs["B"].data.color_attributes.active_color_name == "Base"
    assert members.stack_of(obs["A"]).vertx_stack.base == "Base"
    bpy.ops.object.mode_set(mode='OBJECT')
    assert list(obs["A"].data.color_attributes.keys())[0] == "Edited"
    assert list(obs["B"].data.color_attributes.keys())[0] == "Base"


def native():
    vx.mod("layers.model")._on_name()


def test_native_rename_is_followed():
    """A rename in Blender's own Color Attributes list (the attribute's name set directly) is followed on that mesh:
    its tag keeps to the layer; the stack's other meshes and its effects stay as they are; in Edit Mode too.
    Blender publishes a rename made in its UI on the message bus, which does not run headless (and a rename from Python
    publishes nothing): `native` calls the add-on's message bus callback as Blender would
    (tests/gui/gui_native_rename.py renames in the real list)."""
    obs = stacked()
    a, b, c = obs["A"], obs["B"], obs["C"]
    st = members.stack_of(a).vertx_stack
    assert bpy.ops.vertx_artist.effect_add(kind='LAYER') == {'FINISHED'}
    st.effects[-1].source = "Paint"
    st.effects[-1].mask = "M"
    tag("M", 'A')
    bpy.context.view_layer.update()
    a.data.color_attributes["M"].name = "Mask Layer"
    native()
    assert channels.get(a.data, "Mask Layer") == 'A' and channels.get(a.data, "M") != 'A'
    for ob in (b, c):
        assert "M" in ob.data.color_attributes and "Mask Layer" not in ob.data.color_attributes, ob.name
    assert st.effects[-1].mask == "M"
    a.data.color_attributes["Base"].name = "Ground"
    native()
    assert st.base == "Base" and "Ground" not in b.data.color_attributes
    for o in obs.values():
        o.select_set(o.name in ("A", "B"))
    bpy.ops.object.mode_set(mode='EDIT')
    tag("Paint", 'R')
    a.data.color_attributes["Paint"].name = "Coat"
    native()
    assert channels.get(a.data, "Coat") == 'R' and st.effects[-1].source == "Paint"
    assert "Coat" not in b.data.color_attributes
    bpy.ops.object.mode_set(mode='OBJECT')
    # a mesh in no stack: its tag keeps to the layer
    vx.reset_file()
    x = vx.strip("X", {"Paint": PAINT, "Base": GREY})
    vx.activate(x)
    tag("Paint", 'R')
    bpy.context.view_layer.update()
    x.data.color_attributes["Paint"].name = "Red"
    native()
    assert channels.get(x.data, "Red") == 'R'


# --- masks ----------------------------------------------------------------------------------------------------------

def test_mask_channel_follows_the_tag():
    obs = stacked()
    a = obs["A"]
    ng = members.stack_of(a)
    assert bpy.ops.vertx_artist.effect_add(kind='SOLID') == {'FINISHED'}
    e = ng.vertx_stack.effects[-1]
    e.color = (1.0, 1.0, 1.0)
    e.mask = "M"
    alpha = PAINT[:, 3:4] / 255  # RGBA: the mask is M's alpha
    want = np.rint(100 + (255 - 100) * alpha).astype(int)
    assert (np.abs(vx.evaluated(a, "Base")[:, :3].astype(int) - want) <= 1).all()
    for t, c in (('RGB', 0), ('R', 0), ('G', 1), ('B', 2), ('A', 3), ('RG', 0), ('RB', 0), ('GB', 1)):
        tag("M", t)
        fac = PAINT[:, c:c + 1] / 255  # display bytes: 128 is half
        want = np.rint(100 + (255 - 100) * fac).astype(int)
        assert (np.abs(vx.evaluated(a, "Base")[:, :3].astype(int) - want) <= 1).all(), t
        assert channels.get(obs["B"].data, "M") == t and channels.get(obs["C"].data, "M") == 'RGBA'


def test_mask_warning_and_selection_buttons_use_the_tags_channel():
    obs = stacked()
    a = obs["A"]
    ng = members.stack_of(a)
    for ob in (a, obs["B"]):  # M painted black / white in RGB, alpha 255: the "painted in color" case
        attrs.write_all(ob, "M", np.repeat(np.array([[0, 0, 0, 255], [255, 255, 255, 255]], np.uint8), N // 2, 0))
    assert bpy.ops.vertx_artist.effect_add(kind='SOLID') == {'FINISHED'}
    e = ng.vertx_stack.effects[-1]
    e.mask = "M"
    assert masks.in_rgb(ng, "M")
    tag("M", 'A')
    assert not masks.in_rgb(ng, "M")  # an 'A' layer: its colours mean nothing
    tag("M", 'R')
    assert not masks.in_rgb(ng, "M")  # read from red: nothing to warn about
    for o in obs.values():
        o.select_set(o.name in ("A", "B"))
    vx.activate(a)
    a.select_set(True)
    obs["B"].select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.mesh.select_all(action='DESELECT')
    bm = bmesh.from_edit_mesh(a.data)
    bm.faces.ensure_lookup_table()
    for i in range(8):
        bm.faces[i].select_set(True)
    bmesh.update_edit_mesh(a.data)
    assert bpy.ops.vertx_artist.effect_mask(mode='REPLACE') == {'FINISHED'}
    got = vx.read_u8(a, "M")
    assert (got[:32, 0] == 255).all() and (got[32:, 0] == 0).all()
    assert (got[:, 3] == 255).all() and (got[:, 1:3] == np.repeat([0, 255], N // 2)[:, None]).all()  # only red


# --- operators ------------------------------------------------------------------------------------------------------

def test_add_layer_one_click_in_both_modes():
    ob = one()
    assert bpy.ops.vertx_artist.layer_add() == {'FINISHED'}
    me = ob.data
    assert me.color_attributes.active_color_name == "Color"
    assert (vx.read_u8(ob, "Color") == 255).all()
    edit(ob)
    assert bpy.ops.vertx_artist.layer_add(color=(1.0, 0.0, 0.0, 0.5)) == {'FINISHED'}
    assert me.color_attributes.active_color_name == "Color.001"
    assert (vx.read_u8(ob, "Color.001") == (255, 0, 0, 128)).all()


def test_viewport_follows_the_active_layer_set_by_the_operators():
    """Add, Remove and Bake Alpha set the active layer from Python, which sends no depsgraph update by itself: in Edit
    Mode the viewport (the evaluated mesh) stayed on the old layer."""
    def shown():
        return ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).data.color_attributes.active_color_name
    ob = one({"Paint": PAINT, "Paint_alpha": old_alpha(PAINT)})
    edit(ob)
    assert shown() == "Paint"
    assert bpy.ops.vertx_artist.layer_add() == {'FINISHED'}
    assert shown() == "Color"
    assert bpy.ops.vertx_artist.layer_remove() == {'FINISHED'}
    assert shown() == ob.data.color_attributes.active_color_name != "Color"
    activate_layer(ob, "Paint_alpha")
    assert bpy.ops.vertx_artist.bake_alpha() == {'FINISHED'}
    assert shown() == "Paint"


def test_add_layer_from_channels():
    ob = one()
    r = bpy.ops.vertx_artist.layer_add_channels(layer_name="Mix", channels='RGB', r_channel="Paint",
                                                g_channel='None', g_channel_value=0.5, b_channel="Paint")
    assert r == {'FINISHED'}
    got = vx.read_u8(ob, "Mix")
    assert (got[:, 0] == PAINT[:, 0]).all() and (got[:, 1] == 128).all() and (got[:, 2] == PAINT[:, 2]).all()
    assert (got[:, 3] == 255).all() and channels.get(ob.data, "Mix") == 'RGB'
    edit(ob)
    assert bpy.ops.vertx_artist.layer_add_channels(layer_name="Alpha", channels='A', a_channel="Paint") == {'FINISHED'}
    got = vx.read_u8(ob, "Alpha")
    assert (got[:, 3] == PAINT[:, 3]).all() and (got[:, :3] == 0).all()
    assert channels.get(ob.data, "Alpha") == 'A' and ob.data.color_attributes.active_color_name == "Alpha"
    assert views.modifier(ob) is not None
    # a channel's sources: layers holding that channel ('R' for R only, 'A' for A only)
    bpy.ops.object.mode_set(mode='OBJECT')
    assert bpy.ops.vertx_artist.layer_add_channels(layer_name="Red", channels='R', r_channel="Paint") == {'FINISHED'}
    ops = vx.mod("layers.ops")
    names = {ch: {i[0] for i in ops._sources(ch)(None, bpy.context)} for ch in "RGA"}
    assert names == {'R': {'None', "Paint", "Base", "Mix", "Red"}, 'G': {'None', "Paint", "Base", "Mix"},
                     'A': {'None', "Paint", "Base", "Alpha"}}, names
    assert bpy.ops.vertx_artist.layer_add_channels(channels='R') == {'FINISHED'}  # default name, flat values white
    assert ob.data.color_attributes.active_color_name == "Color"
    assert (vx.read_u8(ob, "Color") == (255, 0, 0, 255)).all()
    assert "extract_alpha" not in dir(bpy.ops.vertx_artist)  # gone: the view toggle shows alpha


def test_remove_layer_drops_its_tag():
    ob = one()
    tag("Paint", 'A')
    assert bpy.ops.vertx_artist.layer_remove() == {'FINISHED'}
    me = ob.data
    assert "Paint" not in me.color_attributes and len(me.vertx_tags) == 0 and views.modifier(ob) is None
    assert me.color_attributes.active_color_name == "Base"  # (the next one is active: the API's remove left none)
    me.color_attributes.new("Paint", 'BYTE_COLOR', 'CORNER')
    assert channels.get(me, "Paint") == 'RGBA'


def test_render_toggle_and_tag_across_the_stack():
    obs = stacked()
    a = obs["A"]
    assert bpy.ops.vertx_artist.layer_render(layer="Paint") == {'FINISHED'}
    assert a.data.color_attributes.render_color_index == a.data.color_attributes.find("Paint")
    tag("Paint", 'B')
    assert [channels.get(o.data, "Paint") for o in obs.values()] == ['B', 'B', 'RGBA']


def test_tag_editing_lock():
    vx.reset_file()
    assert not bpy.context.scene.vertx_edit_tags
    assert bpy.ops.vertx_artist.toggle_tag_editing() == {'FINISHED'}
    assert bpy.context.scene.vertx_edit_tags
    assert bpy.ops.vertx_artist.toggle_tag_editing() == {'FINISHED'}
    assert not bpy.context.scene.vertx_edit_tags


def old_alpha(src):
    """A v3.5.3 "<name>_alpha" layer of `src`'s alpha: untagged, the value as grey in RGB, alpha 255."""
    old = src.copy()
    old[:, :3] = src[:, 3:4]
    old[:, 3] = 255
    return old


def test_bake_alpha():
    """Only an old "<name>_alpha" layer is baked (into "<name>", at once), on every selected mesh that has one; an 'A'
    layer is not offered (the alpha view and Add Layer from Channels cover it)."""
    vx.reset_file()
    x = vx.strip("X", {"Paint": PAINT, "Other": GREY, "Paint_alpha": old_alpha(PAINT[::-1].copy())})
    y = vx.strip("Y", {"Paint": PAINT[::-1].copy(), "Paint_alpha": old_alpha(PAINT)})
    for ob in (x, y):
        activate_layer(ob, "Paint_alpha")
    vx.activate(x)
    y.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    assert bpy.ops.vertx_artist.bake_alpha('INVOKE_DEFAULT') == {'FINISHED'}  # no dialog
    for ob, rgb, alpha in ((x, PAINT, PAINT[::-1]), (y, PAINT[::-1], PAINT)):
        me = ob.data
        assert "Paint_alpha" not in me.color_attributes and me.color_attributes.active_color_name == "Paint"
        got = vx.read_u8(ob, "Paint")
        assert (got[:, :3] == rgb[:, :3]).all() and (got[:, 3] == alpha[:, 3]).all()
    bpy.ops.object.mode_set(mode='OBJECT')
    assert list(x.data.color_attributes.keys()) == ["Paint", "Other"]
    # not offered: an 'A' layer, a "<name>_alpha" with a tag, one whose "<name>" is missing or not RGBA
    ob = one({"Paint": PAINT, "Paint_alpha": old_alpha(PAINT), "Lone_alpha": old_alpha(PAINT)})
    assert bpy.ops.vertx_artist.layer_add_channels(layer_name="Mask", channels='A', a_channel="Paint") == {'FINISHED'}
    assert not bpy.ops.vertx_artist.bake_alpha.poll()
    activate_layer(ob, "Lone_alpha")
    assert not bpy.ops.vertx_artist.bake_alpha.poll()
    activate_layer(ob, "Paint_alpha")
    assert bpy.ops.vertx_artist.bake_alpha.poll()
    tag("Paint_alpha", 'R')
    assert not bpy.ops.vertx_artist.bake_alpha.poll()
    tag("Paint_alpha", 'RGBA')
    tag("Paint", 'RGB')
    assert not bpy.ops.vertx_artist.bake_alpha.poll()


# --- review fixes ---------------------------------------------------------------------------------------------------

def test_retag_clears_the_view():
    ob = one()
    tag("Paint", 'R')
    assert bpy.ops.vertx_artist.layer_view(layer="Paint") == {'FINISHED'}
    tag("Paint", 'RGB')
    assert views.modifier(ob) is None  # nothing can be viewed on an RGB layer, and its row has no toggle
    tag("Paint", 'RGBA')
    assert not channels.viewing(ob.data, "Paint") and (vx.evaluated(ob, "Paint") == PAINT).all()


def test_views_of_the_other_objects_follow():
    obs = stacked()
    a, b = obs["A"], obs["B"]
    tag("M", 'A')
    for o in (b, a):
        vx.activate(o)
        activate_layer(o, "M")
    assert (vx.evaluated(b, "M") == grey_of(PAINT, 3)).all()  # B is not active: its view follows the tag
    # linked duplicates: the active layer belongs to the mesh, so both objects show it
    vx.reset_file()
    l1 = vx.strip("L1", {"Base": GREY, "Paint": PAINT})
    l2 = bpy.data.objects.new("L2", l1.data)
    bpy.context.scene.collection.objects.link(l2)
    vx.activate(l1)
    tag("Paint", 'A')
    activate_layer(l1, "Paint")
    assert (vx.evaluated(l2, "Paint") == grey_of(PAINT, 3)).all()
    l1.data.vertx_layer_name = "Coat"  # L2 is not active: its view follows the rename
    assert (vx.evaluated(l2, "Coat") == grey_of(PAINT, 3)).all()


def test_rename_onto_a_stale_tag():
    ob = one()
    tag("Paint", 'R')
    item = ob.data.vertx_tags.add()  # left behind by a layer "Spare" removed in Blender's own list
    item.name, item.tag = "Spare", 'A'
    ob.data.vertx_layer_name = "Spare"
    assert [t.name for t in ob.data.vertx_tags] == ["Spare"] and channels.get(ob.data, "Spare") == 'R'


def test_rename_keeps_the_layer_switched_off():
    ob = one()
    assert bpy.ops.vertx_artist.toggle_layer(name="Paint") == {'FINISHED'}
    ob.data.vertx_layer_name = "Coat"
    assert "Coat" in bpy.context.scene.vertx_hidden_layers


def test_swatch_shows_what_the_layer_shows_after_an_edit():
    ob = one()
    edit(ob)
    tag("Paint", 'R')
    table.get()
    sw = next(s for s in vx.shown_swatches() if tuple(attrs.to_u8(s.color)) == (40, 0, 0))
    sw.color = (1.0, 128 / 255, 64 / 255)
    assert (vx.read_u8(ob, "Paint")[64:128] == (255, 180, 60, 90)).all()
    assert tuple(attrs.to_u8(sw.color)) == (255, 0, 0)


def test_bake_alpha_keeps_a_render_layer():
    ob = one({"Paint": PAINT, "Paint_alpha": old_alpha(PAINT)})
    me = ob.data
    activate_layer(ob, "Paint_alpha")
    assert bpy.ops.vertx_artist.layer_render(layer="Paint_alpha") == {'FINISHED'}
    assert bpy.ops.vertx_artist.bake_alpha() == {'FINISHED'}
    assert me.color_attributes.render_color_index >= 0
    assert me.attributes.default_color_name in me.color_attributes


def test_bake_alpha_folds_an_old_alpha_layer():
    """A v3.5.3 "<name>_alpha" layer: untagged, its value as grey in RGB."""
    old = PAINT.copy()
    old[:, :3] = PAINT[::-1, 3:4]
    old[:, 3] = 255
    ob = one({"Paint": PAINT, "Paint_alpha": old})
    activate_layer(ob, "Paint_alpha")
    assert bpy.ops.vertx_artist.bake_alpha.poll()
    assert bpy.ops.vertx_artist.bake_alpha('INVOKE_DEFAULT') == {'FINISHED'}  # no dialog
    got = vx.read_u8(ob, "Paint")
    assert (got[:, :3] == PAINT[:, :3]).all() and (got[:, 3] == PAINT[::-1, 3]).all()
    assert list(ob.data.color_attributes.keys()) == ["Paint"]


def test_two_channel_tags():
    """RG, RB and GB (v3.5.3 had them): the tools show and write those two channels and leave the rest alone."""
    px = np.array([[200, 40, 60, 20]], np.uint8)
    for t, shown, written, mask in (('RG', (200, 40, 0), (10, 20, 0, 0), (True, True, False, False)),
                                    ('RB', (200, 0, 60), (10, 0, 30, 0), (True, False, True, False)),
                                    ('GB', (0, 40, 60), (0, 20, 30, 0), (False, True, True, False))):
        assert tuple(channels.shown(px, t)[0]) == (*shown, 0), t
        rgba, m = channels.written((10, 20, 30), t)
        assert tuple(rgba) == written and tuple(m) == mask, t
        assert t not in channels.VIEWABLE


def test_effects_modifier_goes_first_past_the_view_modifier():
    ob = one()
    ob.modifiers.new("Sub", 'SUBSURF')
    tag("Paint", 'A')  # the view modifier, pinned last
    assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}
    assert [m.name for m in ob.modifiers] == [members.NAME, "Sub", views.NAME]
