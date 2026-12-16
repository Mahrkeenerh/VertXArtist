"""Set Color, Select By Color and HSV Adjust against numpy / colorsys references on the crocodile demo."""
import colorsys
import itertools

import bmesh
import bpy
import numpy as np
import vx

table = vx.mod("core.table")
attrs = vx.mod("core.attrs")
FILE = vx.ROOT + "/docu/crocodile_demo.blend"
LAYER = "Main Color"
MODES = {"vert": (True, False, False), "edge": (False, True, False), "face": (False, False, True)}


def setup(mode, seed=1, ratio=0.35):
    bpy.ops.wm.open_mainfile(filepath=FILE, load_ui=False)  # saved in Edit Mode
    ob = bpy.context.view_layer.objects.active
    bpy.context.tool_settings.mesh_select_mode = MODES[mode]
    bpy.ops.mesh.select_all(action='DESELECT')
    bpy.ops.mesh.select_random(ratio=ratio, seed=seed)
    bpy.context.view_layer.update()
    return ob


def colours(ob):
    return vx.read_u8(ob, LAYER)


def selected_corners(ob, mode):
    """Boolean per corner straight from bmesh flags: face flag in face mode, vertex flag otherwise."""
    bm = bmesh.from_edit_mesh(ob.data)
    face = mode == "face"
    return np.array([(f.select if face else l.vert.select) for f in bm.faces for l in f.loops])


def ops_set_color(**kw):
    return bpy.ops.vertx_artist.set_color('EXEC_DEFAULT', **kw)


def test_set_color_static_from_panel():
    ob = setup("face")
    s = bpy.context.window_manager.vertx_settings
    s.color = (1.0, 0.0, 0.0)
    bpy.ops.vertx_artist.set_color('EXEC_DEFAULT', color=(0, 0, 0))  # last-used: black
    before = colours(ob)
    sel = selected_corners(ob, "face")
    bpy.ops.vertx_artist.set_color('EXEC_DEFAULT', use_static=True)
    got = colours(ob)
    assert (got[sel][:, :3] == (255, 0, 0)).all() and (got[~sel] == before[~sel]).all()
    assert (got[:, 3] == before[:, 3]).all()  # an RGBA layer gets RGB only


def test_set_color_nothing_selected_cancels():
    ob = setup("face", ratio=0.0)
    before = colours(ob)
    assert 'CANCELLED' in ops_set_color(color=(1, 1, 1))
    assert (colours(ob) == before).all()


def ref_hits(rgb, key_rgb, ignore, tol):
    """Colours matching key_rgb by the old add-on's HSV test, computed independently with colorsys."""
    ref = colorsys.rgb_to_hsv(*(c / 255 for c in key_rgb))
    out = set()
    for c in set(map(tuple, rgb.tolist())):
        h = colorsys.rgb_to_hsv(*(x / 255 for x in c))
        dh = abs(h[0] - ref[0])
        d = (min(dh, 1 - dh), abs(h[1] - ref[1]), abs(h[2] - ref[2]))
        if all(ig or x <= tol for ig, x in zip(ignore, d)):
            out.add(c)
    return out


def expected_selection(ob, mode, key_rgb, tolerance, ignore, hsv_tol):
    """(set of vertex indices) in vert / edge mode: every vertex with a matching corner, whatever the tolerance;
    (set of face indices) in face mode. tolerance None = the default: a face needs every corner to match."""
    if tolerance is None:  # the default, as a count of non-matching corners (fractions: see test ..._v353)
        tolerance = 0
    rgb = colours(ob)[:, :3]
    hits = ref_hits(rgb, key_rgb, ignore, hsv_tol)
    ok = np.array([tuple(c) in hits for c in rgb.tolist()])
    bm = bmesh.from_edit_mesh(ob.data)
    out, i = set(), 0
    if mode == "face":
        for f in bm.faces:
            n = len(f.loops)
            m = ok[i:i + n]
            if (~m).sum() <= tolerance and m.any():
                out.add(f.index)
            i += n
        return out
    per = {}
    for f in bm.faces:
        for l in f.loops:
            per.setdefault(l.vert.index, []).append(ok[i])
            i += 1
    return {v for v, m in per.items() if any(m)}


