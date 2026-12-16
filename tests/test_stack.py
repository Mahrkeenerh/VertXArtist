"""The effect stack: output against a numpy reference (display space), byte exactness with nothing shown, alpha,
settings written in place vs structural rebuilds, operators, the modifier and the Edit Mode display rule, membership.

The reference is written from the published blend formulas (Blender's ramp_blend, which the Mix node uses), in
float64 on byte values / 255: it shares no code with the add-on.
"""
import colorsys

import bpy
import numpy as np
import vx

build = vx.mod("stack.build")
members = vx.mod("stack.members")

I = np.arange(256)
BASE = np.stack([I, 255 - I, (I * 7) % 256, (I * 13 + 5) % 256], 1).astype(np.uint8)
SRC = np.stack([(I * 3) % 256, (I * 5 + 17) % 256, (I * 11 + 3) % 256, 255 - I], 1).astype(np.uint8)
MASK = np.stack([(I * 3) % 256, (I * 2) % 256, 255 - I, I], 1).astype(np.uint8)  # A (read) = corner index: 0..255
BLENDS = [i.identifier for i in bpy.types.ShaderNodeMix.bl_rna.properties["blend_type"].enum_items]


# --- reference ---------------------------------------------------------------------------------------------------
def _hsv(rgb):
    return np.array([colorsys.rgb_to_hsv(*c) for c in rgb])


def _rgb(hsv):
    return np.array([colorsys.hsv_to_rgb(*c) for c in hsv])


def blend(mode, a, b, f):
    """a, b: (n, 3) display-space colours in 0-1; f: (n,) factor. Returns the clamped result."""
    f = f[:, None]
    fm = 1 - f
    if mode == 'MIX':
        r = fm * a + f * b
    elif mode == 'ADD':
        r = a + f * b
    elif mode == 'MULTIPLY':
        r = a * (fm + f * b)
    elif mode == 'SUBTRACT':
        r = a - f * b
    elif mode == 'SCREEN':
        r = 1 - (fm + f * (1 - b)) * (1 - a)
    elif mode == 'DIVIDE':
        r = np.where(b != 0, fm * a + f * a / np.where(b != 0, b, 1), a)
    elif mode == 'DIFFERENCE':
        r = fm * a + f * np.abs(a - b)
    elif mode == 'EXCLUSION':
        r = np.maximum(fm * a + f * (a + b - 2 * a * b), 0)
    elif mode == 'DARKEN':
        r = fm * a + f * np.minimum(a, b)
    elif mode == 'LIGHTEN':
        r = fm * a + f * np.maximum(a, b)
    elif mode == 'OVERLAY':
        r = np.where(a < 0.5, a * (fm + 2 * f * b), 1 - (fm + 2 * f * (1 - b)) * (1 - a))
    elif mode == 'DODGE':
        t = 1 - f * b
        r = np.where(a == 0, 0, np.where(t <= 0, 1, np.minimum(a / np.where(t > 0, t, 1), 1)))
    elif mode == 'BURN':
        t = fm + f * b
        r = np.where(t <= 0, 0, np.clip(1 - (1 - a) / np.where(t > 0, t, 1), 0, 1))
    elif mode == 'SOFT_LIGHT':
        scr = 1 - (1 - b) * (1 - a)
        r = fm * a + f * ((1 - a) * b * a + a * scr)
    elif mode == 'LINEAR_LIGHT':
        r = np.where(b > 0.5, a + f * (2 * (b - 0.5)), a + f * (2 * b - 1))
    else:  # HSV modes: take some of b's hue / saturation / value / colour
        ha, hb = _hsv(a), _hsv(b)
        if mode == 'HUE':
            t, ok = _rgb(np.stack([hb[:, 0], ha[:, 1], ha[:, 2]], 1)), hb[:, 1] != 0
        elif mode == 'SATURATION':
            t, ok = _rgb(np.stack([ha[:, 0], hb[:, 1], ha[:, 2]], 1)), ha[:, 1] != 0
        elif mode == 'VALUE':
            t, ok = _rgb(np.stack([ha[:, 0], ha[:, 1], hb[:, 2]], 1)), np.ones(len(a), bool)
        else:  # COLOR
            t, ok = _rgb(np.stack([hb[:, 0], hb[:, 1], ha[:, 2]], 1)), hb[:, 1] != 0
        r = np.where(ok[:, None], fm * a + f * t, a)
    return np.clip(r, 0, 1)


