"""Effect masks (plan 12.4 item 18, 12.18, 12.21): a colour layer whose alpha says where an effect applies, made by
Add (Selection Only) or picked by hand; Replace / Add / Subtract / Clear; which layers the add-on deletes; the warning
and Convert to Alpha for a mask painted in colour.

References: which corners a selection covers is written out here from the bmesh (vertex / edge mode: corners of
selected vertices on visible faces; face mode: corners of selected faces), and the expected colours are plain white over
grey, so nothing is read back through the add-on's own selection code."""
import bmesh
import bpy
import numpy as np
import vx

members = vx.mod("stack.members")
masks = vx.mod("stack.masks")
attrs = vx.mod("core.attrs")
table = vx.mod("core.table")
setup = vx.mod("colors.setup")

GREY = np.tile(np.array([100, 100, 100, 255], np.uint8), (256, 1))
WHITE = np.array([255, 255, 255], np.uint8)


def scene():
    """Stack "Part" with strips A and B; stack "Other" with strip C. A is active."""
    vx.reset_file()
    part, other = bpy.data.collections.new("Part"), bpy.data.collections.new("Other")
    for c in (part, other):
        bpy.context.scene.collection.children.link(c)
    obs = {n: vx.strip(n, {"Base": GREY}, c) for n, c in (("A", part), ("B", part), ("C", other))}
    for n in ("C", "A"):
        vx.activate(obs[n])
        assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}
    return obs


def edit(obs, names, faces=(), verts=(), mode=(False, False, True), hide=()):
    """Edit Mode on these objects (the first active). On the first one: `hide` faces hidden, then `faces` or `verts`
    selected."""
    for o in bpy.context.view_layer.objects:
        o.select_set(o.name in names)
    bpy.context.view_layer.objects.active = obs[names[0]]
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.context.tool_settings.mesh_select_mode = mode
    bpy.ops.mesh.select_all(action='DESELECT')
    me = obs[names[0]].data
    bm = bmesh.from_edit_mesh(me)
    bm.faces.ensure_lookup_table()
    bm.verts.ensure_lookup_table()
    for i in hide:
        bm.faces[i].hide_set(True)
    for i in faces:
        bm.faces[i].select_set(True)
    for i in verts:
        bm.verts[i].select_set(True)
    bmesh.update_edit_mesh(me)


def covered(ob):
    """Reference: per corner (face order), is it covered by the selection of this edit mesh."""
    bm = bmesh.from_edit_mesh(ob.data)
    face_mode = tuple(bpy.context.tool_settings.mesh_select_mode) == (False, False, True)
    return np.array([f.select if face_mode else (loop.vert.select and not f.hide)
                     for f in bm.faces for loop in f.loops])


def add_solid(selection_only=True):
    assert bpy.ops.vertx_artist.effect_add(kind='SOLID', selection_only=selection_only) == {'FINISHED'}
    ng = members.stack_of(bpy.context.active_object)
    e = ng.vertx_stack.effects[-1]
    e.color = (1, 1, 1)
    return ng, e


def white(ob):
    """Per corner: does the viewport show white (the effect) rather than the grey base."""
    out = vx.evaluated(ob, "Base")[:, :3]
    assert ((out == WHITE).all(1) | (out == GREY[0, :3]).all(1)).all(), "neither white nor grey"
    return (out == WHITE).all(1)


def mask_of(ob, e):
    """The alpha of the effect's mask layer on this mesh (None: the mesh lacks the layer)."""
    if e.mask not in ob.data.color_attributes:
        return None
    return vx.read_u8(ob, e.mask)[:, 3]


def test_add_on_the_selection_face_mode():
    obs = scene()
    edit(obs, ["A", "B", "C"], faces=[3, 4, 10])
    on = covered(obs["A"])
    assert on.sum() == 12
    ng, e = add_solid()
    assert e.mask == "Mask" and e.mask_made
    assert (vx.read_u8(obs["A"], "Mask")[:, :3] == 255).all()  # RGB white, the mask in alpha
    assert (mask_of(obs["A"], e) == np.where(on, 255, 0)).all()
    assert mask_of(obs["B"], e) is None  # nothing on there: no attribute needed, off
    assert "Mask" not in obs["C"].data.color_attributes  # another stack's mesh is left alone
    assert (white(obs["A"]) == on).all() and not white(obs["B"]).any() and not white(obs["C"]).any()
    # stored colours untouched; the mask did not become the active or render layer
    assert (vx.read_u8(obs["A"], "Base") == GREY).all()
    assert obs["A"].data.color_attributes.active_color_name == "Base"
    assert table.layer_of(obs["A"]) == "Base"