def run_select(mode, key_rgb, **kw):
    ob = setup(mode)
    t = table.get()
    key = table.pack(*key_rgb)
    assert t.entry(key) is not None
    want = expected_selection(ob, mode, key_rgb, kw.get("tolerance"),
                              (kw.get("ignore_hue", False), kw.get("ignore_saturation", False), kw.get("ignore_value", False)),
                              kw.get("hsv_tolerance", 0.0))
    if kw.get("additive"):
        bm = bmesh.from_edit_mesh(ob.data)
        pre = {v.index for v in bm.verts if v.select} if mode != "face" else {f.index for f in bm.faces if f.select}
        want |= pre
    bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=key, **kw)
    bm = bmesh.from_edit_mesh(ob.data)
    if mode == "face":
        got = {f.index for f in bm.faces if f.select}
    else:
        got = {v.index for v in bm.verts if v.select}
        if mode == "edge":  # an edge is selected iff both its vertices are
            edges = {e.index for e in bm.edges if e.select}
            assert edges == {e.index for e in bm.edges if all(v.select for v in e.verts)}
    assert got == want, f"{mode} {kw}: {len(got)} vs {len(want)}"
    return got


def test_select_by_color_matches_reference():
    ob = setup("face")
    colours7 = sorted({tuple(c) for c in colours(ob)[:, :3].tolist()})
    assert len(colours7) == 7
    for mode in ("vert", "edge", "face"):
        assert any(len(run_select(mode, rgb)) for rgb in colours7)
        rgb = colours7[1]
        run_select(mode, rgb, additive=True)
        run_select(mode, rgb, ignore_value=True)
        run_select(mode, rgb, ignore_hue=True, ignore_saturation=True)
        run_select(mode, rgb, hsv_tolerance=0.15)
        run_select(mode, rgb, tolerance=0.5)  # vert / edge: no effect


def test_select_by_color_missing_colour_cancels():
    setup("face")
    assert 'CANCELLED' in bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=table.pack(1, 2, 3))


def test_hsv_adjust_matches_colorsys():
    """Within one step of colorsys on float64 (exact bytes: test_set_color_and_hsv_match_v353), selection only."""
    for mode in ("vert", "face"):
        for h, s, v in ((30, 0, 0), (0, -20, 0), (0, 0, 15), (-45, 10, -5), (360, 100, 100)):
            ob = setup(mode)
            before = colours(ob)
            sel = selected_corners(ob, mode)
            bpy.ops.vertx_artist.adjust_hsv('EXEC_DEFAULT', hue_change=h, saturation_change=s, value_change=v)
            want = before.copy()
            lut = {}
            for c in {tuple(x) for x in before[sel][:, :3].tolist()}:
                hh, ss, vv = colorsys.rgb_to_hsv(*(x / 255 for x in c))
                rgb = colorsys.hsv_to_rgb((hh + h / 360) % 1.0, max(0, min(1, ss + s / 100)), max(0, min(1, vv + v / 100)))
                lut[c] = [round(x * 255) for x in rgb]
            for i in np.flatnonzero(sel):
                want[i, :3] = lut[tuple(before[i, :3])]
            got = colours(ob)
            assert (got[~sel] == before[~sel]).all() and (got[:, 3] == before[:, 3]).all(), (mode, (h, s, v))
            assert np.abs(got.astype(int) - want).max() <= 1, (mode, (h, s, v))


def test_float_to_byte_matches_blender():
    """attrs.to_u8 gives the byte Blender stores for a float written to a bmesh loop colour (0.7 -> 179, 0.9 -> 230,
    where float64 rounding gives 178, 229): every k/255, the half-way points, typed decimals, random values."""
    k = np.arange(256)
    vals = np.concatenate([k / 255, (k + 0.5) / 255, (k + 0.4999) / 255, (k + 0.5001) / 255, np.arange(1, 100) / 100,
                           np.random.default_rng(3).random(3000)])
    vals = np.concatenate([vals, np.zeros(-len(vals) % 4)]).reshape(-1, 4)
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=30, y_subdivisions=30)  # 3364 corners
    ob = bpy.context.active_object
    ob.data.color_attributes.new(LAYER, 'BYTE_COLOR', 'CORNER')
    bpy.ops.object.mode_set(mode='EDIT')
    bm = bmesh.from_edit_mesh(ob.data)
    lay = bm.loops.layers.color[LAYER]
    loops = [l for f in bm.faces for l in f.loops]
    assert len(loops) >= len(vals)
    for loop, v in zip(loops, vals.tolist()):
        loop[lay] = v
    bmesh.update_edit_mesh(ob.data)
    got = vx.read_u8(ob, LAYER)[:len(vals)]
    assert (got == attrs.to_u8(vals)).all()
    assert attrs.to_u8([0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]).tolist() == [26, 51, 77, 102, 128, 153, 179, 204, 230]