def to_u8(x):
    return np.rint(np.clip(x, 0, 1) * 255).astype(np.uint8)


def factor(strength, mask=None, channel=3):
    f = np.full(256, strength, float)
    if mask is not None:
        f = f * mask[:, channel] / 255
    return f


def check(out, want, label, tol=1):
    d = np.abs(out.astype(int) - want.astype(int))
    bad = int((d > tol).sum())
    assert bad == 0, f"{label}: {bad} channel values off by more than {tol} (max {d.max()})"
    return int(d.max())


# --- scene --------------------------------------------------------------------------------------------------------
def scene(layers=None):
    """A strip with Base (active), Src and Mask layers, in a stack of its own (on the Scene Collection)."""
    vx.reset_file()
    ob = vx.strip(layers=layers or {"Base": BASE, "Src": SRC, "Mask": MASK})
    vx.activate(ob)
    assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}
    return ob


def add(kind, **settings):
    assert bpy.ops.vertx_artist.effect_add(kind=kind) == {'FINISHED'}
    ng = members.stack_of(bpy.context.active_object)
    e = ng.vertx_stack.effects[-1]
    for k, v in settings.items():
        setattr(e, k, v)
    return ng, e


def masked(ng, e, mask):
    e.mask = mask  # (rebuilds)


class Rebuilds:
    """Counts build.rebuild calls (operators reach it through the module)."""

    def __enter__(self):
        self.n, self._orig = 0, build.rebuild

        def counted(ng):
            self.n += 1
            return self._orig(ng)
        build.rebuild = counted
        return self

    def __exit__(self, *_):
        build.rebuild = self._orig


# --- tests --------------------------------------------------------------------------------------------------------
def test_no_effect_shown_is_byte_exact():
    """Empty stack, then one hidden effect of every kind: evaluated bytes equal stored bytes, all 256 values of every
    channel (alpha included)."""
    ob = scene()
    stored = vx.read_u8(ob, "Base")
    assert all(sorted(set(stored[:, c].tolist())) == list(range(256)) for c in range(4))
    ng = members.stack_of(ob)
    assert (vx.evaluated(ob, "Base") == stored).all() and len(ng.nodes) == 2  # input -> output
    for kind in ('SOLID', 'LAYER', 'GRADIENT'):
        add(kind)
    vx.activate(ob)
    for i in range(3):
        assert bpy.ops.vertx_artist.effect_eye(index=i) == {'FINISHED'}
    assert (vx.evaluated(ob, "Base") == stored).all() and len(ng.nodes) == 2
    assert bpy.ops.vertx_artist.effect_eye(index=0) == {'FINISHED'}  # control: a shown effect changes the bytes
    assert (vx.evaluated(ob, "Base")[:, :3] != stored[:, :3]).any()


def test_blend_modes_layer_source_with_strength_and_mask():
    ob = scene()
    ng, e = add('LAYER', source="Src", strength=0.8)
    masked(ng, e, "Mask")
    a, b = BASE[:, :3] / 255, SRC[:, :3] / 255
    worst = {}
    for mode in BLENDS:
        e.blend = mode
        out = vx.evaluated(ob, "Base")
        worst[mode] = check(out[:, :3], to_u8(blend(mode, a, b, factor(0.8, MASK))), f"layer {mode}")
        assert (out[:, 3] == BASE[:, 3]).all(), f"{mode}: alpha changed"
    print("  max byte error per mode:", worst)


