"""Effect Target: the channels of the base an effect changes. Per-channel targets against the numpy reference of
test_stack (display space, published blend formulas), the Alpha target (a Solid Color's / Gradient's brightest channel,
a Color Layer's channel by its tag), rebuilds on target / source / tag changes, the panel's warning rule.

Byte references: a byte b is b / 255 in the content and the base; at strength 1 Mix gives the content's bytes back
exactly (the sRGB groups are exact on bytes), so those cases are compared with no tolerance.
"""
import bpy
import numpy as np
import vx
from test_stack import BASE, MASK, SRC, Rebuilds, add, blend, check, factor, scene, to_u8

members = vx.mod("stack.members")
effects_ui = vx.mod("ui.effects")

COL = np.array([51, 153, 230]) / 255  # a Solid Color in bytes: brightest channel 230
TARGETS = ('RGB', 'R', 'G', 'B', 'RG', 'RB', 'GB')


def out_of(ob):
    return vx.evaluated(ob, "Base")


def test_colour_targets_keep_the_other_channels():
    """Mix at strength 1 (exact) and 0.4: the target's channels are the blend, the others and alpha the base's bytes."""
    ob = scene()
    ng, e = add('SOLID', color=COL)
    a = BASE[:, :3] / 255
    for strength, tol in ((1.0, 0), (0.4, 1)):
        e.strength = strength
        mixed = to_u8(blend('MIX', a, np.tile(COL, (256, 1)), factor(strength)))
        for target in TARGETS:
            e.target = target
            out = out_of(ob)
            keep = [k for k in range(3) if "RGB"[k] in target]
            other = [k for k in range(3) if k not in keep]
            check(out[:, keep], mixed[:, keep], f"{target} at {strength}", tol)
            assert (out[:, other] == BASE[:, other]).all(), f"{target} at {strength}: another channel changed"
            assert (out[:, 3] == BASE[:, 3]).all(), f"{target} at {strength}: alpha changed"
    e.strength, e.target = 1.0, 'G'
    assert (out_of(ob)[:, 1] == 153).all()  # exact at strength 1


def test_colour_target_with_a_layer_source_and_another_blend():
    ob = scene()
    ng, e = add('LAYER', source="Src", blend='MULTIPLY', strength=0.7, target='RB')
    want = to_u8(blend('MULTIPLY', BASE[:, :3] / 255, SRC[:, :3] / 255, factor(0.7)))
    out = out_of(ob)
    check(out[:, [0, 2]], want[:, [0, 2]], "RB multiply")
    assert (out[:, [1, 3]] == BASE[:, [1, 3]]).all()


def test_alpha_target_solid_brightest_channel():
    """Grey 128 gives alpha 128 exactly; a colour its brightest channel; the colour of the base is untouched; a partial
    strength and another blend mode follow the reference on the alpha as a grey."""
    ob = scene()
    ng, e = add('SOLID', color=(128 / 255,) * 3, target='ALPHA')
    out = out_of(ob)
    assert (out[:, 3] == 128).all(), np.unique(out[:, 3])
    assert (out[:, :3] == BASE[:, :3]).all(), "the colour changed"
    e.color = COL  # (one value: no rebuild)
    assert (out_of(ob)[:, 3] == 230).all()
    av = np.repeat(BASE[:, 3:] / 255, 3, 1)
    bv = np.full((256, 3), 230 / 255)
    for mode, strength in (('MIX', 0.4), ('MULTIPLY', 0.7), ('SCREEN', 1.0), ('DIFFERENCE', 0.5)):
        e.blend, e.strength = mode, strength
        out = out_of(ob)
        check(out[:, 3], to_u8(blend(mode, av, bv, factor(strength)))[:, 0], f"alpha {mode} {strength}")
        assert (out[:, :3] == BASE[:, :3]).all()


def test_alpha_target_with_a_mask():
    ob = scene()
    ng, e = add('SOLID', color=(1.0, 1.0, 1.0), target='ALPHA')
    e.mask = "Mask"  # RGBA: its alpha, the corner index
    av = np.repeat(BASE[:, 3:] / 255, 3, 1)
    out = out_of(ob)
    check(out[:, 3], to_u8(blend('MIX', av, np.ones((256, 3)), factor(1.0, MASK)))[:, 0], "masked alpha")
    assert (out[:, :3] == BASE[:, :3]).all()
    assert out[0, 3] == BASE[0, 3] and out[255, 3] == 255  # mask 0: the base; mask 255: the content