def random_mesh(mode):
    """A 40 x 40 grid with random corner colours (fixed seed), 35% selected as setup() does."""
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=40, y_subdivisions=40)
    ob = bpy.context.active_object
    me = ob.data
    a = me.color_attributes.new("Col", 'BYTE_COLOR', 'CORNER')
    rng = np.random.default_rng(7)
    a.data.foreach_set("color_srgb", (rng.integers(0, 256, (len(me.loops), 4)) / 255).astype(np.float32).ravel())
    me.color_attributes.active_color_name = "Col"
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.context.tool_settings.mesh_select_mode = MODES[mode]
    bpy.ops.mesh.select_all(action='DESELECT')
    bpy.ops.mesh.select_random(ratio=0.35, seed=1)
    bpy.context.view_layer.update()
    return ob, "Col"


# Results of v3.5.3 itself (git master, run headless on Blender 5.2.5, Refresh after selecting): per case, sha1 of all
# corner bytes (read_u8) after Set Color / Adjust HSV on setup(mode) or random_mesh(mode).
WRITES_V353 = {
    "set/vert/(0.2, 0.6, 0.9)": "ff427c6bdd56", "set/vert/(0.7, 0.3, 0.1)": "909fa40e0c2a",
    "set/vert/(0.1, 0.5, 0.95)": "63b3a80a40be", "set/face/(0.2, 0.6, 0.9)": "32081425cdd3",
    "set/face/(0.7, 0.3, 0.1)": "74a6d0e7a73b", "set/face/(0.1, 0.5, 0.95)": "9d6f7c0f7ada",
    "hsv/croc/vert/(30, 0, 0)": "e4af982ba4a3", "hsv/croc/vert/(-45, 10, -5)": "6d913defdab1",
    "hsv/croc/vert/(0, 0, 15)": "4aba673e4fee", "hsv/croc/vert/(200, 100, 100)": "d6b058519869",
    "hsv/croc/vert/(-170, 40, -60)": "8989b2bf4640", "hsv/croc/face/(30, 0, 0)": "69f862855d84",
    "hsv/croc/face/(-45, 10, -5)": "9ee9a9f602e3", "hsv/croc/face/(0, 0, 15)": "00db48c05485",
    "hsv/croc/face/(200, 100, 100)": "e60b201ecc2a", "hsv/croc/face/(-170, 40, -60)": "f6a61053e65a",
    "hsv/rand/vert/(30, 0, 0)": "bdb282c6ab37", "hsv/rand/vert/(-45, 10, -5)": "2739a59dd30b",
    "hsv/rand/vert/(0, 0, 15)": "d94d9eb2c1ff", "hsv/rand/vert/(200, 100, 100)": "7ea81c99c501",
    "hsv/rand/vert/(-170, 40, -60)": "c2309f8b57de", "hsv/rand/face/(30, 0, 0)": "ea67bba02ccb",
    "hsv/rand/face/(-45, 10, -5)": "afaca14df62b", "hsv/rand/face/(0, 0, 15)": "d174e0b4acab",
    "hsv/rand/face/(200, 100, 100)": "c6ad399e164a", "hsv/rand/face/(-170, 40, -60)": "63740018e154"}


def test_set_color_and_hsv_match_v353():
    import ast
    import hashlib
    for case, want in WRITES_V353.items():
        kind, *where, mode, arg = case.split("/")
        arg = ast.literal_eval(arg)
        if where == ["rand"]:
            ob, layer = random_mesh(mode)
        else:
            ob, layer = setup(mode), LAYER
        if kind == "set":
            ops_set_color(color=arg)
        else:
            bpy.ops.vertx_artist.adjust_hsv('EXEC_DEFAULT', hue_change=arg[0], saturation_change=arg[1],
                                            value_change=arg[2])
        assert hashlib.sha1(vx.read_u8(ob, layer).tobytes()).hexdigest()[:12] == want, case


def two_objects():
    """The crocodile twice (+ an object without the layer) in Edit Mode together."""
    ob = setup("face")
    bpy.ops.object.mode_set(mode='OBJECT')
    twin = ob.copy()
    twin.data = ob.data.copy()
    bare = bpy.data.objects.new("bare", bpy.data.meshes.new_from_object(ob))
    bare.data.color_attributes.remove(bare.data.color_attributes[LAYER])
    for o in (twin, bare):
        bpy.context.scene.collection.objects.link(o)
    for o in (ob, twin, bare):
        o.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='DESELECT')
    bpy.context.view_layer.update()
    return ob, twin