def test_blend_modes_solid_source():
    ob = scene()
    col = (0.2, 0.6, 0.9)
    ng, e = add('SOLID', color=col, strength=0.65)
    a, b = BASE[:, :3] / 255, np.tile(col, (256, 1))
    for mode in BLENDS:
        e.blend = mode
        out = vx.evaluated(ob, "Base")
        check(out[:, :3], to_u8(blend(mode, a, b, factor(0.65))), f"solid {mode}")
        assert (out[:, 3] == BASE[:, 3]).all(), f"{mode}: alpha changed"


def test_mask_128_acts_as_half():
    """Masks are read in display space (the demo linearised them: 128 acted as 0.21). Mix white over black at full
    strength through the mask: the result is the mask value."""
    black = np.zeros((256, 4), np.uint8)
    black[:, 3] = 255
    ob = scene({"Base": black, "Mask": MASK})
    ng, e = add('SOLID', color=(1, 1, 1), strength=1.0)
    masked(ng, e, "Mask")
    out = vx.evaluated(ob, "Base")
    assert (np.abs(out[:, 0].astype(int) - I) <= 1).all() and abs(int(out[128, 0]) - 128) <= 1, out[128]


def test_mask_is_the_alpha_and_missing_mask():
    ob = scene()
    ng, e = add('SOLID', color=(1, 1, 1), strength=1.0)
    a, b = BASE[:, :3] / 255, np.ones((256, 3))
    masked(ng, e, "Mask")
    check(vx.evaluated(ob, "Base")[:, :3], to_u8(blend('MIX', a, b, factor(1.0, MASK))), "alpha")
    masked(ng, e, "Nope")  # a mesh without the mask layer is left alone
    assert (vx.evaluated(ob, "Base") == BASE).all()
    masked(ng, e, "")  # no mask: everywhere
    assert (vx.evaluated(ob, "Base")[:, :3] == 255).all()


def test_effects_apply_in_order_top_first():
    ob = scene()
    ng, e1 = add('SOLID', color=(0.9, 0.2, 0.1), blend='MULTIPLY', strength=0.7)
    add('LAYER', source="Src", blend='SCREEN', strength=0.5)
    a = BASE[:, :3] / 255
    step = blend('MULTIPLY', a, np.tile((0.9, 0.2, 0.1), (256, 1)), factor(0.7))
    step = blend('SCREEN', step, SRC[:, :3] / 255, factor(0.5))
    out = vx.evaluated(ob, "Base")
    check(out[:, :3], to_u8(step), "two effects, top first")
    assert (out[:, 3] == BASE[:, 3]).all()
    ng.vertx_stack.active_index = 0
    assert bpy.ops.vertx_artist.effect_move(direction='DOWN') == {'FINISHED'}  # screen first, then multiply
    assert ng.vertx_stack.active_index == 1 and [e.kind for e in ng.vertx_stack.effects] == ['LAYER', 'SOLID']
    step = blend('SCREEN', a, SRC[:, :3] / 255, factor(0.5))
    step = blend('MULTIPLY', step, np.tile((0.9, 0.2, 0.1), (256, 1)), factor(0.7))
    check(vx.evaluated(ob, "Base")[:, :3], to_u8(step), "reordered")
    assert bpy.ops.vertx_artist.effect_move(direction='DOWN') == {'CANCELLED'}  # already last
    assert bpy.ops.vertx_artist.effect_move(direction='UP') == {'FINISHED'}
    assert [e.kind for e in ng.vertx_stack.effects] == ['SOLID', 'LAYER']


