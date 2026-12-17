"""Upgrade v3.5 File: the v3.5.3 fixture (tests/fixtures/v353_fixture.blend), and old data the fixture lacks, written
the way v3.5.3 stored it (system properties of the objects and scenes: `vrtxa_layers` items {name, channels index},
`vrtxa_palettes` items {name, index, palette_colors}; unstored keys are defaults), which spike_d_read_v3.py reads alike:
a mesh shared by objects with differing tags, an 'A' layer converted once, the `_alpha` exception and its RGB
counterpart, palettes of two scenes, layers that are gone or of another kind; old data gone and the button with it.
"""
import os
import tempfile

import bpy
import numpy as np
import vx

migrate = vx.mod("migrate")
channels = vx.mod("core.channels")
palettes = vx.mod("palettes.model")
layer_ops = vx.mod("layers.ops")

FIXTURE = os.path.join(vx.ROOT, "tests", "fixtures", "v353_fixture.blend")
OLD = {t: i for i, t in enumerate(migrate.CHANNELS)}
I = np.arange(256)
GREY = np.stack([I, I, I, np.full(256, 255)], 1).astype(np.uint8)  # an old 'A' layer: its value as a grey
COLOR = np.stack([I, 255 - I, (I * 7) % 256, (I * 13 + 5) % 256], 1).astype(np.uint8)


def old_layers(ob, tags):
    """Give the object v3.5.3's layer list: {layer name: tag}."""
    ob.bl_system_properties_get(do_create=True)["vrtxa_layers"] = [
        {"name": n, "channels": OLD[t]} for n, t in tags.items()]


def keys(idb):
    sp = idb.bl_system_properties_get()
    return [k for k in sp.keys() if k.startswith("vrtxa_")] if sp is not None else []


def upgrade():
    migrate._look()
    assert migrate.has_old()
    assert bpy.ops.vertx_artist.upgrade() == {'FINISHED'}
    assert not migrate.has_old() and not bpy.ops.vertx_artist.upgrade.poll()
    assert not any(keys(idb) for idb in (*bpy.data.objects, *bpy.data.scenes))