def test_multi_object_operators():
    ob, twin = two_objects()
    t = table.get()
    assert len(t.scans) == 2 and t.skipped == ["bare"]
    key = t.entries[0].key
    bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=key)
    for o in (ob, twin):
        bm = bmesh.from_edit_mesh(o.data)
        assert any(f.select for f in bm.faces), o.name
    n = [sum(f.select for f in bmesh.from_edit_mesh(o.data).faces) for o in (ob, twin)]
    assert n[0] == n[1] > 0
    before = [colours(o) for o in (ob, twin)]
    ops_set_color(color=(1, 0, 0))
    for o, b in zip((ob, twin), before):
        got = colours(o)
        sel = selected_corners(o, "face")
        assert (got[sel][:, :3] == (255, 0, 0)).all() and (got[~sel] == b[~sel]).all()
    assert table.get().skipped == ["bare"]


# Selections made by v3.5.3 itself (git master, run headless on crocodile_demo.blend: Refresh, then Select By Color
# on every swatch with these arguments; old names selection_tolerance / hsv_tolerance / ignore_*). Per case: sha1 of
# the sorted "rgb:selected indices" strings (vertex indices in vertex mode, face indices in face mode).
OLD_ARGS = {"default": {}, "t25": {"tolerance": 0.25}, "t50": {"tolerance": 0.5}, "t100": {"tolerance": 1.0},
            "t50_exact": {"tolerance": 0.5, "hsv_tolerance": 0.0}, "t0_exact": {"hsv_tolerance": 0.0},
            "hsv15": {"hsv_tolerance": 0.15}, "ign_v": {"ignore_value": True},
            "ign_hs_t25": {"ignore_hue": True, "ignore_saturation": True, "tolerance": 0.25}}
V353 = {"vert/default": "723f13e6cb49", "vert/t25": "723f13e6cb49", "vert/t50": "723f13e6cb49",
        "vert/t100": "723f13e6cb49", "vert/t50_exact": "324ba27fb0ed", "vert/t0_exact": "42db321069a3",
        "vert/hsv15": "7c01ce539666", "vert/ign_v": "0d16fc4df8cb", "vert/ign_hs_t25": "723f13e6cb49",
        "face/default": "ca400d58d0b6", "face/t25": "ca400d58d0b6", "face/t50": "ca400d58d0b6",
        "face/t100": "3ef9882bd9c4", "face/hsv15": "0499bfb8be00", "face/ign_v": "0a3426d7333f",
        "face/ign_hs_t25": "ca400d58d0b6",
        # v3.5.3 selected nothing here (exact float equality, the bug D10 removes); an exact match on bytes gives
        # what its 0.0001 default gave:
        "face/t50_exact": "ca400d58d0b6", "face/t0_exact": "ca400d58d0b6"}
# Deliberate departures from v3.5.3, checked against `any_corner` instead:
# - at tolerance 1.0 its face path selected every face (0 / n >= 0); now a face needs a matching corner. The stored
#   v3.5.3 digest is checked to be "every face", so the departure is exactly the zero-match faces.
# - in vertex mode it applied Tolerance when HSV Tolerance was 0 (and nothing ignored); now every vertex with a
#   matching corner is selected, whatever the tolerance. Only the cases where v3.5.3 selected differently are here.
EVERY_FACE = {"face/t100", "face/t1.0"}
ANY_VERTEX = {"vert/t50_exact", "vert/t0_exact", "vert/exact_t0.0", "vert/exact_t0.25", "vert/exact_t0.5"}


def digest(parts):
    import hashlib
    return hashlib.sha1("|".join(sorted(parts)).encode()).hexdigest()[:12]


def selection_parts(ob, mode, entries, kw):
    parts = []
    for e in entries:
        bpy.ops.mesh.select_all(action='DESELECT')
        bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=e.key, **kw)
        bm = bmesh.from_edit_mesh(ob.data)
        got = [x.index for x in (bm.verts if mode == "vert" else bm.faces) if x.select]
        parts.append(f"{tuple(e.rgb)}:{','.join(map(str, got))}")
    return parts