def test_add_on_the_selection_vertex_mode_skips_hidden_faces():
    obs = scene()
    # vertices 10, 11 are shared by faces 4 and 5; face 5 hidden (it also hides nothing else selected)
    edit(obs, ["A"], verts=[10, 11, 40], mode=(True, False, False), hide=[5])
    on = covered(obs["A"])
    starts = 4 * np.arange(64)  # strip quads: 4 corners each
    # vertices 10, 11 are corners of quads 4 and 5 (5 hidden), vertex 40 of quads 19 and 20: 2 + 1 + 1 corners
    assert on.sum() == 4 and not on[starts[5]:starts[5] + 4].any(), on.sum()
    ng, e = add_solid()
    assert (mask_of(obs["A"], e) == np.where(on, 255, 0)).all()


def test_no_mask_without_selection_switch_off_or_object_mode():
    obs = scene()
    edit(obs, ["A"])  # nothing selected
    ng, e = add_solid()
    assert e.mask == "" and white(obs["A"]).all() and white(obs["B"]).all()
    edit(obs, ["A"], faces=[0])
    ng, e = add_solid(selection_only=False)
    assert e.mask == ""
    bpy.ops.object.mode_set(mode='OBJECT')
    ng, e = add_solid()
    assert e.mask == "" and "Mask" not in obs["A"].data.color_attributes


def test_replace_add_subtract_clear_across_meshes():
    obs = scene()
    edit(obs, ["A", "B"], faces=[0, 1])
    ng, e = add_solid()
    a0 = covered(obs["A"])
    assert (white(obs["A"]) == a0).all() and not white(obs["B"]).any()
    # Subtract face 1, Add faces 7 on A and 2 on B
    bpy.ops.mesh.select_all(action='DESELECT')
    bm = bmesh.from_edit_mesh(obs["A"].data)
    bm.faces.ensure_lookup_table()
    bm.faces[1].select_set(True)
    bmesh.update_edit_mesh(obs["A"].data)
    sub = covered(obs["A"])
    assert bpy.ops.vertx_artist.effect_mask(mode='SUBTRACT') == {'FINISHED'}
    assert (white(obs["A"]) == (a0 & ~sub)).all()
    bpy.ops.mesh.select_all(action='DESELECT')
    for name, f in (("A", 7), ("B", 2)):
        bm = bmesh.from_edit_mesh(obs[name].data)
        bm.faces.ensure_lookup_table()
        bm.faces[f].select_set(True)
        bmesh.update_edit_mesh(obs[name].data)
    add_a, add_b = covered(obs["A"]), covered(obs["B"])
    assert bpy.ops.vertx_artist.effect_mask(mode='ADD') == {'FINISHED'}
    assert (white(obs["A"]) == ((a0 & ~sub) | add_a)).all() and (white(obs["B"]) == add_b).all()
    # Replace with B's face alone: A all off
    bpy.ops.mesh.select_all(action='DESELECT')
    bm = bmesh.from_edit_mesh(obs["B"].data)
    bm.faces.ensure_lookup_table()
    bm.faces[5].select_set(True)
    bmesh.update_edit_mesh(obs["B"].data)
    rep = covered(obs["B"])
    assert bpy.ops.vertx_artist.effect_mask(mode='REPLACE') == {'FINISHED'}
    assert not white(obs["A"]).any() and (white(obs["B"]) == rep).all()
    # nothing selected: each selection mode cancels, nothing changes
    bpy.ops.mesh.select_all(action='DESELECT')
    for mode in ('REPLACE', 'ADD', 'SUBTRACT'):
        assert bpy.ops.vertx_artist.effect_mask(mode=mode) == {'CANCELLED'}
    assert (white(obs["B"]) == rep).all()
    # Clear: everywhere; the attribute goes with its last user
    assert bpy.ops.vertx_artist.effect_mask(mode='CLEAR') == {'FINISHED'}
    assert e.mask == "" and white(obs["A"]).all() and white(obs["B"]).all()
    assert all("Mask" not in obs[n].data.color_attributes for n in "AB")
    assert bpy.ops.vertx_artist.effect_mask(mode='CLEAR') == {'CANCELLED'}
    assert bpy.ops.vertx_artist.effect_mask(mode='ADD') == {'CANCELLED'}  # no mask is everywhere already