def test_the_fixture():
    """Paint RGB, Paint_alpha 'A' beside an RGB layer: converted; Base RGBA: no tag. Both palettes, their colours as
    stored, the active row kept. Gone after save and reload too; the stacks and other scene settings are dropped."""
    bpy.ops.wm.open_mainfile(filepath=FIXTURE)
    assert migrate.has_old() and bpy.ops.vertx_artist.upgrade.poll()
    me = bpy.data.objects["FixtureCube"].data
    upgrade()
    assert {t.name: t.tag for t in me.vertx_tags} == {"Paint": 'RGB', "Paint_alpha": 'A'}
    alpha = vx.read_u8(bpy.data.objects["FixtureCube"], "Paint_alpha")
    assert (alpha == 255).all()  # (white grey: alpha 255, RGB white)
    pals = palettes.palettes()
    assert [p.name for p in pals] == ["PaletteOne", "PaletteTwo"]
    one = pals[0].vertx
    assert [(c.name, tuple(round(x, 4) for x in c.color)) for c in one.colors] == [
        ("Red", (1.0, 0.0, 0.0)), ("Teal", (0.0, 0.5, 0.5))]
    assert one.index == 1 and len(pals[1].vertx.colors) == 0
    path = os.path.join(tempfile.mkdtemp(prefix="vx_upgrade_"), "up.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    assert not migrate.has_old() and not keys(bpy.data.objects["FixtureCube"]) and not keys(bpy.context.scene)
    assert [p.name for p in palettes.palettes()] == ["PaletteOne", "PaletteTwo"]


def test_shared_mesh_differing_tags_converted_once():
    """O1, O2 and O3 share a mesh: O1 lists "Grey" as RGBA, the others as 'A' (a tag other than RGBA wins); "Grey" is converted
    once (twice would turn the alpha white). The mesh is in Edit Mode."""
    vx.reset_file()
    o1 = vx.strip("O1", {"Grey": GREY, "Col": COLOR})
    o2 = bpy.data.objects.new("O2", o1.data)
    bpy.context.scene.collection.objects.link(o2)
    old_layers(o1, {"Grey": 'RGBA', "Col": 'RG'})
    old_layers(o2, {"Grey": 'A', "Col": 'RGBA'})
    o3 = bpy.data.objects.new("O3", o1.data)
    bpy.context.scene.collection.objects.link(o3)
    old_layers(o3, {"Grey": 'A'})
    vx.activate(o1)
    bpy.ops.object.mode_set(mode='EDIT')
    upgrade()
    me = o1.data
    assert channels.get(me, "Grey") == 'A' and channels.get(me, "Col") == 'RG'
    got = vx.read_u8(o1, "Grey")
    assert (got[:, 3] == I).all() and (got[:, :3] == 255).all()
    assert (vx.read_u8(o1, "Col") == COLOR).all()
    bpy.ops.object.mode_set(mode='OBJECT')
    assert (vx.read_u8(o1, "Grey")[:, 3] == I).all()


def test_alpha_layer_beside_rgba_kept_beside_rgb_converted():
    """"Paint_alpha" ('A') beside an RGBA "Paint": left as it is, untagged, and Bake Alpha offers itself on it.
    "Col_alpha" beside an RGB "Col": converted."""
    vx.reset_file()
    ob = vx.strip("A", {"Paint": COLOR, "Paint_alpha": GREY, "Col": COLOR, "Col_alpha": GREY})
    old_layers(ob, {"Paint": 'RGBA', "Paint_alpha": 'A', "Col": 'RGB', "Col_alpha": 'A'})
    vx.activate(ob)
    upgrade()
    me = ob.data
    assert channels.get(me, "Paint_alpha") == 'RGBA' and "Paint_alpha" not in me.vertx_tags
    assert (vx.read_u8(ob, "Paint_alpha") == GREY).all()
    assert channels.get(me, "Col_alpha") == 'A' and (vx.read_u8(ob, "Col_alpha")[:, 3] == I).all()
    me.color_attributes.active_color_name = "Paint_alpha"
    assert layer_ops.bake_target(me) == "Paint"


def test_a_painted_alpha_layer_takes_the_brightest_channel():
    """An old 'A' layer with a colour painted on it: v3.5.3 read its value (the brightest channel)."""
    vx.reset_file()
    ob = vx.strip("A", {"Dirt": COLOR})
    old_layers(ob, {"Dirt": 'A'})
    vx.activate(ob)
    upgrade()
    assert (vx.read_u8(ob, "Dirt")[:, 3] == COLOR[:, :3].max(axis=1)).all()


def test_a_layer_tagged_since_is_left_alone():
    """"Dirt" was tagged 'A' in 4.0 already and holds real alpha: the upgrade does not convert it again."""
    vx.reset_file()
    ob = vx.strip("A", {"Dirt": COLOR})
    old_layers(ob, {"Dirt": 'A'})
    channels.put(ob.data, "Dirt", tag='A')
    vx.activate(ob)
    upgrade()
    assert channels.get(ob.data, "Dirt") == 'A' and (vx.read_u8(ob, "Dirt") == COLOR).all()


def test_effects_follow_the_new_tags():
    """Effects made in 4.0 before the upgrade, with a mask whose old tag is R: shown by the new tag at once."""
    members, build = vx.mod("stack.members"), vx.mod("stack.build")
    vx.reset_file()
    white = np.full((256, 4), 255, np.uint8)
    red = np.stack([I, 0 * I, 0 * I, np.full(256, 255)], 1).astype(np.uint8)
    ob = vx.strip("A", {"Base": white, "M": red})
    vx.activate(ob)
    bpy.ops.vertx_artist.stack_create()
    bpy.ops.vertx_artist.effect_add(kind='SOLID')
    ng = members.stack_of(ob)
    e = ng.vertx_stack.effects[0]
    e.color, e.blend, e.strength, e.mask = (0.0, 0.0, 0.0), 'MIX', 1.0, "M"
    old_layers(ob, {"M": 'R'})
    before = vx.evaluated(ob, "Base")
    upgrade()
    after = vx.evaluated(ob, "Base")
    build.rebuild(ng)
    assert (after == vx.evaluated(ob, "Base")).all() and not (after == before).all()


def test_gone_and_other_kinds_of_layers_ignored():
    """A listed layer the mesh no longer has, and one that is not a byte colour per corner, are left alone."""
    vx.reset_file()
    ob = vx.strip("A", {"Col": COLOR})
    ob.data.color_attributes.new("Float", 'FLOAT_COLOR', 'POINT')
    old_layers(ob, {"Col": 'R', "Gone": 'A', "Float": 'A'})
    vx.activate(ob)
    upgrade()
    assert {t.name: t.tag for t in ob.data.vertx_tags} == {"Col": 'R'}
    assert (vx.read_u8(ob, "Col") == COLOR).all()


def test_palettes_of_two_scenes():
    """Every scene's palettes, in scene order; unstored values are defaults (name "Color", black)."""
    vx.reset_file()
    s1 = bpy.context.scene
    s2 = bpy.data.scenes.new("Second")
    s1.bl_system_properties_get(do_create=True)["vrtxa_palettes"] = [
        {"name": "First", "palette_colors": [{"name": "Sky", "color": [0.2, 0.4, 0.8]}, {}]}]
    s2.bl_system_properties_get(do_create=True)["vrtxa_palettes"] = [
        {"name": "Other", "index": 0, "palette_colors": [{"color": [1.0, 1.0, 0.0]}]}]
    upgrade()
    pals = palettes.palettes()
    assert [p.name for p in pals] == ["First", "Other"]
    assert [(c.name, tuple(round(x, 4) for x in c.color)) for c in pals[0].vertx.colors] == [
        ("Sky", (0.2, 0.4, 0.8)), ("Color", (0.0, 0.0, 0.0))]
    assert [(c.name, tuple(c.color)) for c in pals[1].vertx.colors] == [("Color", (1.0, 1.0, 0.0))]