def any_corner(ob, mode, entries, kw):
    """Per entry: the faces (face mode) or vertices (otherwise) with at least one corner of a colour matching it
    (colorsys HSV test), and the same parts with every face / vertex. Independent of the add-on."""
    ignore = (kw.get("ignore_hue", False), kw.get("ignore_saturation", False), kw.get("ignore_value", False))
    rgb = vx.read_u8(ob, ob.data.color_attributes.active_color.name)[:, :3]
    owner = np.empty(len(rgb), np.int64)  # corner (loop index) -> face or vertex index
    bm = bmesh.from_edit_mesh(ob.data)
    for f in bm.faces:
        for l in f.loops:
            owner[l.index] = f.index if mode == "face" else l.vert.index
    n = len(bm.faces) if mode == "face" else len(bm.verts)
    parts, every = [], []
    for e in entries:
        hits = ref_hits(rgb, tuple(e.rgb), ignore, kw.get("hsv_tolerance", 0.0001))
        ok = np.array([tuple(c) in hits for c in rgb.tolist()])
        sel = np.flatnonzero(np.bincount(owner, weights=ok, minlength=n) > 0)
        parts.append(f"{tuple(e.rgb)}:{','.join(map(str, sel.tolist()))}")
        every.append(f"{tuple(e.rgb)}:{','.join(map(str, range(n)))}")
    return parts, every


def check_case(ob, mode, name, kw, old):
    case = f"{mode}/{name}"
    got = digest(selection_parts(ob, mode, table.get().entries, kw))
    if case not in EVERY_FACE | ANY_VERTEX:
        assert got == old, (mode, name)
        return
    want, every = any_corner(ob, mode, table.get().entries, kw)
    if case in EVERY_FACE:
        assert digest(every) == old, (mode, name, "v3.5.3 selected every element here")
    assert digest(want) != old, (mode, name, "the case must differ from v3.5.3")
    assert got == digest(want), (mode, name)


def test_select_by_color_matches_v353():
    for mode in ("vert", "face"):
        ob = setup(mode, ratio=0.0)
        for name, kw in OLD_ARGS.items():
            check_case(ob, mode, name, kw, V353[f"{mode}/{name}"])


def test_panel_passes_preference_tolerance():
    ob = setup("face", ratio=0.0)
    prefs = vx.mod("prefs").get()
    assert prefs.selection_tolerance == 0.0
    prefs.selection_tolerance = 1.0  # every face with a corner of the colour qualifies
    try:
        ui = vx.mod("ui")
        class Fake:  # what the panel's draw sets on the button
            key = tolerance = None
        row = type("Row", (), {"operator": lambda self, *a, **k: Fake, "prop": lambda *a, **k: None})()
        layout = type("L", (), {"row": lambda self, align=True: row})()
        ui.swatch(layout, bpy.context.window_manager.vertx_swatches[0])
        assert Fake.tolerance == 1.0
    finally:
        prefs.selection_tolerance = 0.0


def test_select_by_color_skips_hidden():
    ob = setup("face", ratio=0.3, seed=4)
    bpy.ops.mesh.hide(unselected=False)
    bpy.context.view_layer.update()
    bm = bmesh.from_edit_mesh(ob.data)
    hidden = {f.index for f in bm.faces if f.hide}
    assert hidden
    for mode in ("face", "vert"):
        bpy.context.tool_settings.mesh_select_mode = MODES[mode]
        for e in table.get().entries:
            bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=e.key, additive=True)
        bm = bmesh.from_edit_mesh(ob.data)
        assert not any(x.select for x in bm.verts if x.hide) and not any(f.select for f in bm.faces if f.hide), mode
        assert any(f.select for f in bm.faces)


def hidden_setup():
    """Some faces hidden (Blender never selects them), then every visible vertex selected in vertex mode: a selected
    vertex also has corners on hidden faces."""
    ob = setup("face", ratio=0.3, seed=4)
    bpy.ops.mesh.hide(unselected=False)
    bpy.context.tool_settings.mesh_select_mode = MODES["vert"]
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.context.view_layer.update()
    bm = bmesh.from_edit_mesh(ob.data)
    hidden = np.array([f.hide for f in bm.faces for _ in f.loops])
    sel = np.array([l.vert.select for f in bm.faces for l in f.loops])
    assert (hidden & sel).any() and (~hidden & sel).any()
    return ob, hidden, sel


def test_hidden_faces_are_never_written():
    """Set Color and HSV Adjust in vertex mode: the corners of hidden faces keep their colour (v3.5.3 wrote them)."""
    for op in ("set", "hsv"):
        ob, hidden, sel = hidden_setup()
        before = colours(ob)
        if op == "set":
            ops_set_color(color=(0.0, 1.0, 0.0))
        else:
            bpy.ops.vertx_artist.adjust_hsv('EXEC_DEFAULT', hue_change=90)
        got = colours(ob)
        assert (got[hidden] == before[hidden]).all(), f"{op} wrote into hidden faces"
        assert (got[sel & ~hidden] != before[sel & ~hidden]).any(), op
        assert sum(e.selected for e in table.get().entries) == (sel & ~hidden).sum(), "selected counts include hidden"