def test_subtract_from_no_mask_and_object_mode_meshes():
    """Subtract on an effect without a mask: everywhere but the selection, also on the meshes not in Edit Mode (their
    attribute is written through the mesh data and must not become their active or render layer)."""
    obs = scene()
    bare = obs["B"].data  # B gets a second layer, Extra, as its render layer, Base active
    bare.color_attributes.new("Extra", 'BYTE_COLOR', 'CORNER')
    bare.color_attributes.render_color_index = bare.color_attributes.find("Extra")
    empty = vx.strip("D", None, bpy.data.collections["Part"])  # no colour layer at all
    bpy.context.view_layer.update()
    assert members.stack_of(empty) == members.stack_of(obs["A"])
    edit(obs, ["A"], faces=[2])
    ng, e = add_solid()
    assert bpy.ops.vertx_artist.effect_mask(mode='CLEAR') == {'FINISHED'}
    assert bpy.ops.vertx_artist.effect_mask(mode='SUBTRACT') == {'FINISHED'}
    assert (white(obs["A"]) == ~covered(obs["A"])).all() and white(obs["B"]).all()
    cas = bare.color_attributes
    assert e.mask in cas and cas.active_color_name == "Base" and cas[cas.render_color_index].name == "Extra"
    cas = empty.data.color_attributes  # a new colour attribute would become active and render here
    assert e.mask in cas and cas.active_color is None and cas.render_color_index == -1


def test_each_mask_its_own_layer_deleted_with_its_effect():
    obs = scene()
    edit(obs, ["A"], faces=[0])
    got = []
    for _ in range(3):
        ng, e = add_solid()
        got.append(e.mask)
    st = ng.vertx_stack
    assert got == ["Mask", "Mask.001", "Mask.002"]
    me = obs["A"].data
    st.active_index = 1
    assert bpy.ops.vertx_artist.effect_remove('EXEC_DEFAULT') == {'FINISHED'}
    assert "Mask.001" not in me.color_attributes and {"Mask", "Mask.002"} <= set(me.color_attributes.keys())
    st.active_index = 0
    st.effects[1].mask = "Mask"  # another effect picks the first one's layer: it stays while that one uses it
    assert bpy.ops.vertx_artist.effect_mask(mode='CLEAR') == {'FINISHED'}
    assert "Mask" in me.color_attributes and st.effects[0].mask == ""
    # the layer the add-on made for an effect is the user's once the user picked another one by hand
    st.active_index = 1
    st.effects[1].mask = "Mask.002"
    assert bpy.ops.vertx_artist.effect_mask(mode='CLEAR') == {'FINISHED'}
    assert "Mask.002" in me.color_attributes
    # each effect still sees its own layer: a new one on face 0 like the others
    ng, e = add_solid()
    assert (mask_of(obs["A"], e) == np.where(covered(obs["A"]), 255, 0)).all()


def test_a_copied_gradient_shares_its_mask_layer():
    """A copied gradient carries its original's mask: one layer, written for both; it goes with the last of them."""
    obs = scene()
    edit(obs, ["A"], faces=[0, 1])
    assert bpy.ops.vertx_artist.effect_add(kind='GRADIENT') == {'FINISHED'}
    ng = members.stack_of(obs["A"])
    st = ng.vertx_stack
    bpy.ops.object.mode_set(mode='OBJECT')
    gob = st.effects[0].gradient
    copy = gob.copy()
    copy.data = gob.data.copy()
    gob.users_collection[0].objects.link(copy)
    bpy.context.view_layer.update()  # the copies rule adds its effect, with the same mask
    assert len(st.effects) == 2 and st.effects[1].mask == st.effects[0].mask == "Mask"
    edit(obs, ["A"], faces=[9])
    st.active_index = 1
    assert bpy.ops.vertx_artist.effect_mask(mode='ADD') == {'FINISHED'}
    a, b = st.effects
    assert a.mask == b.mask == "Mask" and (mask_of(obs["A"], a) == mask_of(obs["A"], b)).all()
    for i in (0, 0):
        assert "Mask" in obs["A"].data.color_attributes
        st.active_index = i
        assert bpy.ops.vertx_artist.effect_remove('EXEC_DEFAULT') == {'FINISHED'}
    assert "Mask" not in obs["A"].data.color_attributes