def test_alpha_target_layer_source_by_its_tag():
    """RGBA and A layers give their alpha, an R layer its red, exactly; picking another source and changing the
    source's tag in the Color Layers panel rebuild (one each), the stack then reads the new channel."""
    ob = scene()
    ng, e = add('LAYER', source="Src", target='ALPHA')
    out = out_of(ob)
    assert (out[:, 3] == SRC[:, 3]).all() and (out[:, :3] == BASE[:, :3]).all()
    vx.activate(ob)
    with Rebuilds() as r:
        assert bpy.ops.vertx_artist.layer_tag(layer="Src", tag='A') == {'FINISHED'}
    assert r.n == 1 and (out_of(ob)[:, 3] == SRC[:, 3]).all()
    with Rebuilds() as r:
        assert bpy.ops.vertx_artist.layer_tag(layer="Src", tag='R') == {'FINISHED'}
    assert r.n == 1 and (out_of(ob)[:, 3] == SRC[:, 0]).all(), "the R tag did not switch the channel read"
    assert bpy.ops.vertx_artist.layer_tag(layer="Mask", tag='B') == {'FINISHED'}
    with Rebuilds() as r:
        e.source = "Mask"
    assert r.n == 1 and (out_of(ob)[:, 3] == MASK[:, 2]).all(), "the new source's tag (B) was not followed"
    e.target = 'RGB'  # a colour target reads the colour: a source change is one value again
    with Rebuilds() as r:
        e.source = "Src"
        bpy.ops.vertx_artist.layer_tag(layer="Src", tag='G')
    assert r.n == 0


def test_alpha_target_gradient_of_grey_stops():
    """Two grey stops of 128: alpha 128 exactly on every corner; black to white: the alpha follows t along the path
    (each corner's vertex projected onto the path in world space), the colour stays."""
    vx.reset_file()
    ob = vx.strip(layers={"Base": BASE})
    vx.activate(ob)
    bpy.ops.vertx_artist.stack_create()
    ng, e = add('GRADIENT', blend='MIX', target='ALPHA')
    gob = e.gradient
    stops = gob.vertx_gradient.stops
    for s in stops:
        s.color = (128 / 255,) * 3
    out = out_of(ob)
    assert (out[:, 3] == 128).all(), np.unique(out[:, 3])
    assert (out[:, :3] == BASE[:, :3]).all()
    stops[0].color, stops[1].color = (0.0, 0.0, 0.0), (1.0, 1.0, 1.0)
    gm = np.array(gob.matrix_world)
    gco = np.array([v.co[:] for v in gob.data.vertices]) @ gm[:3, :3].T + gm[:3, 3]
    start = int(np.argmax([d.value for d in gob.data.attributes["vx_start"].data]))
    p0, p1 = gco[start], gco[1 - start]
    m = np.array(ob.matrix_world)
    co = np.array([v.co[:] for v in ob.data.vertices]) @ m[:3, :3].T + m[:3, 3]
    cv = np.array([lp.vertex_index for lp in ob.data.loops])
    t = np.clip((co - p0) @ (p1 - p0) / ((p1 - p0) @ (p1 - p0)), 0, 1)[cv]
    out = out_of(ob)
    check(out[:, 3], np.rint(t * 255).astype(np.uint8), "alpha along the path")
    assert len(np.unique(out[:, 3])) > 10 and (out[:, :3] == BASE[:, :3]).all()


def test_target_change_rebuilds_settings_stay_values():
    ob = scene()
    ng, e = add('SOLID', color=COL)
    with Rebuilds() as r:
        e.target = 'ALPHA'
        assert r.n == 1
        ptrs = [n.as_pointer() for n in ng.nodes]
        e.color, e.strength, e.blend = (1.0, 1.0, 1.0), 0.5, 'ADD'
        assert r.n == 1 and [n.as_pointer() for n in ng.nodes] == ptrs
    av = BASE[:, 3:] / 255
    check(out_of(ob)[:, 3], to_u8(np.clip(av + 0.5, 0, 1))[:, 0], "alpha add 0.5")


def test_copy_effects_keeps_the_target():
    vx.reset_file()
    a = vx.strip("A", {"Base": BASE, "Src": SRC}, bpy.data.collections.new("One"))
    bpy.context.scene.collection.children.link(a.users_collection[0])
    b = vx.strip("B", {"Base": BASE, "Src": SRC})
    for ob in (a, b):
        vx.activate(ob)
        assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}
    vx.activate(a)
    add('LAYER', source="Src", target='ALPHA')
    add('SOLID', color=COL, target='GB')
    vx.activate(b)
    assert bpy.ops.vertx_artist.stack_copy(source=members.stack_of(a).name, mode='REPLACE') == {'FINISHED'}
    assert [e.target for e in members.stack_of(b).vertx_stack.effects] == ['ALPHA', 'GB']
    assert (out_of(b) == out_of(a)).all()


def test_unused_target_warning_rule():
    """Shown only when the target's channels and the base layer's tag share none."""
    ob = scene()
    ng, e = add('SOLID')
    cases = {('A', 'RGB'): 'A', ('RGB', 'ALPHA'): 'RGB', ('R', 'G'): 'R', ('GB', 'R'): 'GB', ('A', 'ALPHA'): None,
             ('RGBA', 'ALPHA'): None, ('RGBA', 'RGB'): None, ('R', 'RG'): None, ('RB', 'B'): None, ('RGB', 'GB'): None}
    for (tag, target), want in cases.items():
        vx.mod("core.channels").put(ob.data, "Base", tag=tag)
        e.target = target
        assert effects_ui.unused_target(ng, e) == want, (tag, target)