def test_select_by_color_vertex_mode_counts_visible_corners_only():
    """A vertex qualifies by the corners of its visible faces: one whose only corners of the colour are on hidden
    faces is not selected (v3.5.3 counted every corner). Tolerance plays no part in vertex mode."""
    ob, hidden, _ = hidden_setup()
    for tol, hsv in itertools.product((0.0, 0.5), (0.0, 0.0001)):
        for e in table.get().entries:
            bpy.ops.mesh.select_all(action='DESELECT')
            bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=e.key, tolerance=tol, hsv_tolerance=hsv)
            bm = bmesh.from_edit_mesh(ob.data)
            lay = bm.loops.layers.color[LAYER]
            want = []
            for v in bm.verts:
                vis = [l for l in v.link_loops if not l.face.hide]
                m = sum(tuple(round(c * 255) for c in l[lay][:3]) == e.rgb for l in vis)
                want.append(m > 0)
            assert [v.select for v in bm.verts] == want, (e.rgb, tol, hsv)


def test_linked_duplicates_count_once_and_write_once():
    """Two objects sharing one mesh, both selected when entering Edit Mode (5.2 puts only one of them in Edit Mode):
    one scan, no doubled counts, one write per corner."""
    ob = setup("face")
    bpy.ops.object.mode_set(mode='OBJECT')
    twin = ob.copy()  # linked duplicate: same mesh
    bpy.context.scene.collection.objects.link(twin)
    for o in (ob, twin):
        o.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    assert twin.data == ob.data and ob.data.is_editmode and len(table.edit_objects()) == 1
    bpy.context.view_layer.update()
    t = table.get()
    assert len(t.scans) == 1 and not t.skipped and sum(e.count for e in t.entries) == 11196
    before = colours(ob)
    sel = selected_corners(ob, "face")
    ops_set_color(color=(0.2, 0.4, 0.6))
    got = colours(ob)
    assert (got[sel][:, :3] == (51, 102, 153)).all() and (got[~sel] == before[~sel]).all()
    bpy.context.view_layer.update()
    sw = bpy.context.window_manager.vertx_swatches
    table.get()
    i = next(i for i, s in enumerate(sw) if tuple(round(c * 255) for c in s.color) == (51, 102, 153))
    sw[i].color = (1.0, 0.0, 0.0)
    got2 = colours(ob)
    assert (got2[sel][:, :3] == (255, 0, 0)).all() and (got2[~sel] == before[~sel]).all()


def test_empty_mesh_in_edit_mode_with_others():
    ob = setup("face")
    bpy.ops.object.mode_set(mode='OBJECT')
    empty = bpy.data.objects.new("empty", bpy.data.meshes.new("empty"))
    empty.data.color_attributes.new(LAYER, 'BYTE_COLOR', 'CORNER')
    bpy.context.scene.collection.objects.link(empty)
    for o in (ob, empty):
        o.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.context.view_layer.update()
    for mode in ("face", "vert"):
        bpy.context.tool_settings.mesh_select_mode = MODES[mode]
        t = table.get()
        assert len(t.scans) == 2 and sum(e.count for e in t.entries) == 11196
        assert 'FINISHED' in bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=t.entries[0].key)
        assert 'FINISHED' in bpy.ops.vertx_artist.adjust_hsv('EXEC_DEFAULT', hue_change=10)
        assert 'FINISHED' in ops_set_color(color=(0.5, 0.5, 0.5))


def test_operators_right_after_other_edits_without_evaluation():
    """Operators run back to back from a script, no evaluation asked for in between: the table must not be used stale
    (old corner indices after a topology change, old colours after a recolour). Holds because bpy.ops evaluates
    the depsgraph before each operator; table.get() relies on that."""
    ob = setup("face")
    bpy.ops.mesh.subdivide()  # topology change, no settle
    before = colours(ob)
    sel = selected_corners(ob, "face")
    ops_set_color(color=(0.2, 0.4, 0.6))
    got = colours(ob)
    assert (got[sel][:, :3] == (51, 102, 153)).all() and (got[~sel] == before[~sel]).all()
    bm = bmesh.from_edit_mesh(ob.data)  # a script recolours one face, then selects by that colour at once
    lay = bm.loops.layers.color[LAYER]
    bm.faces.ensure_lookup_table()
    for l in bm.faces[3].loops:
        l[lay] = (0.0, 1.0, 0.0, l[lay][3])
    bmesh.update_edit_mesh(ob.data, loop_triangles=False, destructive=False)
    bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=table.pack(0, 255, 0))
    bm = bmesh.from_edit_mesh(ob.data)
    assert [f.index for f in bm.faces if f.select] == [3]