def test_a_mask_layer_is_an_ordinary_layer():
    obs = scene()
    edit(obs, ["A"], faces=[0])
    ng, e = add_solid()
    assert "Mask" in members.layer_names(ng)  # offered in every layer field
    obs["A"].data.color_attributes.active_color_name = "Mask"  # the user makes it the active layer
    assert table.layer_of(obs["A"]) == "Mask" and setup.case(obs["A"]) is None  # the colour tools work on it


def test_object_mode_fix_buttons():
    """Object Mode: the first-run buttons work on the selected meshes and the active one (the Effects panel offers
    them before Create Effects)."""
    vx.reset_file()
    a, b = vx.strip("A"), vx.strip("B")
    c = vx.strip("C")
    a.data.color_attributes.new("F", 'FLOAT_COLOR', 'POINT')
    a.data.color_attributes.active_color_name = "F"
    for o, sel in ((a, True), (b, True), (c, False)):
        o.select_set(sel)
    bpy.context.view_layer.objects.active = b
    assert setup.case(a) == 'CONVERT' and setup.case(b) == 'ADD'
    assert bpy.ops.vertx_artist.add_color_layer() == {'FINISHED'}
    assert table.layer_of(b) == "Color" and len(c.data.color_attributes) == 0 and setup.case(a) == 'CONVERT'
    assert bpy.ops.vertx_artist.convert_color_layer() == {'FINISHED'}
    assert table.layer_of(a) == "F"
    vx.activate(a)
    assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}


def test_mask_on_a_mesh_without_colour_layers_keeps_it_without_active_ones():
    obs = scene()
    bare = vx.strip("Bare", None, bpy.data.collections["Part"])
    bpy.context.view_layer.update()
    edit(dict(obs, Bare=bare), ["Bare", "A"], faces=[0, 1])
    assert members.stack_of(bare) == members.stack_of(obs["A"])
    ng, e = add_solid()
    me = bare.data
    assert e.mask in me.color_attributes, "the mask was not written on the selection"
    assert not me.color_attributes.active_color_name and not me.attributes.default_color_name, \
        (me.color_attributes.active_color_name, me.attributes.default_color_name)


# --- a colour layer as the mask (plan 12.21) -----------------------------------------------------------------------
def layer(ob, name, rgba):
    a = ob.data.color_attributes.new(name, 'BYTE_COLOR', 'CORNER')
    a.data.foreach_set("color_srgb", (np.asarray(rgba) / 255).astype(np.float32).ravel())


def test_a_colour_layer_as_the_mask_and_the_selection_writes_its_alpha():
    obs = scene()
    paint = (np.arange(256) % 2) * 255  # every other corner on, in alpha; RGB varies (a painted layer)
    i = np.arange(256)
    layer(obs["A"], "Paint", np.stack([i, (i * 7) % 256, (i * 13) % 256, paint], 1))
    rgb_before = vx.read_u8(obs["A"], "Paint")[:, :3]
    vx.activate(obs["A"])
    ng, e = add_solid(selection_only=False)
    assert "Paint" in members.layer_names(ng)
    e.mask = "Paint"
    assert not e.mask_made and not masks.in_rgb(ng, "Paint")
    assert (white(obs["A"]) == (paint == 255)).all()
    assert not white(obs["B"]).any()  # B has no such layer: off there
    # Add from the selection writes the alpha of the user's layer, nothing else
    edit(obs, ["A"], faces=[0, 1])
    sel = covered(obs["A"])
    assert bpy.ops.vertx_artist.effect_mask(mode='ADD') == {'FINISHED'}
    assert e.mask == "Paint" and (mask_of(obs["A"], e) == np.where(sel | (paint == 255), 255, 0)).all()
    assert (vx.read_u8(obs["A"], "Paint")[:, :3] == rgb_before).all()
    assert (white(obs["A"]) == (sel | (paint == 255))).all()
    # Clear drops the mask and leaves the user's layer alone
    assert bpy.ops.vertx_artist.effect_mask(mode='CLEAR') == {'FINISHED'}
    assert e.mask == "" and white(obs["A"]).all() and "Paint" in obs["A"].data.color_attributes