def test_settings_write_one_value_structure_rebuilds():
    ob = scene()
    ng, e = add('SOLID', color=(0.5, 0.5, 0.5))
    _, layer = add('LAYER', source="Src")
    md = members.modifier(ob)
    with Rebuilds() as r:
        ptrs = {n.name: n.as_pointer() for n in ng.nodes}
        e.strength = 0.3
        e.blend = 'ADD'
        e.color = (0.1, 0.2, 0.3)
        layer.source = "Mask"
        ng.vertx_stack.base = "Base"
        assert r.n == 0 and {n.name: n.as_pointer() for n in ng.nodes} == ptrs, "a setting change rebuilt the group"
        assert ng.nodes["fx0.strength"].outputs[0].default_value == np.float32(0.3)
        assert ng.nodes["fx0.mix"].blend_type == 'ADD' and ng.nodes["fx1.source"].string == "Mask"
        assert tuple(ng.nodes["fx0.color"].value) == tuple(np.float32([0.1, 0.2, 0.3, 1.0]))
        a = BASE[:, :3] / 255
        want = blend('MIX', blend('ADD', a, np.tile((0.1, 0.2, 0.3), (256, 1)), factor(0.3)), MASK[:, :3] / 255,
                     factor(1.0))
        check(vx.evaluated(ob, "Base")[:, :3], to_u8(want), "after the settings")
        for step in ("eye", "add", "move", "remove"):  # each rebuilds once, in place: same group, same modifier
            before = r.n
            if step == "eye":
                assert bpy.ops.vertx_artist.effect_eye(index=0) == {'FINISHED'}
            elif step == "add":
                add('SOLID', color=(0, 1, 0), strength=1.0)
            elif step == "move":
                ng.vertx_stack.active_index = 2
                assert bpy.ops.vertx_artist.effect_move(direction='UP') == {'FINISHED'}
            else:
                ng.vertx_stack.active_index = 2
                assert bpy.ops.vertx_artist.effect_remove('EXEC_DEFAULT') == {'FINISHED'}
            assert r.n == before + 1, step
            assert md.node_group == ng and members.modifier(ob) == md, step
    # [solid (hidden), layer, green] -> green up -> [solid, green, layer] -> remove the layer
    assert [(x.kind, x.visible) for x in ng.vertx_stack.effects] == [('SOLID', False), ('SOLID', True)]
    check(vx.evaluated(ob, "Base")[:, :3], np.tile((0, 255, 0), (256, 1)), "after the steps")


def test_base_missing_passes_through_and_base_change():
    ob = scene()
    other = vx.strip("other", {"Src": SRC})  # lacks "Base"
    ng, e = add('SOLID', color=(1, 0, 0), strength=1.0)
    members.join(other, ng)
    assert (vx.evaluated(other, "Src") == SRC).all()
    ng.vertx_stack.base = "Src"  # one value: now the other mesh's Src is the base
    out = vx.evaluated(other, "Src")
    assert (out[:, :3] == (255, 0, 0)).all() and (out[:, 3] == SRC[:, 3]).all()
    assert (vx.evaluated(ob, "Base") == BASE).all()  # the first mesh: Base no longer written, Src is
    assert (vx.evaluated(ob, "Src")[:, :3] == (255, 0, 0)).all()


def test_modifier_first_and_not_forced_back():
    vx.reset_file()
    ob = vx.strip(layers={"Base": BASE, "Src": SRC})
    ob.modifiers.new("Sub", 'SUBSURF')
    vx.activate(ob)
    bpy.ops.vertx_artist.stack_create()
    assert [m.type for m in ob.modifiers] == ['NODES', 'SUBSURF'] and members.modifier(ob) == ob.modifiers[0]
    ob.modifiers.move(0, 1)  # the user moves it
    add('LAYER', source="Src")
    add('GRADIENT')
    vx.activate(ob)
    bpy.ops.vertx_artist.effect_remove()
    assert [m.type for m in ob.modifiers] == ['SUBSURF', 'NODES']