PALETTE = np.array([(255, 0, 0, 255), (0, 0, 255, 255), (0, 200, 0, 255), (250, 250, 0, 255)], np.float32) / 255


def build_mixed(name="Col"):
    """16x16 grid, corner colours drawn from 4 colours (55/25/10/10 %), seeded: faces mix colours, so tolerances
    0 / 0.25 / 0.5 / 0.75 / 1 all select differently. Built the same way for the v3.5.3 run."""
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=16, y_subdivisions=16)
    ob = bpy.context.active_object
    bpy.ops.object.mode_set(mode='OBJECT')
    a = ob.data.color_attributes.new(name, 'BYTE_COLOR', 'CORNER')
    ob.data.color_attributes.active_color = a
    pick = np.random.default_rng(7).choice(4, len(ob.data.loops), p=[0.55, 0.25, 0.1, 0.1])
    a.data.foreach_set("color_srgb", PALETTE[pick].ravel())
    ob.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    return ob


MIXED_ARGS = {"vert": {**{f"exact_t{t}": {"tolerance": t, "hsv_tolerance": 0.0} for t in (0.0, 0.25, 0.5, 0.75, 1.0)},
                       "default": {}, "ign_hs": {"ignore_hue": True, "ignore_saturation": True}},
              "face": {**{f"t{t}": {"tolerance": t} for t in (0.0, 0.25, 0.5, 0.75, 1.0)},
                       "hsv40_t25": {"hsv_tolerance": 0.4, "tolerance": 0.25},
                       "ign_v_t50": {"ignore_value": True, "tolerance": 0.5}}}
MIXED_V353 = {"vert/exact_t0.0": "e5d57de7cc9f", "vert/exact_t0.25": "8bd1b88f4929", "vert/exact_t0.5": "c95f6527377f",
              "vert/exact_t0.75": "8ff76309fdfb", "vert/exact_t1.0": "8ff76309fdfb", "vert/default": "8ff76309fdfb",
              "vert/ign_hs": "27d457db05fc", "face/t0.0": "2cc389c1768a", "face/t0.25": "7d97c682a62e",
              "face/t0.5": "48446e1087ea", "face/t0.75": "a5be373ea22e", "face/t1.0": "64d73e28a998",
              "face/hsv40_t25": "4726ea78daec", "face/ign_v_t50": "48446e1087ea"}


def test_select_by_color_tolerances_match_v353_on_mixed_faces():
    for mode, cases in MIXED_ARGS.items():
        ob = build_mixed()
        bpy.context.tool_settings.mesh_select_mode = MODES[mode]
        bpy.context.view_layer.update()
        assert len(table.get().entries) == 4
        for name, kw in cases.items():
            check_case(ob, mode, name, kw, MIXED_V353[f"{mode}/{name}"])


def test_tolerance_one_needs_a_matching_corner():
    """Tolerance 1.0: faces / vertices without a corner of the colour stay unselected, in every select mode, with
    HSV Tolerance 0 and v3.5.3's default 0.0001."""
    for mode in ("vert", "edge", "face"):
        for hsv in (0.0, 0.0001):
            ob = build_mixed()
            bpy.context.tool_settings.mesh_select_mode = MODES[mode]
            bpy.context.view_layer.update()
            unit = "face" if mode == "face" else "vert"
            for e in table.get().entries:
                kw = {"tolerance": 1.0, "hsv_tolerance": hsv}
                want = {int(i) for i in any_corner(ob, unit, [e], kw)[0][0].split(":")[1].split(",") if i}
                bpy.ops.mesh.select_all(action='DESELECT')
                bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=e.key, **kw)
                bm = bmesh.from_edit_mesh(ob.data)
                elems = bm.faces if unit == "face" else bm.verts
                got = {x.index for x in elems if x.select}
                assert got == want and 0 < len(want) < len(elems), (mode, hsv, tuple(e.rgb), len(got), len(want))
                if mode == "edge":
                    assert {x.index for x in bm.edges if x.select} == \
                        {x.index for x in bm.edges if all(v.select for v in x.verts)}


def put_colours(ob, rgba):
    """Write (n_corners, 4) uint8 colours back to the edit mesh (bmesh loop colours, corners in face order) and
    evaluate, as an outside edit."""
    bm = bmesh.from_edit_mesh(ob.data)
    lay = bm.loops.layers.color[LAYER]
    for loop, v in zip((l for f in bm.faces for l in f.loops), (rgba / 255).tolist()):
        loop[lay] = v
    bmesh.update_edit_mesh(ob.data)
    bpy.context.view_layer.update()


