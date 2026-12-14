"""core.attrs against plain bmesh / attribute access: byte reads in both modes, loop resolution, masked writes."""
import bmesh
import bpy
import numpy as np
import vx

attrs = vx.mod("core.attrs")
FILE = vx.ROOT + "/docu/crocodile_demo.blend"
LAYER = "Main Color"


def open_croc(edit):
    bpy.ops.wm.open_mainfile(filepath=FILE, load_ui=False)
    ob = bpy.context.view_layer.objects.active
    if edit and ob.mode != 'EDIT':
        bpy.ops.object.mode_set(mode='EDIT')
    if not edit and ob.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    return ob


def brute(ob):
    if attrs.in_edit_mode(ob):
        bm = bmesh.from_edit_mesh(ob.data)
        lay = bm.loops.layers.color[LAYER]
        out = [tuple(round(x * 255) for x in l[lay]) for f in bm.faces for l in f.loops]
    else:
        out = [tuple(round(x * 255) for x in d.color_srgb) for d in ob.data.color_attributes[LAYER].data]
    return np.array(out, np.uint8)


def test_reads_match_brute_force_in_both_modes():
    for edit in (False, True):
        ob = open_croc(edit)
        assert attrs.in_edit_mode(ob) == edit
        a, b = vx.read_u8(ob, LAYER), brute(ob)
        assert a.shape == b.shape and (a == b).all(), f"edit={edit}: read != brute force"


def test_starts_match_polygons_in_both_modes():
    ob = open_croc(False)
    ref = np.array([p.loop_start for p in ob.data.polygons], np.int32)
    with attrs.snapshot(ob) as me:
        assert (attrs.starts_of(me) == ref).all()
    bpy.ops.object.mode_set(mode='EDIT')
    with attrs.snapshot(ob) as me:
        assert (attrs.starts_of(me) == ref).all()


def test_resolve_and_masked_writes_in_edit_mode():
    ob = open_croc(True)
    before = vx.read_u8(ob, LAYER)
    with attrs.snapshot(ob) as me:
        starts = attrs.starts_of(me)
    rng = np.random.default_rng(1)
    idx = np.unique(rng.integers(0, len(before), 500))
    bm = bmesh.from_edit_mesh(ob.data)
    loops = attrs.resolve_loops(bm, starts, idx)
    assert [l.index for l in loops] == [l.index for i, l in enumerate(f2 for f in bm.faces for f2 in f.loops)
                                        if i in set(idx.tolist())]
    lay = attrs.loop_layer(bm, LAYER)
    vals = rng.integers(0, 256, (len(idx), 4)).astype(np.uint8)
    attrs.write_loops(loops, lay, vals)  # (n, 4), all channels
    bmesh.update_edit_mesh(ob.data)
    want = before.copy()
    want[idx] = vals
    assert (vx.read_u8(ob, LAYER) == want).all() and (brute(ob) == want).all()
    for mask in ((False, False, False, True), (True, False, True, False), (True, True, True, True)):
        attrs.write_loops(loops, lay, np.array([9, 19, 29, 77], np.uint8), mask)  # one value, masked
        bmesh.update_edit_mesh(ob.data)
        for c in range(4):
            if mask[c]:
                want[idx, c] = (9, 19, 29, 77)[c]
        assert (vx.read_u8(ob, LAYER) == want).all(), mask
