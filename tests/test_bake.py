"""Bake: the baked bytes are exactly what the stack's modifier gives on the plain mesh (every target, a mask, a Color
Layer, a gradient over moved and rotated objects), hidden effects with All and Only Visible, a stack already off,
baking twice, linked duplicates, a hidden object, the user's modifiers and the channel view kept out, a stack reading
"Baked", skipped meshes, Edit Mode, and nothing left behind.
"""
import time

import bmesh
import bpy
import numpy as np
import vx
from test_stack import BASE, MASK, SRC

members = vx.mod("stack.members")
build = vx.mod("stack.build")
channels = vx.mod("core.channels")
views = vx.mod("layers.views")

LAYERS = {"Base": BASE, "Src": SRC, "Mask": MASK}
TARGETS = ('RGB', 'R', 'G', 'B', 'RG', 'RB', 'GB', 'ALPHA')


def scene():
    """Collection "Part" with a stack on strips A (moved and rotated) and B; A active. Effects: a gradient (Mix), a
    Color Layer of "Src" masked by "Mask", a Solid Color."""
    vx.reset_file()
    part = bpy.data.collections.new("Part")
    bpy.context.scene.collection.children.link(part)
    a, b = vx.strip("A", LAYERS, part), vx.strip("B", LAYERS, part)
    vx.activate(a)
    assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}
    ng = members.stack_of(a)
    for kind in ('GRADIENT', 'LAYER', 'SOLID'):
        assert bpy.ops.vertx_artist.effect_add(kind=kind) == {'FINISHED'}
        vx.activate(a)
    g, lay, solid = ng.vertx_stack.effects
    g.blend = 'MIX'
    g.gradient.vertx_gradient.stops[0].color = (0.9, 0.2, 0.1)
    lay.source, lay.blend, lay.strength = "Src", 'OVERLAY', 0.7
    lay.mask = "Mask"
    solid.color, solid.blend, solid.strength = (0.2, 0.6, 0.9), 'MULTIPLY', 0.8
    a.location, a.rotation_euler = (3.0, -2.0, 1.0), (0.3, 0.2, 0.9)
    return ng, a, b


def shown(*obs):
    """What the stack's modifier gives on each object now."""
    return [vx.evaluated(ob, "Base") for ob in obs]


def bake(effects='ALL', expect='FINISHED'):
    assert bpy.ops.vertx_artist.stack_bake(effects=effects) == {expect}


def baked(ob, name="Baked"):
    return vx.read_u8(ob, name)


def same(got, want, label):
    assert got.shape == want.shape and (got == want).all(), f"{label}: {int((got != want).any(1).sum())} corners differ"


def test_bake_is_the_stack_result_for_every_target():
    """Every target on the Solid Color and the Color Layer, with the mask and the gradient: exactly the bytes the
    modifier shows on each mesh; the base unchanged, the stack off, "Baked" the active and render layer."""
    ng, a, b = scene()
    st = ng.vertx_stack
    for target in TARGETS:
        st.enabled = True
        st.effects[1].target = st.effects[2].target = target
        want = shown(a, b)
        assert not (want[0] == want[1]).all(), "the gradient should differ on the moved object"
        bake()
        for ob, w in zip((a, b), want):
            same(baked(ob), w, f"{ob.name} {target}")
            same(baked(ob, "Base"), BASE, f"{ob.name} base")
            cas = ob.data.color_attributes
            assert cas.active_color_name == "Baked" and cas[cas.render_color_index].name == "Baked"
        assert not st.enabled and st.base == "Base"
        assert [a.name for a in a.data.color_attributes] == ["Base", "Src", "Mask", "Baked"]


def test_hidden_effects_all_and_only_visible():
    """Only Visible bakes what the viewport shows; All also the hidden ones. The eyes and the real group stay."""
    ng, a, b = scene()
    st = ng.vertx_stack
    want_all = shown(a)[0]
    st.effects[1].visible = False
    build.rebuild(ng)
    want_visible = shown(a)[0]
    assert not (want_all == want_visible).all()
    nodes = sorted(n.name for n in ng.nodes)
    bake('VISIBLE')
    same(baked(a), want_visible, "only visible")
    st.enabled = True
    bake('ALL')
    same(baked(a), want_all, "all")
    assert not st.effects[1].visible and sorted(n.name for n in ng.nodes) == nodes and not build.stale(ng)