def test_a_mask_painted_in_colour_warns_and_converts_to_alpha():
    obs = scene()
    grey = (np.arange(256) % 3 == 0) * 255
    layer(obs["A"], "BW", np.stack([grey, grey, grey, np.full(256, 255)], 1))  # black / white in RGB, alpha flat
    vx.activate(obs["A"])
    ng, e = add_solid(selection_only=False)
    e.mask = "BW"
    assert masks.in_rgb(ng, "BW")  # nothing in alpha, the colours vary
    assert white(obs["A"]).all()  # (alpha 255 everywhere: the mask lets all through)
    assert bpy.ops.vertx_artist.mask_to_alpha() == {'FINISHED'}
    assert not masks.in_rgb(ng, "BW")
    got = vx.read_u8(obs["A"], "BW")
    assert (got[:, 3] == grey).all() and (got[:, :3] == 255).all()
    assert (white(obs["A"]) == (grey == 255)).all()
    e.mask = "Base"  # one colour everywhere: no mask to read, but nothing to convert either
    assert not masks.in_rgb(ng, "Base")


def test_the_warning_follows_painting_and_undo():
    """Pick a white layer as the mask, then paint it black and white in RGB with Set Color in Edit Mode: the warning
    is there at once (no rebuild needed); an undo that puts the white back takes it away again."""
    obs = scene()
    layer(obs["A"], "W", np.full((256, 4), 255))
    vx.activate(obs["A"])
    ng, e = add_solid(selection_only=False)
    e.mask = "W"
    assert not masks.in_rgb(ng, "W")
    obs["A"].data.color_attributes.active_color_name = "W"  # the user paints the mask layer
    edit(obs, ["A"], faces=[0, 1, 2])
    assert bpy.ops.vertx_artist.set_color('EXEC_DEFAULT', color=(0, 0, 0)) == {'FINISHED'}
    bpy.context.view_layer.update()
    assert masks.in_rgb(ng, "W")
    bpy.ops.object.mode_set(mode='OBJECT')  # "Ctrl+Z": the white back, then what undo_post runs
    layer_data = obs["A"].data.color_attributes["W"].data
    layer_data.foreach_set("color_srgb", np.ones(256 * 4, np.float32))
    table._on_restore()
    assert not masks.in_rgb(ng, "W")


def test_the_warning_is_computed_once_per_change():
    obs = scene()
    grey = (np.arange(256) % 3 == 0) * 255
    layer(obs["A"], "BW", np.stack([grey, grey, grey, np.full(256, 255)], 1))
    vx.activate(obs["A"])
    ng, e = add_solid(selection_only=False)
    e.mask = "BW"
    reads, snapshot = [0], attrs.snapshot

    def counted(ob):
        reads[0] += 1
        return snapshot(ob)
    masks.attrs.snapshot = counted
    try:
        for _ in range(5):  # five redraws
            assert masks.in_rgb(ng, "BW")
        assert reads[0] == 1, reads
    finally:
        masks.attrs.snapshot = snapshot


def test_convert_is_refused_on_a_layer_whose_colours_are_in_use():
    """The base, or a Color Layer effect's source, picked as a mask: the warning shows, Convert to Alpha does not run
    (it would replace the colours)."""
    obs = scene()
    i = np.arange(256)
    layer(obs["A"], "Dirt", np.stack([i, i, i, np.full(256, 255)], 1))
    vx.activate(obs["A"])
    ng, e = add_solid(selection_only=False)
    assert bpy.ops.vertx_artist.effect_add(kind='LAYER', selection_only=False) == {'FINISHED'}
    src = ng.vertx_stack.effects[-1]
    src.source = "Dirt"
    ng.vertx_stack.active_index = 0
    base = vx.read_u8(obs["A"], "Base").copy()
    base[::2, :3] = 40  # the base painted in two colours, alpha flat
    layer_data = obs["A"].data.color_attributes["Base"].data
    layer_data.foreach_set("color_srgb", (base / 255).astype(np.float32).ravel())
    table.mark_dirty(invalidate=True)
    for name in ("Base", "Dirt"):
        before = vx.read_u8(obs["A"], name).copy()
        e.mask = name
        assert masks.in_rgb(ng, name) and masks.in_use(ng, name, as_mask=False)
        assert not bpy.ops.vertx_artist.mask_to_alpha.poll()
        assert (vx.read_u8(obs["A"], name) == before).all()