# Channel tag -> {channel: value written} for Set Color with VAL, written out by hand (an 'A' layer takes the colour's
# brightest channel, as v3.5.3 did)
VAL = (51, 128, 230)
TAG_WRITES = {'RGBA': {0: 51, 1: 128, 2: 230}, 'RGB': {0: 51, 1: 128, 2: 230}, 'R': {0: 51}, 'G': {1: 128},
              'B': {2: 230}, 'A': {3: 230}}


def test_set_color_writes_the_tags_channels_in_every_select_mode():
    """The layer's channel tag alone says what Set Color writes. The file is loaded once per select mode; between tags
    its colours are written back (checked)."""
    channels = vx.mod("core.channels")
    for mode in ("vert", "edge", "face"):
        ob = setup(mode)
        before = colours(ob)
        kind = "face" if mode == "face" else "vert"
        sel = selected_corners(ob, kind)
        for tag, writes in TAG_WRITES.items():
            channels.put(ob.data, LAYER, tag=tag)
            assert ops_set_color(color=tuple(v / 255 for v in VAL)) == {'FINISHED'}
            want = before.copy()
            for c, v in writes.items():
                want[sel, c] = v
            assert (colours(ob) == want).all(), (mode, tag)
            put_colours(ob, before)
            assert (colours(ob) == before).all() and (selected_corners(ob, kind) == sel).all(), ("restore", mode, tag)


def test_redo_panels_show_named_settings_only():
    """What each operator's redo panel lists (its properties without HIDDEN): Set Color only an RGB "Color" (no alpha,
    no channel boxes until M3), every listed property with a proper name; HSV Tolerance shows its default 0.0001."""
    shown = {}
    for name in ("set_color", "select_by_color", "adjust_hsv", "add_color_layer", "convert_color_layer"):
        rna = getattr(bpy.ops.vertx_artist, name).get_rna_type()
        props = [p for p in rna.properties if p.identifier != "rna_type" and not p.is_hidden]
        assert all(p.name and p.name[0].isupper() and p.name != p.identifier for p in props), name
        shown[name] = [p.name for p in props]
    assert shown["set_color"] == ["Color"]
    color = bpy.ops.vertx_artist.set_color.get_rna_type().properties["color"]
    assert color.array_length == 3 and color.subtype == 'COLOR_GAMMA'
    assert bpy.ops.vertx_artist.select_by_color.get_rna_type().properties["hsv_tolerance"].precision >= 4


def test_select_by_color_clicks_start_from_exact_matching():
    """Redo-panel changes to HSV Tolerance and the Ignore flags apply to that selection only: they are not kept as
    the operator's last-used values for the next swatch click (v3.5.3 kept them; Tolerance comes from the
    preference on every click). The real click is in tests/gui/gui_shift_click.py."""
    rna = bpy.ops.vertx_artist.select_by_color.get_rna_type()
    for name in ("hsv_tolerance", "ignore_hue", "ignore_saturation", "ignore_value"):
        assert rna.properties[name].is_skip_save, name


def test_select_by_color_with_vertex_and_face_modes_together():
    """Vertex (or edge) and face select modes on together: a swatch click (default HSV tolerance) selects what vertex
    mode selects; with a Tolerance the faces face mode would select stay selected too (the vertex flush keeps them, as
    their vertices are selected), and every face is selected exactly when all its vertices are."""
    def pick(mode, e, **kw):
        bpy.context.tool_settings.mesh_select_mode = mode
        bpy.ops.mesh.select_all(action='DESELECT')
        bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=e.key, **kw)
        bm = bmesh.from_edit_mesh(ob.data)
        return {v.index for v in bm.verts if v.select}, {f.index for f in bm.faces if f.select}
    ob = build_mixed()
    bpy.context.view_layer.update()
    for e in table.get().entries:
        for mixed in ((True, False, True), (False, True, True)):
            assert pick(mixed, e) == pick(MODES["vert"], e), (mixed, e.rgb)
            verts, faces = pick(mixed, e, tolerance=0.5)
            assert verts >= pick(MODES["vert"], e, tolerance=0.5)[0]
            assert faces >= pick(MODES["face"], e, tolerance=0.5)[1]
            assert faces == {f.index for f in bmesh.from_edit_mesh(ob.data).faces if all(v.index in verts for v in f.verts)}