def test_edit_mode_display_rule():
    """Show in Edit Mode goes on with the first shown effect and off when the last is hidden or removed; the user's
    own setting in between is kept."""
    ob = scene()
    md = members.modifier(ob)
    assert not md.show_in_editmode  # an empty stack costs nothing in Edit Mode
    ng, e = add('SOLID')
    assert md.show_in_editmode
    md.show_in_editmode = False  # the user's choice
    add('LAYER', source="Src")
    e.strength = 0.2
    bpy.ops.vertx_artist.effect_eye(index=0)  # one of two hidden: still something shown
    assert not md.show_in_editmode, "a change without a transition overrode the user's setting"
    bpy.ops.vertx_artist.effect_eye(index=1)  # the last shown one hidden
    assert not md.show_in_editmode
    md.show_in_editmode = True  # the user again
    bpy.ops.vertx_artist.effect_eye(index=1)  # first shown effect again: on (it is already)
    assert md.show_in_editmode
    ng.vertx_stack.active_index = 1
    bpy.ops.vertx_artist.effect_remove('EXEC_DEFAULT')  # the last shown one removed: off
    assert not md.show_in_editmode
    bpy.ops.vertx_artist.effect_eye(index=0)
    assert md.show_in_editmode
    other = vx.strip("other", {"Base": BASE})  # joins a live stack: shown in Edit Mode like the others
    bpy.context.view_layer.update()
    assert members.modifier(other).show_in_editmode


def test_stack_switch_is_a_setting_and_counts_as_nothing_shown():
    """The panel header's switch: off shows the stored colours exactly, by one node value (no rebuild), and turns the
    modifiers' Edit Mode display off like hiding the last effect; on brings both back."""
    ob = scene()
    md = members.modifier(ob)
    ng, e = add('SOLID', color=(1.0, 0.0, 0.0), strength=0.5)
    shown = vx.evaluated(ob, "Base")
    assert (shown != BASE).any() and md.show_in_editmode
    nodes = [n.as_pointer() for n in ng.nodes]
    st = ng.vertx_stack
    st.enabled = False
    assert [n.as_pointer() for n in ng.nodes] == nodes, "the switch rebuilt the nodes"
    assert (vx.evaluated(ob, "Base") == BASE).all() and not md.show_in_editmode
    bpy.ops.vertx_artist.effect_eye(index=0)  # hide and show again while off: stays off, Edit Mode display too
    bpy.ops.vertx_artist.effect_eye(index=0)
    assert (vx.evaluated(ob, "Base") == BASE).all() and not md.show_in_editmode
    st.enabled = True
    assert (vx.evaluated(ob, "Base") == shown).all() and md.show_in_editmode


def test_remove_effects_takes_everything_of_the_stack():
    """Remove Effects: the modifier off every member, the gradient objects, the mask attributes, the stack's group;
    the collection no longer has a stack, the stored colours are untouched; nothing of ours is left."""
    ob = scene()
    other = vx.strip("other", {"Base": BASE})
    bpy.context.view_layer.update()
    ng, e = add('GRADIENT')
    add('SOLID')
    for o in (ob, other):
        o.select_set(True)
    vx.activate(ob)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    add('SOLID')  # (Selection Only: a mask on the selection)
    made = ng.vertx_stack.effects[-1].mask
    assert made == "Mask.001"  # ("Mask" is a layer of the strip already)
    bpy.ops.object.mode_set(mode='OBJECT')
    gname, name = e.gradient.name, ng.name
    assert bpy.ops.vertx_artist.stack_remove() == {'FINISHED'}
    assert name not in bpy.data.node_groups and gname not in bpy.data.objects
    assert bpy.context.scene.collection.vertx_stack is None
    for o in (ob, other):
        assert members.modifier(o) is None
        assert made not in o.data.attributes  # the mask layer the selection made
        assert (vx.read_u8(o, "Base") == BASE).all()
    assert "Mask" in ob.data.attributes  # the user's own layer stays
    vx.mod("stack.copies").tidy()  # (the timer)
    assert [g.name for g in bpy.data.node_groups] == ["VertX sRGB Decode", "VertX sRGB Encode"]  # shared: they stay
    bpy.context.view_layer.update()
    assert members.modifier(ob) is None  # not attached again
    assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}  # a new stack can be made