def test_a_made_mask_layer_stays_while_anything_uses_it():
    """Remove / Clear delete a layer the add-on made for an effect only when no stack on those meshes uses its name:
    as a mask, as a Color Layer source or as the base."""
    obs = scene()
    edit(obs, ["A"], faces=[0])
    ng, e = add_solid()
    st = ng.vertx_stack
    assert e.mask == "Mask" and e.mask_made
    bpy.ops.object.mode_set(mode='OBJECT')
    assert bpy.ops.vertx_artist.effect_add(kind='LAYER', selection_only=False) == {'FINISHED'}
    st.effects[-1].source = "Mask"  # the user blends it as a Color Layer
    st.active_index = 0
    assert bpy.ops.vertx_artist.effect_mask(mode='CLEAR') == {'FINISHED'}
    assert "Mask" in obs["A"].data.color_attributes
    # as the base
    edit(obs, ["A"], faces=[1])
    ng, e = add_solid()
    made = e.mask
    bpy.ops.object.mode_set(mode='OBJECT')
    st.base = made
    st.active_index = len(st.effects) - 1
    assert bpy.ops.vertx_artist.effect_remove('EXEC_DEFAULT') == {'FINISHED'}
    assert made in obs["A"].data.color_attributes
    st.base = "Base"
    # a mesh shared with another stack (a linked duplicate in "Other"), whose effect uses the layer as its mask
    twin = bpy.data.objects.new("Twin", obs["A"].data)
    bpy.data.collections["Other"].objects.link(twin)
    bpy.context.view_layer.update()
    other = members.stack_of(obs["C"])
    assert members.stack_of(twin) == other
    edit(obs, ["A"], faces=[2])
    ng, e = add_solid()
    made = e.mask
    bpy.ops.object.mode_set(mode='OBJECT')
    vx.activate(obs["C"])
    assert bpy.ops.vertx_artist.effect_add(kind='SOLID', selection_only=False) == {'FINISHED'}
    other.vertx_stack.effects[-1].mask = made
    vx.activate(obs["A"])
    st.active_index = len(st.effects) - 1
    assert bpy.ops.vertx_artist.effect_remove('EXEC_DEFAULT') == {'FINISHED'}
    assert made in obs["A"].data.color_attributes


def test_effect_names():
    """A row shows the name the user typed, else its default: "Solid Color"; a Color Layer's layer name (following
    the layer), "(no layer)" without one; a gradient's object name (renamed through the row too)."""
    vx.reset_file()
    layers = {"Base": GREY, "Dirt": GREY, "Wear": GREY}
    ob = vx.strip("A", layers)
    vx.activate(ob)
    assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}
    ng = members.stack_of(ob)
    for kind in ('SOLID', 'LAYER', 'GRADIENT'):
        assert bpy.ops.vertx_artist.effect_add(kind=kind, selection_only=False) == {'FINISHED'}
    solid, layer, grad = ng.vertx_stack.effects
    assert solid.name == "Solid Color"
    assert layer.source == "Dirt" and layer.name == "Dirt"
    layer.source = "Wear"
    assert layer.name == "Wear"
    layer.source = ""
    assert layer.name == "(no layer)"
    layer.name = "My Wear"
    layer.source = "Dirt"
    assert layer.name == "My Wear"  # typed by the user: kept
    layer.name = ""
    assert layer.name == "Dirt"  # cleared: the default again
    layer.name = "Dirt"  # the default confirmed unchanged (double-click, Enter): not a typed name
    layer.source = "Wear"
    assert layer.name == "Wear"
    assert grad.name == grad.gradient.name and grad.name.startswith("Gradient")
    grad.name = "Sky"
    assert grad.gradient.name == "Sky" and grad.name == "Sky"
    undo = vx.mod("core.undo")
    bpy.ops.object.mode_set(mode='EDIT')
    grad.name = "Sea"  # in Edit Mode: an undo step of its own, as for any other effect's name
    assert grad.gradient.name == "Sea" and bpy.app.timers.is_registered(undo._push)
    undo.cancel()
    bpy.ops.object.mode_set(mode='OBJECT')


def test_a_new_color_layer_effect_skips_the_base_and_the_masks():
    obs = scene()
    edit(obs, ["A"], faces=[0])
    ng, e = add_solid()
    assert e.mask == "Mask"
    assert bpy.ops.vertx_artist.effect_add(kind='LAYER', selection_only=False) == {'FINISHED'}
    e = ng.vertx_stack.effects[-1]
    assert e.source == "" and e.name == "(no layer)"  # only Base and Mask: nothing to blend
    layer(obs["B"], "Dirt", GREY)
    assert bpy.ops.vertx_artist.effect_add(kind='LAYER', selection_only=False) == {'FINISHED'}
    assert ng.vertx_stack.effects[-1].source == "Dirt"