def test_only_hidden_effects():
    """All hidden: All bakes them (the shared groups the bake made are removed again); Only Visible bakes nothing and
    cancels, the stack stays on."""
    ng, a, b = scene()
    st = ng.vertx_stack
    want = shown(a)[0]
    for e in st.effects:
        e.visible = False
    build.rebuild(ng)
    nodes = vx.mod("core.nodes")
    for g in [g for g in bpy.data.node_groups if g.name.startswith((nodes.SRGB_ENCODE, nodes.SRGB_DECODE))]:
        if not g.users:
            bpy.data.node_groups.remove(g)
    groups = set(bpy.data.node_groups)
    bake('VISIBLE', expect='CANCELLED')
    assert st.enabled and "Baked" not in a.data.color_attributes
    bake('ALL')
    same(baked(a), want, "all hidden, All")
    assert set(bpy.data.node_groups) == groups


def test_stack_already_off_and_baked_twice():
    """A stack switched off bakes its effects all the same; a second bake starts from the base again and overwrites
    "Baked"."""
    ng, a, b = scene()
    st = ng.vertx_stack
    want = shown(a)[0]
    st.enabled = False
    bake()
    same(baked(a), want, "stack off")
    st.enabled = True
    st.effects[2].color = (1.0, 0.5, 0.0)
    want2 = shown(a)[0]
    assert not (want2 == want).all()
    bake()
    same(baked(a), want2, "second bake")
    assert [x.name for x in a.data.color_attributes if x.name.startswith("Baked")] == ["Baked"]
    same(baked(a, "Base"), BASE, "base")


def test_linked_duplicates_baked_once_with_the_active_object():
    """A2 shares A's mesh, placed elsewhere: the active one's placement is used; the mesh stays shared. A gradient
    active: the first member found."""
    ng, a, b = scene()
    a2 = a.copy()
    a.users_collection[0].objects.link(a2)
    members.join(a2, ng)
    a2.location = (-4.0, 1.0, 0.0)
    want_a, want_a2 = shown(a, a2)
    assert not (want_a == want_a2).all()
    vx.activate(a2)
    bake()
    same(baked(a2), want_a2, "active duplicate")
    assert a.data == a2.data and a.data.users == 2
    ng.vertx_stack.enabled = True
    vx.activate(ng.vertx_stack.effects[0].gradient)
    bake()
    first = next(ob for ob in members.members(ng) if ob.data == a.data)
    same(baked(a), want_a if first == a else want_a2, "gradient active: first member")


def test_hidden_object_bakes():
    ng, a, b = scene()
    want = shown(b)[0]
    b.hide_set(True)
    b.hide_viewport = True
    bake()
    same(baked(b), want, "hidden object")


def test_sheared_by_the_parent():
    """A rotated child of an unevenly scaled parent: its world matrix has shear, which no location, rotation and scale
    give; the gradient is baked where the viewport shows it."""
    ng, a, b = scene()
    top = bpy.data.objects.new("Top", None)
    bpy.context.scene.collection.objects.link(top)
    top.scale = (3.0, 1.0, 0.4)
    top.rotation_euler = (0.2, 0.5, 0.1)
    a.parent = top
    bpy.context.view_layer.update()
    want = shown(a)[0]
    bake()
    same(baked(a), want, "sheared")


def test_user_modifiers_and_channel_view_stay_out():
    """A modifier of the user's after the effects (it paints Base red) and the base viewed as grey: the bake is the
    stack's result alone."""
    ng, a, b = scene()
    want = shown(a)[0]
    g = bpy.data.node_groups.new("Paint Red", "GeometryNodeTree")
    g.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    gi, go = g.nodes.new("NodeGroupInput"), g.nodes.new("NodeGroupOutput")
    store = g.nodes.new("GeometryNodeStoreNamedAttribute")
    store.data_type, store.domain = 'BYTE_COLOR', 'CORNER'
    store.inputs["Name"].default_value = "Base"
    next(s for s in store.inputs if s.enabled and s.name == "Value").default_value = (1, 0, 0, 1)
    g.links.new(gi.outputs[0], store.inputs["Geometry"])
    g.links.new(store.outputs[0], go.inputs[0])
    a.modifiers.new("Red", 'NODES').node_group = g
    channels.put(a.data, "Base", view=True)
    views.update(a.data)
    assert views.modifier(a) is not None and not (shown(a)[0] == want).all()
    bake()
    same(baked(a), want, "modifiers kept out")
    assert [m.name for m in a.modifiers] == ["VertX Effects", "Red", "VertX Channel View"]