# --- membership ---------------------------------------------------------------------------------------------------
def collection(name, parent=None):
    c = bpy.data.collections.new(name)
    (parent or bpy.context.scene.collection).children.link(c)
    return c


def test_membership_nearest_collection_and_scene_collection():
    vx.reset_file()
    top, child, own = collection("Top"), None, None
    child = collection("Child", top)
    own = collection("Own", top)
    a = vx.strip("A", {"Base": BASE}, top)
    b = vx.strip("B", {"Base": BASE}, child)
    c = vx.strip("C", {"Other": BASE}, own)
    root = vx.strip("Root", {"Base": BASE})  # in the Scene Collection only
    vx.activate(c)
    assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}  # Own's stack, base "Other"
    s_own = own.vertx_stack
    assert members.stack_of(c) == s_own and s_own.vertx_stack.base == "Other" and members.modifier(a) is None
    vx.activate(b)
    assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}  # Child has none, Top neither: on Child
    assert members.stack_of(b) == child.vertx_stack and members.modifier(a) is None
    vx.activate(a)
    assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}  # on Top: A joins; B and C keep their nearer stacks
    assert members.stack_of(a) == top.vertx_stack and members.stack_of(b) == child.vertx_stack
    assert members.stack_of(c) == s_own and members.modifier(root) is None
    vx.activate(root)
    assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}  # Scene Collection: only its direct objects
    s_root = bpy.context.scene.collection.vertx_stack
    assert members.stack_of(root) == s_root and members.members(s_root) == [root]
    assert len({top.vertx_stack, child.vertx_stack, own.vertx_stack, s_root}) == 4


def test_membership_new_meshes_join_moved_ones_get_the_button():
    """A new mesh in a collection with a stack joins it at once. A mesh moved there keeps the stack it runs (or none)
    until the panel's Join button (stack_create) joins it; a modifier the user removed stays removed."""
    vx.reset_file()
    one, two = collection("One"), collection("Two")
    a = vx.strip("A", {"Base": BASE}, one)
    vx.activate(a)
    bpy.ops.vertx_artist.stack_create()
    vx.strip("Dummy", {"Base": BASE}, two)
    vx.activate(bpy.data.objects["Dummy"])
    bpy.ops.vertx_artist.stack_create()
    new = vx.strip("New", {"Base": BASE}, one)  # a mesh added to the collection joins its stack
    loose = vx.strip("Loose", {"Base": BASE})  # (the Scene Collection: no stack)
    bpy.context.view_layer.update()
    assert members.stack_of(new) == one.vertx_stack and members.modifier(new) == new.modifiers[0]
    assert members.modifier(loose) is None
    for ob, old in ((new, one), (loose, bpy.context.scene.collection)):  # both moved to Two
        two.objects.link(ob)
        old.objects.unlink(ob)
    bpy.context.view_layer.update()
    assert members.stack_of(new) == one.vertx_stack and members.modifier(loose) is None, "joined without a click"
    for ob in (new, loose):
        vx.activate(ob)
        assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}  # the panel's Join button
        assert members.stack_of(ob) == two.vertx_stack and len(ob.modifiers) == 1
        assert not bpy.ops.vertx_artist.stack_create.poll()  # nothing more to join
    new.modifiers.remove(members.modifier(new))  # the user takes it out ...
    vx.strip("Another", {"Base": BASE}, two)  # ... and it stays out when something new comes
    bpy.context.view_layer.update()
    assert members.modifier(new) is None and members.stack_of(bpy.data.objects["Another"]) == two.vertx_stack
    vx.activate(new)
    assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}  # join again
    assert members.stack_of(new) == two.vertx_stack and len(bpy.data.node_groups) == len(set(bpy.data.node_groups))


def test_copy_effects_replace_and_add():
    """Copy Effects From: each effect with its settings, gradients as independent copies in the target collection,
    a mask only where the target's meshes have its layer; Replace removes the target's effects first, Add appends."""
    vx.reset_file()
    src_c, dst_c, new_c = (collection(n) for n in ("Src", "Dst", "New"))
    full = np.full((256, 4), 255, np.uint8)  # a mask that lets everything through
    a = vx.strip("A", {"Base": BASE, "Mask": MASK, "Spots": SRC, "Extra": full}, src_c)
    b = vx.strip("B", {"Base": BASE, "Mask": MASK, "Spots": SRC}, dst_c)
    c = vx.strip("C", {"Base": BASE}, new_c)
    for ob in (a, b):
        vx.activate(ob)
        assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}
    vx.activate(a)
    src = members.stack_of(a)
    add('SOLID', color=(0.2, 0.4, 0.6), blend='MULTIPLY', strength=0.7, mask="Mask", name="Tint")
    add('LAYER', source="Spots", strength=0.3, mask="Extra")
    ng, g = add('GRADIENT')
    vx.activate(b)
    add('SOLID', color=(1, 0, 0))
    dst = members.stack_of(b)
    assert bpy.ops.vertx_artist.stack_copy(source=src.name, mode='REPLACE') == {'FINISHED'}
    got, theirs = dst.vertx_stack.effects, src.vertx_stack.effects
    assert [e.kind for e in got] == ['SOLID', 'LAYER', 'GRADIENT']
    for x, e in zip(theirs, got):
        assert (e.blend, round(e.strength, 4), e.visible) == (x.blend, round(x.strength, 4), x.visible)
    assert got[0].name == "Tint" and np.allclose(got[0].color, (0.2, 0.4, 0.6)) and got[0].mask == "Mask"
    assert got[1].source == "Spots" and got[1].mask == ""  # B has no "Extra" layer: no mask
    gcopy = got[2].gradient
    assert gcopy != g.gradient and gcopy.data != g.gradient.data and dst_c in gcopy.users_collection
    assert gcopy.vertx_gradient.core != g.gradient.vertx_gradient.core
    assert [tuple(v.co) for v in gcopy.data.vertices] == [tuple(v.co) for v in g.gradient.data.vertices]
    assert (vx.evaluated(b, "Base") == vx.evaluated(a, "Base")).all()  # the same effects on the same colours
    gcopy.vertx_gradient.stops[0].color = (1, 0, 0)  # independent
    assert tuple(g.gradient.vertx_gradient.stops[0].color) != (1.0, 0.0, 0.0)
    assert len(src.vertx_stack.effects) == 3  # (the copies rule left the source alone)
    assert bpy.ops.vertx_artist.stack_copy(source=src.name, mode='ADD') == {'FINISHED'}
    assert len(got) == 6
    # a mesh whose collection has no Effects: they are created from the source
    vx.activate(c)
    assert bpy.ops.vertx_artist.stack_copy(source=src.name, mode='ADD') == {'FINISHED'}
    new = members.stack_of(c)
    assert new not in (src, dst) and new_c.vertx_stack == new and len(new.vertx_stack.effects) == 3

def test_copy_effects_leaves_a_selection_mask_behind():
    """Both stacks made their first selection mask: each has a layer "Mask", with nothing in common. The copied effect
    gets no mask (a selection's data cannot travel); a hand-picked mask is kept when the target has its layer."""
    vx.reset_file()
    src_c, dst_c = collection("Src"), collection("Dst")
    a = vx.strip("A", {"Base": BASE, "Spots": SRC}, src_c)
    b = vx.strip("B", {"Base": BASE, "Spots": SRC}, dst_c)
    for ob in (b, a):
        vx.activate(ob)
        assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        add('SOLID')
        bpy.ops.object.mode_set(mode='OBJECT')
        assert members.stack_of(ob).vertx_stack.effects[-1].mask == "Mask"
    add('LAYER', source="Spots", mask="Spots")  # (picked by hand)
    vx.activate(b)
    assert bpy.ops.vertx_artist.stack_copy(source=members.stack_of(a).name, mode='ADD') == {'FINISHED'}
    got = members.stack_of(b).vertx_stack.effects
    assert [(e.mask, e.mask_made) for e in got] == [("Mask", True), ("", False), ("Spots", False)]