def test_a_stack_reading_baked_bakes_into_the_next_name():
    """The mask is a layer "Baked": the bake goes to "Baked.001", the mask is left alone; "Baked" takes the base's
    tag."""
    ng, a, b = scene()
    st = ng.vertx_stack
    for ob in (a, b):
        ob.data.color_attributes["Mask"].name = "Baked"
        channels.put(ob.data, "Base", tag='RGB')
    st.effects[1].mask = "Baked"
    want = shown(a)[0]
    bake()
    same(baked(a, "Baked.001"), want, "Baked.001")
    same(baked(a, "Baked"), MASK, "the mask")
    assert a.data.color_attributes.active_color_name == "Baked.001"
    assert channels.get(a.data, "Baked.001") == 'RGB'


def test_skipped_meshes():
    """C has no base layer, D a "Baked" of another kind: both skipped (D with a warning), A and B baked. With nothing
    bakeable: cancelled, the stack stays on."""
    ng, a, b = scene()
    part = a.users_collection[0]
    c = vx.strip("C", {"Other": BASE}, part)
    d = vx.strip("D", LAYERS, part)
    d.data.color_attributes.new("Baked", 'FLOAT_COLOR', 'POINT')
    for ob in (c, d):
        members.join(ob, ng)
    vx.activate(a)
    bake()
    assert "Baked" in a.data.color_attributes and "Baked" in b.data.color_attributes
    assert "Baked" not in c.data.color_attributes and d.data.color_attributes["Baked"].data_type == 'FLOAT_COLOR'
    for ob in (a, b):
        ob.data.color_attributes.remove(ob.data.color_attributes["Base"])
    ng.vertx_stack.enabled = True
    bake(expect='CANCELLED')
    assert ng.vertx_stack.enabled


def test_poll():
    """Greyed without an effect that can be baked: none, or only a deleted gradient."""
    vx.reset_file()
    ob = vx.strip("A", LAYERS)
    vx.activate(ob)
    bpy.ops.vertx_artist.stack_create()
    assert not bpy.ops.vertx_artist.stack_bake.poll()
    bpy.ops.vertx_artist.effect_add(kind='GRADIENT')
    vx.activate(ob)
    assert bpy.ops.vertx_artist.stack_bake.poll()
    gob = members.stack_of(ob).vertx_stack.effects[0].gradient
    for c in list(gob.users_collection):
        c.objects.unlink(gob)
    assert not bpy.ops.vertx_artist.stack_bake.poll()


def test_edit_mode_bakes_the_live_edit_mesh():
    """In Edit Mode, with vertices moved and not yet in the mesh: the bake is what the modifier shows on the edit
    mesh, written into it."""
    ng, a, b = scene()
    vx.activate(a)
    bpy.ops.object.mode_set(mode='EDIT')
    bm = bmesh.from_edit_mesh(a.data)
    for v in bm.verts:
        v.co.z += v.co.x * 0.3
    bmesh.update_edit_mesh(a.data)
    want = shown(a)[0]
    bake()
    assert a.data.is_editmode
    same(baked(a), want, "edit mode")
    bpy.ops.object.mode_set(mode='OBJECT')
    same(baked(a), want, "after leaving Edit Mode")
    assert a.data.color_attributes.active_color_name == "Baked"


def test_nothing_left_behind():
    """Objects, meshes and node groups are as before, in Object and in Edit Mode."""
    ng, a, b = scene()

    def ids():
        return set(bpy.data.objects), set(bpy.data.meshes), set(bpy.data.node_groups)
    before = ids()
    bake()
    assert ids() == before
    ng.vertx_stack.enabled = True
    vx.activate(a)
    bpy.ops.object.mode_set(mode='EDIT')
    bake()
    assert ids() == before
    bpy.ops.object.mode_set(mode='OBJECT')


def test_many_meshes_under_budget():
    """300 meshes: 0.1 s with all of them evaluated together, over 2 s with an evaluation per mesh. Each gets its own
    result."""
    vx.reset_file()
    part = bpy.data.collections.new("Part")
    bpy.context.scene.collection.children.link(part)
    obs = [vx.strip(f"S{i}", {"Base": np.roll(BASE, i, axis=0)}, part) for i in range(300)]
    vx.activate(obs[0])
    assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}
    assert bpy.ops.vertx_artist.effect_add(kind='SOLID') == {'FINISHED'}
    e = members.stack_of(obs[0]).vertx_stack.effects[0]
    e.color, e.blend = (0.2, 0.6, 0.9), 'MULTIPLY'
    some = (obs[0], obs[150], obs[299])
    want = shown(*some)
    t0 = time.perf_counter()
    bake()
    took = time.perf_counter() - t0
    for ob, w in zip(some, want):
        same(baked(ob), w, ob.name)
    assert took < 1.0, f"{took:.2f} s"