def test_copy_effects_guards():
    """Copy from the stack itself: cancelled, nothing changes. A stack no collection claims is no source (the dialog's
    list and the button agree) and no target (cancelled with a report)."""
    vx.reset_file()
    a = vx.strip("A", {"Base": BASE}, collection("Src"))
    b = vx.strip("B", {"Base": BASE}, collection("Dst"))
    for ob in (b, a):
        vx.activate(ob)
        assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}
    add('SOLID')
    ng = members.stack_of(a)
    sources = [i[0] for i in vx.mod("stack.ops")._source_items(None, bpy.context)]
    assert sources == [members.stack_of(b).name]  # never the stack itself (execute refuses it too)
    bpy.data.collections["Src"].vertx_stack = None  # (what a pasted mesh's own stack copy is: claimed by nothing)
    vx.activate(b)
    assert not bpy.ops.vertx_artist.stack_copy.poll()  # the only other stack has no collection: no dialog
    vx.activate(a)  # a's stack is claimed by nothing: it is no target
    assert bpy.ops.vertx_artist.stack_copy(source=members.stack_of(b).name, mode='ADD') == {'CANCELLED'}


def test_operators_rebuild_once():
    ob = scene()
    add('SOLID')
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    for op in (lambda: bpy.ops.vertx_artist.effect_mask(mode='REPLACE'),
               lambda: bpy.ops.vertx_artist.effect_mask(mode='CLEAR'),
               lambda: bpy.ops.vertx_artist.effect_add(kind='SOLID')):
        with Rebuilds() as r:
            assert op() == {'FINISHED'}
        assert r.n == 1, r.n
    bpy.ops.object.mode_set(mode='OBJECT')
    other = vx.strip("other", {"Base": BASE}, collection("Other"))
    vx.activate(other)
    assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}
    for mode in ('REPLACE', 'REPLACE', 'ADD'):  # (Replace: once emptied, once filled)
        with Rebuilds() as r:
            assert bpy.ops.vertx_artist.stack_copy(source=members.stack_of(ob).name, mode=mode) == {'FINISHED'}
        assert r.n == (2 if mode == 'REPLACE' else 1), (mode, r.n)
    with Rebuilds() as r:
        assert bpy.ops.vertx_artist.stack_remove('EXEC_DEFAULT') == {'FINISHED'}
    assert r.n <= 1, r.n


def test_show_base_makes_the_base_layer_the_active_one():
    """The Effects panel's "Show Base" (offered on a mesh showing another layer than the stack's base)."""
    vx.reset_file()
    ob = vx.strip("A", {"Base": BASE, "Other": SRC})
    vx.activate(ob)
    assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}
    base = members.stack_of(ob).vertx_stack.base
    other = next(n for n in ("Base", "Other") if n != base)

    def shown():  # the evaluated mesh's active layer: what the viewport draws
        return ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).data.color_attributes.active_color_name
    for mode in ('OBJECT', 'EDIT'):
        bpy.ops.object.mode_set(mode=mode)
        ob.data.color_attributes.active_color_name = other
        ob.data.update_tag()  # (as a click in the layer list)
        assert shown() == other
        assert bpy.ops.vertx_artist.base_show() == {'FINISHED'}
        assert ob.data.color_attributes.active_color_name == base
        assert shown() == base, mode  # the viewport follows (a name set from Python alone is not evaluated)
    bpy.ops.object.mode_set(mode='OBJECT')
