"""Reduce Colors: the grouping on synthetic colour sets (automatic count, accents, gradients, noise, greys, dark
crevices), Clean Up, the compressed positions, the operators' scope and writes (Edit Mode selection, Object Mode whole
meshes, alpha, channel tags, several meshes grouped together), the Color Space view (collection, follow, keep the last
scope, save and reload, another scene, never in scope, the outline, the group marks), the Preview (what Cluster then
writes, following sliders, selection and layers, Edit Mode, undo, redo, save and reload, nothing left when off), the
folded box, the points picked in Edit Mode (the dots join the Edit Mode session and stay out of scope and never active,
their colours in front, a ring behind when picked, a dot picked whole or not at all, picks kept by colour through sliders
and new colours, Set Color on the picked points' colours: on the selection or the whole meshes, alpha and channel
tags; nothing picked: Set Color as ever) and the speed of a slider tick on ~42,000 colours in Object and Edit Mode.

References are computed here with numpy / colorsys, never through the add-on's own code under test."""
import colorsys
import os
import tempfile
import time

import bmesh
import bpy
import numpy as np
import vx

table = vx.mod("core.table")
channels = vx.mod("core.channels")
group = vx.mod("reduce.group")
model = vx.mod("reduce.model")
view = vx.mod("reduce.view")
preview = vx.mod("reduce.preview")
members = vx.mod("stack.members")


# --- synthetic colour sets ----------------------------------------------------------------------------------------

def u8(f):
    return np.clip(np.round(np.asarray(f) * 255), 0, 255).astype(np.uint8)


def distinct(rgb, counts):
    """Merge equal colours: (uint8 rgb, counts) with each colour once."""
    key = rgb[:, 0].astype(np.int64) | rgb[:, 1].astype(np.int64) << 8 | rgb[:, 2].astype(np.int64) << 16
    u, inv = np.unique(key, return_inverse=True)
    c = np.bincount(inv.ravel(), counts)
    return np.stack([u & 255, u >> 8 & 255, u >> 16], 1).astype(np.uint8), c


def shaded(hues, n=8000, sat=0.8, vlo=0.15, vhi=1.0, noise=0.004, seed=1):
    """Baked shading: every hue in n shades of value, with a little per-channel noise."""
    rng = np.random.default_rng(seed)
    rgb, cnt = [], []
    for h in hues:
        v = rng.uniform(vlo, vhi, n)
        f = np.array([colorsys.hsv_to_rgb(h, sat, x) for x in v]) + rng.normal(0, noise, (n, 3))
        rgb.append(u8(f))
        cnt.append(rng.integers(1, 60, n))
    return distinct(np.concatenate(rgb), np.concatenate(cnt).astype(float))


def accent():
    """Three large flat areas with float noise and a tiny bright red accent (30 corners)."""
    rng = np.random.default_rng(1)
    parts = [(u8(np.array(base) + rng.normal(0, 0.006, (4000, 3))), np.full(4000, n / 4000))
             for base, n in (((0.55, 0.55, 0.55), 300000), ((0.2, 0.5, 0.2), 200000), ((0.3, 0.45, 0.8), 250000))]
    parts.append((u8([[1.0, 0.1, 0.1]] * 3), np.full(3, 10.0)))
    return distinct(np.concatenate([p for p, _ in parts]), np.concatenate([c for _, c in parts]))


def auto(rgb, counts, space='HSV', comp=(0, 0, 0)):
    return group.group(group.positions(rgb, counts, space, comp), counts)[1]


def gradient(n, a=(0.9, 0.2, 0.1), b=(0.1, 0.3, 0.9)):
    t = np.linspace(0, 1, n)[:, None]
    return distinct(u8((1 - t) * np.array(a) + t * np.array(b)), np.full(n, 40.0))


def test_auto_count_on_synthetic_sets():
    rng = np.random.default_rng(1)
    five = shaded([0.0, 0.1, 0.33, 0.6, 0.8])
    assert auto(*five, comp=(0, 0, 1)) == 5  # Flatten: one per hue
    assert 5 < auto(*five) <= 25  # all axes: a few shades per hue, far fewer than the ~8,000 colours
    acc = accent()
    for space in ('HSV', 'RGB'):
        assert auto(*acc, space=space) == 4  # the accent survives
    grad = gradient(3000)
    assert 3 <= auto(*grad) <= 10 and 3 <= auto(*grad, space='RGB') <= 10  # no natural count: a modest one
    for n in (20, 60):  # a short and a long smooth gradient both give a handful
        assert 3 <= auto(*gradient(n)) <= 8 and 2 <= auto(*gradient(n, (0.1,) * 3, (0.9,) * 3)) <= 8
    base = rng.uniform(0, 1, (6, 3))
    noisy = distinct(u8(np.repeat(base, 500, 0) + rng.uniform(-2.5 / 255, 2.5 / 255, (3000, 3))), np.full(3000, 30.0))
    assert auto(*noisy) == 6 and auto(*noisy, space='RGB') == 6
    levels = np.repeat([0.1, 0.3, 0.5, 0.7, 0.9], 400)[:, None].repeat(3, 1) + rng.normal(0, 0.004, (2000, 1))
    greys = distinct(u8(levels), np.full(2000, 50.0))
    assert auto(*greys) == 5 and auto(*greys, comp=(0, 0, 1)) == 1  # greys: value is all they have
    one = distinct(u8(np.array([0.4, 0.5, 0.6]) + rng.normal(0, 0.004, (500, 3))), np.full(500, 20.0))
    assert auto(*one) == 1  # one colour with float noise
    assert auto(np.array([(100, 50, 50)], np.uint8), np.array([10.0])) == 1
    assert auto(np.array([(100, 50, 50), (101, 50, 50)], np.uint8), np.array([10.0, 3.0])) == 1
    rgb3 = np.array([(255, 0, 0), (0, 255, 0), (0, 0, 255)], np.uint8)
    for space in ('HSV', 'RGB'):
        assert auto(rgb3, np.full(3, 10.0), space=space) == 3


def test_auto_count_cuts_the_running_maximum():
    """The merge heights are not quite rising (log weights): the count cuts their running maximum, so a dip below
    the threshold after a merge above it does not count."""
    merges = [(0, 1, 0.1), (0, 2, group.CUT * 2), (0, 3, group.CUT / 2), (0, 4, group.CUT * 3)]
    assert group.auto_count(merges, 5) == 4
    assert group.auto_count([], 1) == 1


def test_flatten_keeps_black_grey_and_white_apart():
    """Flatten (value compressed, near-greys keeping theirs): a shaded red becomes one colour, black, grey
    and white parts stay three. Manual's Value at 100 % makes all greys one."""
    red = shaded([0.0], n=3000, sat=0.8)
    rng = np.random.default_rng(4)
    greys = distinct(u8(np.repeat([0.05, 0.5, 0.95], 300)[:, None].repeat(3, 1) + rng.normal(0, 0.003, (900, 1))),
                     np.full(900, 80.0))
    rgb, counts = np.r_[red[0], greys[0]], np.r_[red[1], greys[1]]
    lab, k, _ = group.group(group.positions(rgb, counts, 'HSV', (0, 0, 1), greys=True), counts)
    assert k == 4, k
    lab, k, _ = group.group(group.positions(rgb, counts, 'HSV', (0, 0, 1)), counts)
    assert k == 2, k


def test_hue_target_is_the_most_used_hue_not_the_most_used_colour():
    """Hue at 100 %: the direction is the hue most used over all its shades (usage x saturation summed over hue
    bins), not the hue of the single colour with the most corners."""
    skin = shaded([0.07], n=5000, sat=0.5, noise=0.003)  # many shades, a few corners each
    belt = np.array([(30, 200, 40)], np.uint8), np.array([2000.0])  # one flat green, many corners
    rgb, counts = np.r_[skin[0], belt[0]], np.r_[skin[1], belt[1]]
    assert counts[-1] > skin[1].max() and counts[:-1].sum() > 10 * counts[-1]
    pts = group.positions(rgb, counts, 'HSV', (1, 0, 0))
    ang = np.arctan2(pts[-1, 1], pts[-1, 0]) / (2 * np.pi) % 1
    assert abs(ang - 0.07) < 0.02, ang


def test_dark_crevices_keep_their_hue():
    """Walls shaded down to near black: with value compressed, the dark shades join their hue (the 8-bit noise near
    black does not scatter them over the hue circle)."""
    rgb, counts = shaded([0.0, 0.62, 0.3], n=10000, sat=0.75, vlo=0.05, vhi=0.9, noise=0.002, seed=5)
    pts = group.positions(rgb, counts, 'HSV', (0, 0, 1))
    lab, k, _ = group.group(pts, counts)
    assert k == 3, k
    hues = np.array([colorsys.rgb_to_hsv(*(c / 255))[0] for c in rgb[group.pick(rgb, counts, lab, k)]])
    assert np.allclose(sorted(hues), [0, 0.3, 0.62], atol=0.03), hues
    for h in (0.0, 0.3, 0.62):  # every colour of a wall, its darkest shades too, is in its wall's group
        mine = np.abs(np.array([colorsys.rgb_to_hsv(*(c / 255))[0] for c in rgb]) - h) < 0.02
        assert len(np.unique(lab[mine & (rgb.max(1) > 40)])) == 1


def test_thinning_keeps_points_near_their_representative():
    """With an axis fully compressed (every point at one height) float rounding must not throw far-apart cells
    together (a cell index of -1 used to swallow the other axes' indices)."""
    for seed in range(4):
        rgb, counts = shaded([0.0, 0.33, 0.62], n=8000, sat=0.75, vlo=0.02, vhi=0.9, noise=0.004, seed=seed)
        pts = group.positions(rgb, counts, 'HSV', (0, 0, 1))
        which, c, _ = group.thin(pts, counts)
        assert np.sqrt(((pts - c[which]) ** 2).sum(1)).max() < 0.3  # about 1 before the fix


def test_noise_floor_near_black():
    lo, hi = group.NOISE  # chroma in bytes: no saturation at lo, full from hi
    assert 1 <= lo < hi <= 16  # only near black
    rgb = np.array([(2, 1, 1), (lo + 1 + hi, hi, hi), (200, 199, 199), (255, 0, 0), (0, 0, 0), (40, 40 - hi, 40 - hi)],
                   np.uint8)
    fade = group.noise_fade(rgb)
    assert fade[0] == 0 and 0 < fade[1] < 1 and fade[3] == 1 and fade[4] == 0 and fade[5] == 1
    pts = group.positions(rgb, np.ones(len(rgb)), "HSV", (0, 0, 0))
    assert np.hypot(*pts[0, :2]) == 0  # (2, 1, 1) sits on the grey axis, not at 50 % red
    assert np.isclose(np.hypot(*pts[3, :2]), 1)


def test_positions_compress_towards_targets():
    rng = np.random.default_rng(3)
    rgb = rng.integers(20, 255, (200, 3)).astype(np.uint8)
    counts = rng.integers(1, 100, 200).astype(float)
    f = rgb / 255.0
    mean = counts @ f / counts.sum()
    got = group.positions(rgb, counts, 'RGB', (0.5, 0, 1))
    assert np.allclose(got[:, 0], mean[0] + 0.5 * (f[:, 0] - mean[0])) and np.allclose(got[:, 1], f[:, 1])
    assert np.allclose(got[:, 2], mean[2])
    hsv = np.array([colorsys.rgb_to_hsv(*c) for c in f])
    flat = group.positions(rgb, counts, 'HSV', (1, 0, 0))
    radius = np.hypot(flat[:, 0], flat[:, 1])
    lo, hi = group.NOISE
    s = hsv[:, 1] * np.clip((rgb.max(1).astype(int) - rgb.min(1) - lo) / (hi - lo), 0, 1)
    assert np.allclose(radius, s)  # hue at 100 %: same radius ...
    ang = np.arctan2(flat[:, 1], flat[:, 0]) % (2 * np.pi)
    assert np.ptp(ang[s > 0]) < 1e-9  # ... one direction (which one: test_hue_target_...)
    half = group.positions(rgb, counts, 'HSV', (0.5, 0, 0))
    assert np.allclose(np.hypot(half[:, 0], half[:, 1]), s)  # half way: the same radius, all within half a turn
    col = s > 0.05
    d = (np.arctan2(half[:, 1], half[:, 0]) - ang[col][0] + np.pi) % (2 * np.pi) - np.pi
    assert np.ptp(d[col]) <= np.pi + 1e-9
    none = group.positions(rgb, counts, 'HSV', (0, 1, 0))
    assert np.allclose(none[:, :2], 0)  # saturation at 100 %: one line, the grey axis


def test_the_mouth_opens_at_the_emptiest_hues():
    """Compressing hue never parts similar colours: reds on both sides of hue 0 stay together, and so do the greens."""
    rgb, counts = shaded([0.97, 0.03, 0.33], noise=0.003)
    p, target, cut = group.coords(rgb, counts, 'HSV')
    col = p[:, 1] > 0.3
    h = p[col, 0] - cut
    assert (0.05 < h).all() and (h < 0.95).all(), (h.min(), h.max())


def test_flat_writes_the_colours_where_the_sliders_moved_them():
    """Apply: every axis of the colours moved towards its midpoint by its slider, so a narrow band is left part of the
    way and one value at 100 %; greys stay as they are."""
    rgb = np.array([(200, 50, 50), (50, 50, 200), (100, 100, 100)], np.uint8)
    counts = np.array([10.0, 30.0, 60.0])
    out = group.flat(rgb, counts, 'HSV', (0, 0.5, 1), (None, 0, 0.4), 0.15)
    for (r, g, b), new in zip(rgb[:2] / 255, out):
        h, s, _ = colorsys.rgb_to_hsv(r, g, b)
        assert np.allclose(new, colorsys.hsv_to_rgb(h, s / 2, 0.4))
    assert np.allclose(out[2], 100 / 255)  # the grey untouched
    out = group.flat(rgb, counts, 'HSV', (0, 1, 0), (None, 1.0, 0.4), 0.15)
    assert np.allclose(out[:2].min(1), 0)  # saturation to its midpoint: full
    for c in (0.25, 1):
        out = group.flat(rgb, counts, 'RGB', (c, 0, 0), (0.6, 0.5, 0.5), 0.15)
        red = rgb[:2, 0] / 255
        assert np.allclose(out[:2, 0], red + c * (0.6 - red)) and np.allclose(out[:, 1:], rgb[:, 1:] / 255)
    for h in (0.0, 1 / 3):  # hue to the one set, whichever side of the fan's mouth it is
        out = group.flat(rgb, counts, 'HSV', (1, 0, 0), (h, 0, 0.5), 0.15)
        assert all(abs((colorsys.rgb_to_hsv(*c)[0] - h + 0.5) % 1 - 0.5) < 1e-6 for c in out[:2])


def ref_grey(rgb, limit):
    """Greys by reference: saturation (colorsys) faded out near black by the chroma in bytes, at most `limit`."""
    s = np.array([colorsys.rgb_to_hsv(*(c / 255))[1] for c in rgb])
    lo, hi = group.NOISE
    return s * np.clip((rgb.max(1).astype(int) - rgb.min(1) - lo) / (hi - lo), 0, 1) <= limit


def split_set():
    """Shaded red and blue walls; greys at three levels (dark, mid, light; perfect greys), a light warm grey (5 %
    saturation) and 8-bit noise next to the dark grey. -> (rgb, counts, index of the warm grey, of the noise)."""
    walls = shaded([0.0, 0.62], n=3000, sat=0.8)
    rng = np.random.default_rng(4)
    greys = distinct(u8(np.repeat([0.03, 0.5, 0.9], 300)[:, None].repeat(3, 1) + rng.normal(0, 0.003, (900, 1))),
                     np.full(900, 80.0))
    extra = np.array([(200, 195, 190), (9, 8, 8), (8, 8, 10)], np.uint8)
    rgb = np.r_[walls[0], greys[0], extra]
    return rgb, np.r_[walls[1], greys[1], [500.0, 5, 5]], len(rgb) - 3, [len(rgb) - 2, len(rgb) - 1]


def manual(rgb, counts, space='HSV', comp=(0, 0, 0), targets=None, limit=0.15, colours=(True, None),
           greys=(True, None)):
    targets = targets or ((None, 0, 0.5) if space == 'HSV' else (0.5, 0.5, 0.5))
    return group.manual(rgb, counts, space, comp, targets, limit, colours, greys)


def test_split_greys_and_colours():
    """Manual groups the greys (noise-faded saturation at most the limit) and the colours apart: the compression
    moves the colours alone, greys are grouped by value alone; a set turned off is left as it is; the same split in
    RGB; limit 0: perfect greys and the noise near black only."""
    rgb, counts, warm, noise = split_set()
    grey = ref_grey(rgb, 0.15)
    assert grey[warm] and grey[noise].all() and 5 < grey.sum() < 1000 < (~grey).sum()
    v = rgb.max(1) / 255
    r = manual(rgb, counts, comp=(0, 0, 1))
    assert (r.grey == grey).all()
    assert np.allclose(r.pts[grey, 2], v[grey]) and np.allclose(r.pts[~grey, 2], 0.5)  # greys stay, colours flat
    assert r.sets == ((int((~grey).sum()), 2), (int(grey.sum()), 3)), r.sets
    new_grey = ref_grey(r.new, 0.15)
    assert new_grey[grey].all() and not new_grey[~grey].any()  # neither set takes the other's colours
    assert len(np.unique(r.new[grey], axis=0)) == 3 and (r.new[noise] == r.new[noise[0]]).all()
    assert np.ptp(r.new[noise].astype(int) - rgb[noise]) < 30  # the noise joins the dark grey
    off = manual(rgb, counts, comp=(0, 0, 1), greys=(False, None))
    assert (off.new[grey] == rgb[grey]).all() and off.sets[1] == (int(grey.sum()),) * 2
    assert (off.new[~grey] == r.new[~grey]).all()
    off = manual(rgb, counts, comp=(0, 0, 1), colours=(False, None))
    assert (off.new[~grey] == rgb[~grey]).all() and (off.new[grey] == r.new[grey]).all()
    typed = manual(rgb, counts, colours=(True, 1), greys=(True, 2))
    assert [k for _, k in typed.sets] == [1, 2] and len(np.unique(typed.new[grey], axis=0)) == 2
    zero = manual(rgb, counts, limit=0)
    assert not zero.grey[warm] and zero.grey[noise].all() and zero.grey.sum() == grey.sum() - 1
    rgbs = manual(rgb, counts, 'RGB', comp=(1, 1, 1))
    assert np.allclose(rgbs.pts[~grey], 0.5)  # to the midpoints
    assert np.allclose(rgbs.pts[grey], rgb[grey] / 255) and rgbs.sets[0][1] == 1 and rgbs.sets[1][1] == 3


def test_saturation_and_value_rest_at_their_targets():
    """HSV: saturation and value compress towards the targets set (also below 100 %); greys do not move."""
    rgb, counts, _, _ = split_set()
    grey = ref_grey(rgb, 0.15)
    hsv = np.array([colorsys.rgb_to_hsv(*(c / 255)) for c in rgb])
    for t in (0.0, 0.3, 1.0):
        r = manual(rgb, counts, comp=(0, 1, 0), targets=(None, t, 0.5))
        radius = np.hypot(r.pts[:, 0], r.pts[:, 1])
        assert np.allclose(radius[~grey], t) and np.allclose(r.pts[:, 2], hsv[:, 2])
        assert np.allclose(radius[grey & (rgb.min(1) > 20)], hsv[grey & (rgb.min(1) > 20), 1])
    r = manual(rgb, counts, comp=(0, 0.5, 0), targets=(None, 1.0, 0.5))
    radius = np.hypot(r.pts[:, 0], r.pts[:, 1])
    assert np.allclose(radius[~grey], hsv[~grey, 1] + 0.5 * (1 - hsv[~grey, 1]), atol=1e-6)
    for t in (0.2, 0.8):
        r = manual(rgb, counts, comp=(0, 0, 1), targets=(None, 0, t))
        assert np.allclose(r.pts[~grey, 2], t) and np.allclose(r.pts[grey, 2], hsv[grey, 2])
    r = manual(rgb, counts, comp=(0, 0, 0.5), targets=(None, 0, 0.8))
    assert np.allclose(r.pts[~grey, 2], hsv[~grey, 2] + 0.5 * (0.8 - hsv[~grey, 2]))


def test_clean_up_absorbs_by_usage_without_chaining():
    # a gradient in steps of 2/255 with a distance of 5/255: single linkage would make it one colour
    rgb = np.array([(100 + 2 * i, 50, 50) for i in range(20)], np.uint8)
    counts = np.ones(20)
    counts[0] = 100
    lab, k = group.clean_up(rgb, counts, 5 / 255)
    assert k > 3
    assert (lab[:3] == lab[0]).all() and lab[3] != lab[0]  # the leader takes 0, 2, 4 bytes away; 6 is beyond
    # the result is an existing colour, the one nearest the group's usage-weighted mean
    rgb = np.array([(10, 10, 10), (12, 10, 10), (14, 10, 10)], np.uint8)
    counts = np.array([1.0, 1.0, 10.0])
    lab, k = group.clean_up(rgb, counts, 5 / 255)
    assert k == 1 and (rgb[group.pick(rgb, counts, lab, k)] == (14, 10, 10)).all()


def test_pick_is_the_existing_colour_nearest_the_weighted_mean():
    rgb = np.array([(0, 0, 0), (100, 0, 0), (110, 0, 0), (255, 0, 0)], np.uint8)
    counts = np.array([5.0, 1.0, 1.0, 5.0])
    lab = np.zeros(4, int)
    assert group.pick(rgb, counts, lab, 1).tolist() in ([2], [1])  # mean 127.5: 110 is nearest
    assert group.pick(rgb, counts, lab, 1).tolist() == [2]


# --- operators ------------------------------------------------------------------------------------------------------

def plate(name, rgba, location=(0, 0, 0)):
    """A row of quads (4 corners each) with these per-face RGBA colours on "Color"."""
    n = len(rgba)
    me = bpy.data.meshes.new(name)
    me.from_pydata([(x, y, 0) for x in range(n + 1) for y in (0, 1)], [],
                   [(2 * i, 2 * i + 2, 2 * i + 3, 2 * i + 1) for i in range(n)])
    a = me.color_attributes.new("Color", 'BYTE_COLOR', 'CORNER')
    a.data.foreach_set("color_srgb", (np.repeat(np.asarray(rgba), 4, 0) / 255).astype(np.float32).ravel())
    me.color_attributes.active_color = a
    ob = bpy.data.objects.new(name, me)
    ob.location = location
    bpy.context.scene.collection.objects.link(ob)
    return ob


def shades(base, n, alpha=255, seed=0):
    """n shades (value 0.35-1) of one RGB colour, as RGBA rows."""
    v = np.random.default_rng(seed).uniform(0.35, 1.0, n)
    return np.c_[u8(np.outer(v, np.array(base) / 255)), np.full(n, alpha)]


def fresh():
    vx.reset_file()
    bpy.context.scene.vertx_reduce.space = 'HSV'


def colours(ob):
    return vx.read_u8(ob, "Color")


def test_flatten_in_object_mode_whole_meshes_together_alpha_kept():
    fresh()
    a = plate("A", np.r_[shades((220, 40, 40), 30, alpha=17), shades((40, 60, 220), 30, alpha=99, seed=1)])
    b = plate("B", shades((220, 40, 40), 20, alpha=200, seed=2), location=(0, 3, 0))
    c = plate("C", shades((40, 200, 60), 10, seed=3), location=(0, 6, 0))  # not selected
    vx.activate(a)
    b.select_set(True)
    before = {o.name: colours(o) for o in (a, b, c)}
    assert bpy.ops.vertx_artist.reduce_flatten() == {'FINISHED'}
    after = {o.name: colours(o) for o in (a, b, c)}
    assert (after["C"] == before["C"]).all()
    for n in ("A", "B"):
        assert (after[n][:, 3] == before[n][:, 3]).all()  # alpha left alone
    reds = np.r_[after["A"][:120], after["B"]][:, :3]
    assert len(np.unique(reds, axis=0)) == 1  # one red over both meshes
    assert len(np.unique(after["A"][120:, :3], axis=0)) == 1
    red = reds[0]
    old_reds = np.r_[before["A"][:120:4, :3], before["B"][::4, :3]]
    assert (old_reds == red).all(1).any()  # an existing colour, not a mean


def test_edit_mode_acts_on_the_selection():
    fresh()
    ob = plate("A", np.r_[shades((220, 40, 40), 40), shades((40, 60, 220), 40, seed=1)])
    vx.activate(ob)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bm = bmesh.from_edit_mesh(ob.data)
    for f in bm.faces:
        f.select = f.index % 2 == 0
    bmesh.update_edit_mesh(ob.data)
    sel = np.repeat(np.arange(80) % 2 == 0, 4)
    before = colours(ob)
    table.mark_selection()
    assert bpy.ops.vertx_artist.reduce_auto(count=2) == {'FINISHED'}
    after = colours(ob)
    assert (after[~sel] == before[~sel]).all()
    assert len(np.unique(after[sel, :3], axis=0)) == 2
    bpy.ops.object.mode_set(mode='OBJECT')


def test_channel_tags_write_their_channels_only():
    fresh()
    rgba = np.r_[shades((200, 90, 30), 20, alpha=40), shades((30, 90, 200), 20, alpha=210, seed=4)]
    ob = plate("T", rgba)
    channels.put(ob.data, "Color", tag='R')
    vx.activate(ob)
    before = colours(ob)
    assert bpy.ops.vertx_artist.reduce_auto(count=1) == {'FINISHED'}
    after = colours(ob)
    assert (after[:, 1:] == before[:, 1:]).all()  # G, B and alpha untouched
    assert len(np.unique(after[:, 0])) == 1 and after[0, 0] in before[:, 0]
    channels.put(ob.data, "Color", tag='RGBA', view=True)  # alpha shown as grey: alpha alone is written
    before = colours(ob)
    assert bpy.ops.vertx_artist.reduce_auto(count=1) == {'FINISHED'}
    after = colours(ob)
    assert (after[:, :3] == before[:, :3]).all() and len(np.unique(after[:, 3])) == 1


def test_clean_up_and_manual_steps():
    fresh()
    base = np.array([(200, 40, 40, 255), (40, 60, 220, 255)])
    rng = np.random.default_rng(2)
    rgba = np.repeat(base, 30, 0)
    rgba[:, :3] = np.clip(rgba[:, :3] + rng.integers(-2, 3, (60, 3)), 0, 255)
    ob = plate("N", rgba)
    vx.activate(ob)
    assert bpy.ops.vertx_artist.reduce_clean_up(distance=0.03) == {'FINISHED'}
    assert len(np.unique(colours(ob)[:, :3], axis=0)) == 2
    # Manual: Apply needs a slider moved; part of the way it leaves a narrow band around the midpoint
    ob2 = plate("S", np.r_[shades((220, 40, 40), 30), shades((40, 60, 220), 30, seed=1)], location=(0, 3, 0))
    vx.activate(ob2)
    s = bpy.context.scene.vertx_reduce
    assert not bpy.ops.vertx_artist.reduce_apply.poll()
    before = colours(ob2)
    s.value, s.value_mid = 80, 50
    assert bpy.ops.vertx_artist.reduce_apply() == {'FINISHED'}
    v0, v1 = (c[:, :3].max(1) / 255 for c in (before, colours(ob2)))
    assert np.allclose(v1, 0.5 + 0.2 * (v0 - 0.5), atol=1 / 255) and np.ptp(v1) > 0.02
    s.value = 100
    assert bpy.ops.vertx_artist.reduce_apply() == {'FINISHED'}
    after = colours(ob2)
    vs = after[:, :3].max(1)
    assert np.ptp(vs) <= 1 and abs(int(vs[0]) - 128) <= 1  # one value for all: the target, 50 %
    hue = lambda c: colorsys.rgb_to_hsv(*(c / 255))[0]
    assert all(abs(hue(x[:3]) - hue(y[:3])) < 0.02 for x, y in zip(before[::4], after[::4]))  # hues kept
    s.value_mid = 20
    assert bpy.ops.vertx_artist.reduce_apply() == {'FINISHED'}
    assert abs(int(colours(ob2)[:, :3].max(1).max()) - 51) <= 1
    s.value = 0
    s.color_auto, s.color_count = False, 1
    assert bpy.ops.vertx_artist.reduce_cluster() == {'FINISHED'}
    assert len(np.unique(colours(ob2)[:, :3], axis=0)) == 1
    s.color_auto = True


def test_greyed_buttons_say_why():
    """Calling a greyed operator raises its poll message, the text its tooltip shows."""
    fresh()
    ob = plate("N", shades((220, 40, 40), 30))
    vx.activate(ob)
    ops = bpy.ops.vertx_artist

    def why(op):
        assert not op.poll()
        try:
            op()
        except RuntimeError as e:
            return str(e)

    assert "Move a slider" in why(ops.reduce_apply) and "Show Color Space" in why(ops.color_space_view)
    bpy.ops.object.mode_set(mode='EDIT')
    assert "Object Mode only" in why(ops.reduce_preview)
    bpy.ops.object.mode_set(mode='OBJECT')
    ob.select_set(False)
    assert "Select an object" in why(ops.reduce_preview) and "Select an object" in why(ops.reduce_cluster)


def test_presets_hold_the_number_they_found():
    """Flatten and Auto: the redo panel's Colors holds the number found, not 0; 0 finds it again."""
    fresh()
    ob = plate("N", np.r_[shades((220, 40, 40), 30), shades((40, 60, 220), 30, seed=1)])
    vx.activate(ob)
    start = colours(ob)
    keys, counts = model.source(table.get())
    for op, comp, greys in (("reduce_flatten", (0, 0, 1), True), ("reduce_auto", (0, 0, 0), False)):
        k = model.grouped(keys, counts, 'HSV', comp, None, greys)[1]
        cls = getattr(vx.mod("reduce.ops"), "VERTX_OT_" + op)
        fake = type("Op", (), dict(count=0, comp=comp, greys=greys))()
        new = cls.plan(fake, bpy.context, keys, counts)
        assert fake.count == k > 0
        assert (cls.plan(fake, bpy.context, keys, counts) == new).all()  # (the number, typed: the same result)
    assert (colours(ob) == start).all()


def test_hue_midpoint_is_the_most_used_hue_until_set():
    fresh()
    ob = plate("N", np.r_[shades((40, 60, 220), 60), shades((220, 40, 40), 10, seed=1)])
    vx.activate(ob)
    s = bpy.context.scene.vertx_reduce
    model.summary(table.get(), s)
    assert abs(np.degrees(s.hue_mid) - 233) < 6 and s.targets()[0] is None
    s.hue_mid = np.radians(120)
    assert abs(np.degrees(s.hue_mid) - 120) < 1e-3 and abs(s.targets()[0] - 1 / 3) < 1e-6
    s.hue = 100
    assert bpy.ops.vertx_artist.reduce_apply() == {'FINISHED'}
    assert all(abs(colorsys.rgb_to_hsv(*(c / 255))[0] - 1 / 3) < 0.02 for c in colours(ob)[:, :3])
    s.hue, s.hue_mid = 0, -1  # (Reset to Default Value)
    model.summary(table.get(), s)
    assert s.targets()[0] is None


def test_cluster_and_apply_leave_the_greys_to_their_own_row():
    """Cluster groups greys by value apart from the colours, each set with its own tick and count; Apply flattens
    the colours alone."""
    fresh()
    greys = np.c_[np.repeat([[30], [128], [230]], 10, 0).repeat(3, 1) + np.tile([[0], [1], [2], [3], [4]], (6, 3)),
                  np.full(30, 255)]
    rgba = np.r_[shades((220, 40, 40), 30), shades((40, 60, 220), 30, seed=1), greys]
    ob = plate("A", rgba)
    vx.activate(ob)
    s = bpy.context.scene.vertx_reduce
    s.value = 100
    assert bpy.ops.vertx_artist.reduce_apply() == {'FINISHED'}
    after = colours(ob)
    assert (after[240:, :3] == np.repeat(greys[:, :3], 4, 0)).all()
    assert np.ptp(after[:240, :3].max(1)) <= 1
    bpy.ops.ed.undo_push(message="apply")
    s.value = 0
    assert bpy.ops.vertx_artist.reduce_cluster() == {'FINISHED'}
    got = colours(ob)
    assert len(np.unique(got[240:, :3], axis=0)) == 3 and len(np.unique(got[:240, :3], axis=0)) >= 2
    assert not set(map(tuple, got[240:, :3])) & set(map(tuple, got[:240, :3]))
    s.greys = False
    s.color_auto, s.color_count = False, 1
    before = colours(ob)
    assert bpy.ops.vertx_artist.reduce_cluster() == {'FINISHED'}
    got = colours(ob)
    assert (got[240:] == before[240:]).all() and len(np.unique(got[:240, :3], axis=0)) == 1


# --- the Color Space view -------------------------------------------------------------------------------------------

def dots():
    me = view.mesh()
    return None if me is None else (np.array(me["vx_keys"]), np.array(me["vx_counts"]))


def test_color_space_collection_follow_and_scope():
    fresh()
    ob = plate("A", np.r_[shades((220, 40, 40), 30), shades((40, 60, 220), 30, seed=1)])
    vx.activate(ob)
    assert bpy.ops.vertx_artist.color_space() == {'FINISHED'}
    coll = view.find()
    assert coll is not None and coll.hide_select and coll.hide_render
    lc = next(x for x in bpy.context.view_layer.layer_collection.children if x.collection == coll)
    assert lc.hide_viewport  # eye closed
    keys, counts = dots()
    rgb = colours(ob)[:, :3].astype(np.int64)
    ref, ref_counts = np.unique(rgb[:, 0] | rgb[:, 1] << 8 | rgb[:, 2] << 16, return_counts=True)
    assert (keys == ref).all() and (counts == ref_counts).all()
    me = view.mesh()
    # the dots: a triangle of size zero each; the colours: a double pyramid each; the groups: no rings (Edit Mode only)
    assert len(me.polygons) == len(keys)
    assert len(view.marks().polygons) == 8 * view.MARKS + 6 * len(tube_ends())
    co = np.array([v.co for v in me.vertices]).reshape(-1, 3, 3)
    assert np.ptp(co, 1).max() == 0 and [len(p.vertices) for p in me.polygons] == [3] * len(keys)
    cm = view.cores_object().data
    assert len(cm.polygons) == 8 * len(keys)
    dot_ob = coll.objects[0]
    assert dot_ob.hide_select and dot_ob.hide_render
    # never in scope, also when selected by a script
    dot_ob.select_set(True)
    assert ob.data.session_uid in table.objects() and me.session_uid not in table.objects()
    # a slider moves the dots in place
    co = lambda: np.array([v.co[2] for v in me.vertices])
    z0 = co()
    bpy.context.scene.vertx_reduce.value = 100
    z1 = co()
    assert np.ptp(z1) < 1e-5 < np.ptp(z0)
    # follows a write
    assert bpy.ops.vertx_artist.reduce_auto(count=2) == {'FINISHED'}
    table.get()
    assert len(dots()[0]) == 2
    # nothing selected: keeps the last colours
    vx.activate(ob)
    ob.select_set(False)
    table.get()
    assert len(dots()[0]) == 2
    # off: collection, object and mesh gone
    name = me.name
    assert bpy.ops.vertx_artist.color_space() == {'FINISHED'}
    assert view.find() is None and name not in bpy.data.meshes and "Color Space" not in bpy.data.objects
    bpy.context.scene.vertx_reduce.value = 0


def test_color_space_sits_far_below_and_clears_leftovers():
    """The objects sit far below the scene (objects right in the Scene Collection fall outside the isolated view);
    the colours and the groups are drawn in front. A Color Space whose collection was deleted in the Outliner leaves its objects
    in the Scene Collection: showing it again removes them."""
    fresh()
    ob = plate("A", np.r_[shades((220, 40, 40), 30), shades((40, 60, 220), 30, seed=1)])
    vx.activate(ob)
    bpy.ops.vertx_artist.color_space()
    coll = view.find()
    objs = list(coll.objects)
    assert len(objs) == 3 and all(tuple(o.location) == view.OFFSET for o in objs)
    groups = next(o for o in objs if o.data == view.marks())
    assert not groups.show_in_front and groups.hide_select and groups.hide_render and view.cores_object().show_in_front
    for o in objs:  # what the Outliner's delete does: the objects move up to the Scene Collection
        bpy.context.scene.collection.objects.link(o)
    bpy.data.collections.remove(coll)
    assert not view.shown()
    bpy.ops.vertx_artist.color_space()
    assert len([o for o in bpy.data.objects if o.name.startswith("Color Space")]) == 3
    assert all(o.users_collection[0] == view.find() for o in bpy.data.objects if o.name.startswith("Color Space"))
    bpy.ops.vertx_artist.color_space()
    assert not [o for o in bpy.data.objects if o.name.startswith("Color Space")] and not bpy.data.meshes.get(
        "Color Space")


def test_color_space_follows_the_edit_mode_selection():
    fresh()
    ob = plate("A", np.r_[shades((220, 40, 40), 30), shades((40, 60, 220), 30, seed=1)])
    vx.activate(ob)
    bpy.context.scene.view_layers.new("Second")
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.vertx_artist.color_space()
    assert all(lc.hide_viewport for vl in bpy.context.scene.view_layers for lc in vl.layer_collection.children
               if lc.collection == view.find())  # eye closed in every view layer
    everything = len(dots()[0])
    bm = bmesh.from_edit_mesh(ob.data)
    for f in bm.faces:
        f.select = f.index < 10
    bmesh.update_edit_mesh(ob.data)
    table.mark_selection()
    table.get()
    rgb = colours(ob)[:40, :3].astype(np.int64)
    assert dots()[0].tolist() == np.unique(rgb[:, 0] | rgb[:, 1] << 8 | rgb[:, 2] << 16).tolist() and everything > 10
    bpy.ops.mesh.select_all(action='DESELECT')
    table.mark_selection()
    table.get()
    assert len(dots()[0]) == everything  # nothing selected: every colour of the mesh
    bpy.ops.object.mode_set(mode='OBJECT')


def hull_contains(poly, pts, tol=1e-3):
    """2D points inside (or on) the convex hull of `poly` (monotone chain). `tol`: the rim is a 48-gon inscribed in
    its circle, a dot on the circle between two corners lies up to 0.002 outside it."""
    p = sorted(map(tuple, np.round(poly, 9)))
    cross = lambda o, a, b: (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo, hi = [], []
    for q in p:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], q) <= 0:
            lo.pop()
        lo.append(q)
    for q in reversed(p):
        while len(hi) >= 2 and cross(hi[-2], hi[-1], q) <= 0:
            hi.pop()
        hi.append(q)
    h = np.array(lo[:-1] + hi[:-1])
    if len(h) < 3:  # a segment or a point: every point on it
        a, b = h[0], h[-1]
        d = b - a
        t = np.clip(((pts - a) @ d) / max(d @ d, 1e-12), 0, 1)
        return np.linalg.norm(a + t[:, None] * d - pts, axis=1) <= 1e-4
    e = np.roll(h, -1, 0) - h
    c = e[:, 0] * (pts[:, None, 1] - h[:, 1]) - e[:, 1] * (pts[:, None, 0] - h[:, 0])
    return (c >= -tol).all(1)


def layout():
    """(dot centres, dot radii, mark centres, mark radii, mark vertex colours, outline points of the space) of the shown
    Color Space, read from its meshes (a dot's radius: its colour's double pyramid)."""
    me, gm = view.mesh(), view.marks()
    n = len(me["vx_keys"])
    co = np.array([v.co for v in view.cores_object().data.vertices])[:6 * n].reshape(n, 6, 3)
    assert np.allclose(co.mean(1), np.array([v.co for v in me.vertices]).reshape(n, 3, 3)[:, 0], atol=1e-6)
    gco = np.array([v.co for v in gm.vertices])
    marks = gco[:6 * view.MARKS].reshape(-1, 6, 3)
    used = np.ptp(marks, 1).max(1) > 0
    col = np.empty(len(gm.color_attributes["Color"].data) * 4, np.float32)
    gm.color_attributes["Color"].data.foreach_get("color", col)
    return (co.mean(1), np.ptp(co[:, :, 0], 1) / 2, marks[used].mean(1), np.ptp(marks[used][:, :, 0], 1) / 2,
            col.reshape(-1, 4)[:6 * view.MARKS].reshape(-1, 6, 4)[used, :, :3], outline_points(frame=True))


def tube_ends():
    """(edges, 2, 3): the ends of the groups' tubes (the lines, the grey limit's outline, the space's outline), each
    the middle of the tube's three vertices there."""
    rings = len(dots()[0]) if view.mesh().is_editmode else 0
    gco = np.array([v.co for v in view.marks().vertices])[6 * (view.MARKS + rings):]
    return gco.reshape(-1, 2, 3, 3).mean(2)


def outline_points(frame=False):
    """The points of the grey limit's outline (`frame`: the space's), in the order of view._limit (view._frame), put
    back from the ends of their tubes."""
    space = bpy.context.scene.vertx_reduce.space
    (lp, le), (fp, fe) = view._limit(space, 0), view._frame(space)
    ends = tube_ends()[view.MARKS:]
    pts, edges, ends = (fp, fe, ends[len(le):]) if frame else (lp, le, ends[:len(le)])
    out = np.zeros((len(pts), 3))
    out[edges[:, 0]], out[edges[:, 1]] = ends[:, 0], ends[:, 1]
    return out


def limit_outline():
    """The grey limit's outline points."""
    return outline_points()


def dot_rgb():
    k = np.array(view.mesh()["vx_keys"])
    return np.stack([k & 255, k >> 8 & 255, k >> 16 & 255], 1).astype(np.uint8)


def test_outline_compresses_with_the_dots():
    """The cube's or cylinder's outline moves with the sliders as the colours' dots do, and every such dot stays
    within it: RGB per axis towards the mean; HSV value brings the rims together, saturation shrinks them to the axis,
    hue closes them like a fan (the axis follows value alone). Greys do not move."""
    fresh()
    rng = np.random.default_rng(5)
    rgba = np.r_[shades((220, 40, 40), 40), shades((40, 160, 60), 40, seed=1), shades((60, 60, 230), 40, seed=2),
                 np.c_[u8(rng.uniform(0, 1, (60, 3))), np.full(60, 255)], np.c_[u8(np.full((20, 3), 0.6)) +
                                                                           np.arange(20)[:, None].astype(np.uint8),
                                                                           np.full(20, 255)]]
    ob = plate("A", rgba)
    vx.activate(ob)
    bpy.ops.vertx_artist.color_space()
    s = bpy.context.scene.vertx_reduce
    grey = ref_grey(dot_rgb(), 0.15)
    assert grey.sum() >= 20
    still = layout()[0][grey]
    for space, sliders in (('RGB', [{}, dict(red=100), dict(red=40, green=70, blue=100)]),
                           ('HSV', [{}, dict(value=50), dict(value=100), dict(saturation=100), dict(hue=100),
                                    dict(hue=60, saturation=30, value=80), dict(hue=90)])):
        s.space = space
        for d in sliders:
            for a in s.axes():
                setattr(s, a, d.get(a, 0))
            dots, _, _, _, _, frame = layout()
            if space == 'HSV':
                assert np.allclose(dots[grey], still, atol=1e-5)
            dots = dots[~grey]
            if space == 'RGB':
                lo, hi = frame.min(0), frame.max(0)
                assert (dots >= lo - 1e-5).all() and (dots <= hi + 1e-5).all(), d
                for i, a in enumerate(("red", "green", "blue")):
                    if d.get(a) == 100:  # flat: the cube too, at the dots
                        assert np.ptp(frame[:, i]) < 1e-5 and abs(frame[0, i] - dots[0, i]) < 1e-5
                if not d:
                    assert np.allclose(lo, -1) and np.allclose(hi, 1)
                continue
            rims, axis, mouth = frame[:-6].reshape(4, -1, 3), frame[-6:-4], frame[-4:]
            rims, hole = rims[:2], rims[2:]
            assert np.allclose(hole[:, :, :2], 0, atol=1e-5)  # (saturation's midpoint at 0: no hole)
            assert np.allclose(axis[:, :2], 0)  # the axis follows value alone
            assert np.allclose(rims[0, :, 2], axis[0, 2]) and np.allclose(rims[1, :, 2], axis[1, 2])
            assert (dots[:, 2] >= axis[0, 2] - 1e-5).all() and (dots[:, 2] <= axis[1, 2] + 1e-5).all(), d
            assert hull_contains(np.r_[rims[0, :, :2], [(0, 0)]], dots[:, :2]).all(), d
            if d.get("value") == 100:
                assert abs(axis[0, 2] - axis[1, 2]) < 1e-5 and np.allclose(dots[:, 2], axis[0, 2], atol=1e-5)
                assert abs(axis[0, 2]) < 1e-5  # the default target: half way up
            if d.get("value") == 50:
                assert abs(axis[1, 2] - axis[0, 2] - 1.0) < 1e-5  # half the height (the space is 2 units high)
            if d.get("saturation") == 100:  # dots and rims all on the axis
                assert np.allclose(rims[:, :, :2], 0, atol=1e-5) and np.allclose(dots[:, :2], 0, atol=1e-5)
            if d.get("hue") == 100:  # each rim one point, every dot on the segment from the axis to it
                assert np.ptp(rims[0, :, :2], 0).max() < 1e-5
            if d.get("hue"):  # open: the mouth's edges run to the axis
                assert np.allclose(mouth[:, :2], 0, atol=1e-5)
            else:
                assert np.allclose(mouth[:2], rims[0, [0, -1]], atol=1e-5)
            if not d:
                assert np.allclose(np.linalg.norm(rims[0, :, :2], axis=1), 1) and np.allclose(axis[:, 2], (-1, 1))
    bpy.ops.vertx_artist.color_space()
    s.space = 'HSV'


def test_separate_greys_off_treats_greys_as_colours():
    """Off: pure greys too are compressed, written by Apply and clustered with the colours; no limit is drawn."""
    fresh()
    rgba = np.r_[shades((200, 40, 40), 40), shades((200, 200, 200), 40, seed=1)]
    ob = plate("A", rgba)
    vx.activate(ob)
    bpy.ops.vertx_artist.color_space()
    s = bpy.context.scene.vertx_reduce
    s.grey_limit, s.value, s.value_mid = 0, 100, 50
    (colours_, _), (greys_, _) = model.summary(table.get(), s)
    assert colours_ > 0 and greys_ > 0
    s.separate_greys = False
    (all_, after), (none, none_after) = model.summary(table.get(), s)
    assert all_ == colours_ + greys_ and after >= 1 and none == none_after == 0
    assert np.allclose(limit_outline(), 0)
    assert np.ptp(layout()[0][:, 2]) < 1e-5  # every dot at the target value, greys too
    assert bpy.ops.vertx_artist.reduce_apply() == {'FINISHED'}
    assert np.ptp(colours(ob)[:, :3].max(1)) <= 1  # one brightness, greys included
    bpy.ops.vertx_artist.color_space()
    for a in ("separate_greys", "grey_limit", "value", "value_mid"):
        s.property_unset(a)


def test_saturation_band_is_a_hollow_cylinder():
    """Saturation part of the way to a midpoint above 0: the colours lie in a ring, and the outline has an inner wall
    there; at 100 % both walls are one, the axis stays in the middle."""
    fresh()
    ob = plate("A", np.r_[shades((220, 40, 40), 30), shades((130, 160, 120), 30, seed=1), shades((60, 60, 230), 30, seed=2)])
    vx.activate(ob)
    bpy.ops.vertx_artist.color_space()
    s = bpy.context.scene.vertx_reduce
    for c, m in ((50, 60), (80, 100), (100, 60), (50, 0), (0, 60)):
        s.saturation, s.saturation_mid = c, m
        dots, frame = layout()[0], layout()[5]
        radius = np.hypot(frame[:-6, 0], frame[:-6, 1]).reshape(4, -1)
        lo, hi = c * m / 1e4, 1 - c / 100 * (1 - m / 100)
        assert np.allclose(radius[:2], hi, atol=1e-5) and np.allclose(radius[2:], lo, atol=1e-5), (c, m)
        r = np.hypot(dots[:, 0], dots[:, 1])
        assert (r >= lo - 1e-5).all() and (r <= hi + 1e-5).all()
        assert np.allclose(frame[-6:-4, :2], 0, atol=1e-5)
    bpy.ops.vertx_artist.color_space()
    for a in ("saturation", "saturation_mid"):
        s.property_unset(a)


def test_grey_limit_outline():
    """The grey limit drawn as a thin inner outline, never compressed: in HSV a cylinder of the limit's radius over
    the full height, in RGB the cone of that saturation from black to the six points on the faces around white."""
    fresh()
    ob = plate("A", np.r_[shades((220, 40, 40), 30), shades((40, 60, 220), 30, seed=1)])
    vx.activate(ob)
    bpy.ops.vertx_artist.color_space()
    s = bpy.context.scene.vertx_reduce
    for limit in (15, 40, 0):
        s.grey_limit = limit
        for d in ({}, dict(value=100, saturation=100, hue=50)):
            for a in s.axes():
                setattr(s, a, d.get(a, 0))
            o = limit_outline()
            assert np.allclose(np.hypot(o[:, 0], o[:, 1]), limit / 100, atol=1e-5)
            assert np.isclose(o[:, 2].min(), -1) and np.isclose(o[:, 2].max(), 1)
    s.space = 'RGB'
    t = 0.4
    s.grey_limit = 40
    s.red = 100
    o = {tuple(round(float(x), 4) for x in p) for p in limit_outline()}
    a, b = 1.0, round(1 - 2 * t, 4)  # (the cube is 2 units wide: 1 - t -> 1 - 2 t)
    want = {(-1.0, -1.0, -1.0), (a, b, b), (a, a, b), (b, a, b), (b, a, a), (b, b, a), (a, b, a)}
    assert o == want, o
    s.red = 0
    s.space = 'HSV'
    s.grey_limit = 15
    bpy.ops.vertx_artist.color_space()


def test_markers_toggle_hides_the_group_colours_only():
    fresh()
    ob = plate("A", np.r_[shades((220, 40, 40), 30), shades((40, 60, 220), 30, seed=1)])
    vx.activate(ob)
    bpy.ops.vertx_artist.color_space()
    s = bpy.context.scene.vertx_reduce
    lines = lambda: tube_ends()[:view.MARKS].reshape(-1, 3)
    marks, frame = len(layout()[2]), layout()[5]
    assert marks >= 2 and np.ptp(lines(), 0).max() > 0
    s.show_groups = False
    assert len(layout()[2]) == 0 and np.ptp(lines(), 0).max() == 0 and np.allclose(layout()[5], frame)
    s.value = 100  # still hidden after a tick
    assert len(layout()[2]) == 0
    s.value = 0
    s.show_groups = True
    assert len(layout()[2]) == marks
    bpy.ops.vertx_artist.color_space()


def test_group_marks_are_small_and_plain():
    """Colours are tiny dots; a group's mark is a small one in its plain colour, at that colour's dot."""
    fresh()
    ob = plate("A", np.r_[shades((240, 230, 200), 30), shades((40, 30, 60), 30, seed=1),
                          shades((200, 60, 40), 30, seed=2)])
    vx.activate(ob)
    bpy.ops.vertx_artist.color_space()
    s = bpy.context.scene.vertx_reduce
    s.color_auto, s.color_count = False, 3
    dots, r, mc, mr, faces, _ = layout()
    assert len(mc) == 3
    for c, rad, f in zip(mc, mr, faces):
        i = np.argmin(np.linalg.norm(dots - c, axis=1))
        assert np.linalg.norm(dots[i] - c) < 1e-5 and r.max() < rad <= 0.075 + 1e-6 and r.max() <= 0.0375 + 1e-6
        assert np.allclose(f, f[0])
    s.color_auto = True
    bpy.ops.vertx_artist.color_space()


def test_undo_brings_colours_and_dots_back():
    fresh()
    ob = plate("A", np.r_[shades((220, 40, 40), 30), shades((40, 60, 220), 30, seed=1)])
    vx.activate(ob)
    bpy.ops.vertx_artist.color_space()
    bpy.ops.ed.undo_push(message="shown")
    before, keys = colours(ob), dots()[0]
    bpy.ops.vertx_artist.reduce_flatten()
    table.get()
    assert len(dots()[0]) == 2
    bpy.ops.ed.undo_push(message="flatten")
    bpy.ops.ed.undo()
    table.get()
    assert (colours(bpy.data.objects["A"]) == before).all() and (dots()[0] == keys).all()


def test_color_space_survives_save_and_reload_and_stays_in_its_scene():
    fresh()
    ob = plate("A", np.r_[shades((220, 40, 40), 30), shades((40, 60, 220), 30, seed=1)])
    vx.activate(ob)
    bpy.ops.vertx_artist.color_space()
    keys = dots()[0]
    path = os.path.join(tempfile.mkdtemp(), "space.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    assert view.find() is not None and (dots()[0] == keys).all()
    me = view.mesh()
    z0 = np.array([v.co[2] for v in me.vertices])
    bpy.context.scene.vertx_reduce.value = 100  # the slider works on the reloaded dots
    z1 = np.array([v.co[2] for v in me.vertices])
    assert not np.allclose(z0, z1)
    # another scene: no Color Space there; its own when asked
    main = bpy.context.scene
    other = bpy.data.scenes.new("Other")
    with bpy.context.temp_override(scene=other):
        assert bpy.context.scene == other and view.find() is None
        bpy.ops.vertx_artist.color_space()
        assert view.find() is not None and view.find() != view.find(main)
        assert all(lc.hide_viewport for vl in other.view_layers for lc in vl.layer_collection.children)
    assert view.find(main) is not None


# --- the Preview ---------------------------------------------------------------------------------------------------

def leftovers():
    """What the Preview leaves in the file: (objects with its modifier, node groups, lookup meshes and objects)."""
    return ([o.name for o in bpy.data.objects if preview.modifier(o) is not None],
            [g.name for g in bpy.data.node_groups],
            [m.name for m in bpy.data.meshes if preview.NEW in m.attributes] +
            [o.name for o in bpy.data.objects if o.type == 'MESH' and preview.NEW in o.data.attributes])


def four_plates():
    """A and B (RGBA, alpha per face), C (tagged R), D (tagged A: shown as a grey), E (not selected); A to D
    selected."""
    fresh()
    a = plate("A", np.r_[shades((220, 40, 40), 30, alpha=17), shades((40, 60, 220), 30, alpha=99, seed=1)])
    b = plate("B", np.r_[shades((220, 40, 40), 20, alpha=200, seed=2), shades((240, 220, 60), 20, seed=5)],
              location=(0, 3, 0))
    c = plate("C", np.c_[u8(np.random.default_rng(3).uniform(0, 1, (30, 3))), np.full(30, 77)], location=(0, 6, 0))
    d = plate("D", shades((90, 200, 90), 20, alpha=130, seed=4), location=(0, 9, 0))
    e = plate("E", shades((40, 200, 60), 10, seed=6), location=(0, 12, 0))
    channels.put(c.data, "Color", tag='R')
    channels.put(d.data, "Color", tag='A')
    vx.activate(a)
    for o in (b, c, d):
        o.select_set(True)
    return a, b, c, d, e


def test_preview_shows_what_cluster_then_writes():
    """With the Preview on, every selected mesh shows (evaluated) exactly what Cluster then stores, for several
    settings; the stored colours stay until then. Alpha and the channels a tag leaves out show as stored; a layer
    shown as a grey (D) is not previewed; an unselected mesh has no modifier. Cluster turns the Preview off and nothing
    of it is left."""
    for space, d in (('HSV', {}), ('HSV', dict(value=100)), ('HSV', dict(hue=70, saturation=40)),
                     ('RGB', dict(red=50, blue=100)), ('HSV', dict(color_auto=False, color_count=3, grey_limit=30))):
        a, b, c, dd, e = four_plates()
        s = bpy.context.scene.vertx_reduce
        stored = {o.name: colours(o) for o in (a, b, c, dd, e)}
        assert bpy.ops.vertx_artist.reduce_preview() == {'FINISHED'} and preview.shown()
        s.space = space
        for k, v in d.items():
            setattr(s, k, v)
        assert [o.name for o in bpy.data.objects if preview.modifier(o)] == ["A", "B", "C"]
        assert all(o.modifiers[0] == preview.modifier(o) and not preview.modifier(o).show_render
                   and not preview.modifier(o).show_in_editmode for o in (a, b, c))
        shown = {o.name: vx.evaluated(o, "Color") for o in (a, b, c)}
        assert all((colours(o) == stored[o.name]).all() for o in (a, b, c, dd, e))
        assert not (shown["A"] == stored["A"]).all()
        assert bpy.ops.vertx_artist.reduce_cluster() == {'FINISHED'}
        for o in (a, b, c):
            assert (colours(o) == shown[o.name]).all(), (space, d, o.name)
        assert (shown["A"][:, 3] == stored["A"][:, 3]).all() and (shown["C"][:, 1:] == stored["C"][:, 1:]).all()
        assert not preview.shown() and leftovers() == ([], [], []), leftovers()


def test_preview_of_apply_shows_what_apply_then_writes():
    """Apply's preview: the stored colours while no slider is moved, then exactly what Apply writes (targets, greys
    untouched); one preview at a time: turning one on turns the other off; Apply turns it off."""
    for space, d in (('HSV', dict(value=100)), ('HSV', dict(saturation=100, saturation_mid=100, hue=40)),
                     ('RGB', dict(green=100, red=30)), ('HSV', dict(value=100, value_mid=80, grey_limit=0))):
        a, b, c, dd, e = four_plates()
        s = bpy.context.scene.vertx_reduce
        stored = {o.name: colours(o) for o in (a, b, c)}
        assert bpy.ops.vertx_artist.reduce_preview(mode='APPLY') == {'FINISHED'} and preview.mode() == 'APPLY'
        assert all((vx.evaluated(o, "Color") == stored[o.name]).all() for o in (a, b, c))  # nothing flat yet
        assert bpy.ops.vertx_artist.reduce_preview(mode='CLUSTER') == {'FINISHED'} and preview.mode() == 'CLUSTER'
        assert bpy.ops.vertx_artist.reduce_preview(mode='APPLY') == {'FINISHED'} and preview.mode() == 'APPLY'
        s.space = space
        for k, v in d.items():
            setattr(s, k, v)
        shown = {o.name: vx.evaluated(o, "Color") for o in (a, b, c)}
        assert not (shown["A"] == stored["A"]).all()
        assert bpy.ops.vertx_artist.reduce_apply() == {'FINISHED'}
        for o in (a, b, c):
            assert (colours(o) == shown[o.name]).all(), (space, d, o.name)
        assert not preview.shown() and leftovers() == ([], [], []), leftovers()
    a, b, c, dd, e = four_plates()
    assert bpy.ops.vertx_artist.reduce_preview(mode='APPLY') == {'FINISHED'}
    assert bpy.ops.vertx_artist.reduce_preview(mode='APPLY') == {'FINISHED'} and not preview.shown()
    assert leftovers() == ([], [], [])


def test_color_space_shown_after_the_preview_keeps_it():
    """Showing the Color Space clears leftover dots of an earlier one, never the preview's lookup."""
    a, b, c, dd, e = four_plates()
    assert bpy.ops.vertx_artist.reduce_preview(mode='APPLY') == {'FINISHED'}
    bpy.ops.vertx_artist.color_space()
    assert preview.mode() == 'APPLY' and preview.lookup() is not None
    bpy.context.scene.vertx_reduce.value = 100
    shown = vx.evaluated(a, "Color")
    assert bpy.ops.vertx_artist.reduce_apply() == {'FINISHED'} and (colours(a) == shown).all()
    bpy.ops.vertx_artist.color_space()


def distinct_rgb(rgba):
    return len(np.unique(rgba[:, :3], axis=0))


def test_preview_follows_sliders_selection_and_layers():
    a, b, c, d, e = four_plates()
    s = bpy.context.scene.vertx_reduce
    s.color_auto, s.color_count = False, 6
    vx.activate(a)
    assert bpy.ops.vertx_artist.reduce_preview() == {'FINISHED'}
    assert distinct_rgb(vx.evaluated(a, "Color")) == 6
    s.color_count = 2  # a tick: the lookup's new colours alone
    assert distinct_rgb(vx.evaluated(a, "Color")) == 2
    # the selection: B alone now
    vx.activate(b)
    table.get()
    assert preview.modifier(a) is None and preview.modifier(b) is not None
    assert distinct_rgb(vx.evaluated(b, "Color")) == 2 and (vx.evaluated(a, "Color") == colours(a)).all()
    # effects added later come after the Preview; the Channel View stays last
    assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}
    assert [m == preview.modifier(b) for m in b.modifiers][:1] == [True] and members.modifier(b) == b.modifiers[1]
    # another layer: the modifier reads it
    other = b.data.color_attributes.new("Other", 'BYTE_COLOR', 'CORNER')
    other.data.foreach_set("color_srgb", (np.repeat(shades((30, 30, 200), 40), 4, 0) / 255).astype(np.float32).ravel())
    b.data.color_attributes.active_color = other
    table.get()
    assert distinct_rgb(vx.evaluated(b, "Other")) == 2 and (vx.evaluated(b, "Color") == colours(b)).all()
    # shown as a grey (view toggle on): not previewed
    channels.put(b.data, "Other", view=True)
    table.get()
    assert preview.modifier(b) is None
    channels.put(b.data, "Other", view=False)
    table.get()
    assert preview.modifier(b) is not None
    # nothing selected: no modifier, the lookup keeps its colours
    keys = list(preview.lookup()["vx_keys"])
    b.select_set(False)
    table.get()
    assert preview.modifier(b) is None and list(preview.lookup()["vx_keys"]) == keys
    # Edit Mode: the toggle is greyed, nothing is previewed (the modifier is off there), a slider costs nothing
    vx.activate(b)
    table.get()
    bpy.ops.object.mode_set(mode='EDIT')
    assert not bpy.ops.vertx_artist.reduce_preview.poll() and not preview.modifier(b).show_in_editmode
    tag = preview.lookup()["vx_layout"]
    s.value = 50
    assert preview.lookup()["vx_layout"] == tag
    bpy.ops.object.mode_set(mode='OBJECT')
    table.get()
    assert preview.lookup()["vx_layout"] != tag
    assert bpy.ops.vertx_artist.reduce_preview() == {'FINISHED'}
    assert leftovers()[0] == [] and leftovers()[2] == [] and all(g.get("vertx_group") != preview.GROUP
                                                                 for g in bpy.data.node_groups)
    assert members.modifier(b) is not None  # the effects (and their groups) stay


def test_preview_undo_redo_save_and_reload():
    fresh()
    S = lambda: bpy.context.scene.vertx_reduce  # (undo and a reload replace the scene)
    a = plate("A", np.r_[shades((220, 40, 40), 30), shades((40, 60, 220), 30, seed=1)])
    vx.activate(a)
    stored = colours(a)
    bpy.ops.ed.undo_push(message="start")
    bpy.ops.vertx_artist.reduce_preview()
    bpy.ops.ed.undo_push(message="preview on")
    S().value = 100
    bpy.ops.ed.undo_push(message="value")
    flat = vx.evaluated(a, "Color")
    bpy.ops.vertx_artist.reduce_cluster()
    bpy.ops.ed.undo_push(message="cluster")
    assert not preview.shown() and leftovers() == ([], [], [])
    bpy.ops.ed.undo()  # Cluster: colours back, the Preview on again
    table.get()
    a = bpy.data.objects["A"]
    assert preview.shown() and (colours(a) == stored).all() and (vx.evaluated(a, "Color") == flat).all()
    bpy.ops.ed.undo()  # the slider
    table.get()
    a = bpy.data.objects["A"]
    assert S().value == 0 and preview.lookup()["vx_layout"] == preview._layout_tag()
    assert not (vx.evaluated(a, "Color") == flat).all()
    bpy.ops.ed.undo()  # the Preview
    table.get()
    assert not preview.shown() and leftovers() == ([], [], [])
    bpy.ops.ed.redo()
    table.get()
    a = bpy.data.objects["A"]
    assert preview.shown() and preview.modifier(a) is not None
    path = os.path.join(tempfile.mkdtemp(), "preview.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    table.get()
    a = bpy.data.objects["A"]
    assert preview.shown() and preview.modifier(a) is not None
    S().value = 100
    assert (vx.evaluated(a, "Color") == flat).all()
    assert bpy.ops.vertx_artist.reduce_preview() == {'FINISHED'}
    assert leftovers() == ([], [], []) and (vx.evaluated(a, "Color") == stored).all()


def test_unused_feature_costs_the_table_nothing():
    """With no Color Space and no Preview the table's callbacks return at once: a rescan of a big table is not
    slowed."""
    fresh()
    ob = plate("A", shades((220, 40, 40), 4000))
    vx.activate(ob)
    t = table.get()
    t0 = time.perf_counter()
    for _ in range(100):
        view.follow(t)
        preview.follow(t)
    assert time.perf_counter() - t0 < 0.01


def test_one_grouping_per_slider_tick():
    """A slider tick with the Color Space shown, the Preview on and the readouts drawn groups once: they all share it."""
    fresh()
    ob = plate("A", np.r_[shades((220, 40, 40), 300), shades((40, 60, 220), 300, seed=1),
                          np.c_[u8(np.repeat(np.linspace(0.1, 0.9, 50)[:, None], 3, 1)), np.full(50, 255)]])
    vx.activate(ob)
    bpy.ops.vertx_artist.color_space()
    bpy.ops.vertx_artist.reduce_preview()
    t = table.get()
    s = bpy.context.scene.vertx_reduce
    calls = []
    real = group.manual
    group.manual = lambda *a, **k: calls.append(1) or real(*a, **k)
    try:
        s.value = 50
        sets = model.summary(t, s)
        model.summary(t, s)  # a redraw
    finally:
        group.manual = real
    assert len(calls) == 1 and sum(n for n, _ in sets) == len(dots()[0]) and sets[1][0] == 50
    bpy.ops.vertx_artist.reduce_preview()
    bpy.ops.vertx_artist.color_space()
    s.value = 0


def test_slider_tick_speed_on_43k_colours():
    fresh()
    n = 280
    rng = np.random.default_rng(2)
    hue = rng.choice([0.0, 0.08, 0.33, 0.6, 0.8], n * n)
    rgb = np.array([colorsys.hsv_to_rgb(h, s, v) for h, s, v in
                    zip(hue, rng.uniform(0.55, 0.85, n * n), rng.uniform(0.1, 1, n * n))])
    ob = plate("Big", np.c_[u8(rgb), np.full(n * n, 255)])
    vx.activate(ob)
    bpy.ops.vertx_artist.color_space()
    k = len(dots()[0])
    s = bpy.context.scene.vertx_reduce
    runs = []
    for i in range(8):
        t0 = time.perf_counter()
        s.value = i * 12
        runs.append(time.perf_counter() - t0)
    print(f"  {k} colours: slider tick {1000 * np.median(runs):.0f} ms median, {1000 * max(runs):.0f} ms max")
    assert k > 40000 and np.median(runs) < 0.06
    # with the Preview on as well: the tick and the evaluation of the mesh (313,600 corners)
    bpy.ops.vertx_artist.reduce_preview()
    runs = []
    for i in range(8):
        t0 = time.perf_counter()
        s.value = 100 - i * 12
        bpy.context.view_layer.update()
        runs.append(time.perf_counter() - t0)
    print(f"  with the Preview: {1000 * np.median(runs):.0f} ms median, {1000 * max(runs):.0f} ms max")
    assert np.median(runs) < 0.12
    bpy.ops.vertx_artist.reduce_preview()
    s.value = 0


# --- the folded box and the points in Edit Mode ---------------------------------------------------------------------

class Layout:
    """Stands in for a UILayout: every call returns itself (records the labels and the operators drawn)."""
    def __init__(self):
        self.drawn = []

    def __getattr__(self, name):
        def call(*a, **k):
            self.drawn.append((name, a[0] if a else k.get("text")))
            return self
        return call


def test_box_folds_to_its_title_and_costs_nothing_folded():
    ui_reduce = vx.mod("ui.reduce")
    p = vx.mod("prefs").get()
    assert p.reduce_open is False  # folded by default (a preference: kept across files and sessions)
    fresh()
    ob = plate("A", shades((220, 40, 40), 30))
    vx.activate(ob)
    table.get()
    calls = []
    real = model.summary
    model.summary = lambda *a, **k: calls.append(1) or real(*a, **k)
    try:
        lay = Layout()
        ui_reduce.draw_reduce(lay, bpy.context)
        assert not calls and not any(n == "operator" for n, _ in lay.drawn), lay.drawn  # the title line alone
        p.reduce_open = True
        bpy.context.window_manager.vertx_reduce_manual = True
        lay = Layout()
        ui_reduce.draw_reduce(lay, bpy.context)
        assert calls and any(n == "operator" for n, _ in lay.drawn)
        calls.clear()
        lay = Layout()
        ui_reduce.draw_reduce(lay, bpy.context, title=False)  # the sidebar panel folds natively: always drawn
        p.reduce_open = False
        ui_reduce.draw_reduce(lay, bpy.context, title=False)
        assert len(calls) == 2
    finally:
        model.summary = real
        p.reduce_open = False
        bpy.context.window_manager.vertx_reduce_manual = False


def two_plates_in_edit_mode():
    """A (red and blue shades, its first 10 faces selected) and B (green shades, alpha 128), both in Edit Mode, A
    active, face select mode."""
    fresh()
    a = plate("A", np.r_[shades((220, 40, 40), 30), shades((40, 60, 220), 30, seed=1)])
    b = plate("B", shades((40, 200, 60), 20, alpha=128, seed=2), location=(0, 3, 0))
    vx.activate(a)
    b.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.mesh.select_all(action='DESELECT')
    bm = bmesh.from_edit_mesh(a.data)
    for f in bm.faces:
        f.select = f.index < 10
    bmesh.update_edit_mesh(a.data)
    table.mark_selection()
    return a, b


def dots_object():
    return next(o for o in view.find().objects if o.data == view.mesh())


def face_flags(ob):
    return [f.select for f in bmesh.from_edit_mesh(ob.data).faces]


def pick(keys):
    """Pick the dots showing one of `keys` whole, as a box does."""
    me = view.mesh()
    bm = bmesh.from_edit_mesh(me)
    bm.faces.ensure_lookup_table()
    for i in np.flatnonzero(np.isin(dots()[0], keys)):
        bm.faces[i].select_set(True)
    bmesh.update_edit_mesh(me)


def dot_centres():
    bm = bmesh.from_edit_mesh(view.mesh())
    co = np.array([v.co for v in bm.verts])
    return co.reshape(-1, 3, 3).mean(1)


def dot_flags():
    """Per dot: (vertices, edges, face) selected."""
    bm = bmesh.from_edit_mesh(view.mesh())
    return [(sum(v.select for v in f.verts), sum(e.select for e in f.edges), int(f.select)) for f in bm.faces]


def ring_sizes():
    """Per dot: how much its ring (in the groups' mesh, after the marks) is bigger in radius than its colour (0: hidden)."""
    n = len(dots()[0])
    core = np.array([v.co for v in view.cores_object().data.vertices]).reshape(n, 6, 3)
    ring = np.array([v.co for v in view.marks().vertices])[6 * view.MARKS:6 * (view.MARKS + n)].reshape(n, 6, 3)
    size = np.ptp(ring, 1).max(1) / 2
    return np.where(size > 0, size - np.ptp(core, 1).max(1) / 2, 0)


def test_points_join_the_edit_session_and_stay_out_of_scope():
    a, b = two_plates_in_edit_mode()
    flags = face_flags(a), face_flags(b)
    assert bpy.ops.vertx_artist.color_space() == {'FINISHED'}  # in Edit Mode: shown and joined
    d = dots_object()
    lc = next(x for x in bpy.context.view_layer.layer_collection.children if x.collection == view.find())
    assert d.mode == 'EDIT' and view.joined() and a.mode == b.mode == 'EDIT'
    assert not d.select_get() and d.hide_select and view.find().hide_select and lc.hide_viewport
    assert bpy.context.view_layer.objects.active == a and {o.name for o in bpy.context.selected_objects} == {"A", "B"}
    assert (face_flags(a), face_flags(b)) == flags
    assert tuple(bpy.context.tool_settings.mesh_select_mode) == (False, False, True)
    assert view.marks_object().mode == 'OBJECT'  # the groups stay out
    # the dots: triangles of size zero; their colours drawn in front at the same places; their orange rings behind
    # (hidden: nothing picked)
    c = view.cores_object()
    assert c.mode == 'OBJECT' and c.show_in_front and c.hide_select and c.hide_render and c.location == d.location
    n = len(dots()[0])
    core = np.array([v.co for v in c.data.vertices]).reshape(-1, 6, 3)
    dot = np.array([v.co for v in bmesh.from_edit_mesh(d.data).verts]).reshape(-1, 3, 3)
    assert len(core) == n and len(dot) == n and np.ptp(dot, 1).max() == 0
    assert np.allclose(core.mean(1), dot[:, 0], atol=1e-6) and ring_sizes().max() == 0
    assert not view.marks_object().show_in_front
    col = np.empty(len(c.data.vertices) * 4, np.float32)
    c.data.color_attributes["Color"].data.foreach_get("color", col)
    lin = view._linear(group.unpack(dots()[0]))
    assert np.allclose(col.reshape(-1, 6, 4)[:, 0, :3], lin)
    gm = view.marks()
    col = np.empty(len(gm.vertices) * 4, np.float32)
    gm.color_attributes["Color"].data.foreach_get("color", col)
    assert np.allclose(col.reshape(-1, 4)[6 * view.MARKS:6 * (view.MARKS + n), :3], view.PICK)
    # never in scope: table, swatches
    t = table.get()
    assert set(t.scans) == {a.data.session_uid, b.data.session_uid} and d.data.session_uid not in table.objects()
    rgb = colours(a)[:40, :3].astype(np.int64)
    keys = np.unique(rgb[:, 0] | rgb[:, 1] << 8 | rgb[:, 2] << 16)
    both = np.r_[colours(a), colours(b)][:, :3]
    assert dots()[0].tolist() == keys.tolist() and len(vx.shown_swatches()) == len(np.unique(both, axis=0))
    # nothing picked
    assert view.picked().size == 0 and d.data.total_vert_sel == 0
    # a click on a dot makes the dots active (Blender's click select): the active object comes back, before the table
    # sees it
    t = table.get()
    bpy.context.view_layer.objects.active = d
    bpy.context.view_layer.update()
    assert bpy.context.view_layer.objects.active == a and table.peek() is t and not table.is_dirty()
    # leaving Edit Mode: the dots leave with the meshes, unselected, unselectable, hidden; the colours as big
    # as in Edit Mode (for as many colours)
    bpy.ops.object.mode_set(mode='OBJECT')
    view.follow(table.get())  # (as the rescan after leaving Edit Mode)
    m = len(dots()[0])  # (Object Mode: the whole meshes in scope)
    small = np.array([v.co for v in c.data.vertices]).reshape(-1, 6, 3)
    big = lambda k: np.clip(view.SIZE / k ** 0.4, 0.012, 0.0375)  # the most used colour's radius
    assert np.isclose(np.ptp(core[:n], 1).max() / 2, big(n)) and np.isclose(np.ptp(small, 1).max() / 2, big(m))
    assert d.mode == 'OBJECT' and not d.select_get() and d.hide_select and lc.hide_viewport
    assert bpy.context.view_layer.objects.active == a
    # Edit Mode again: not joined; Enable Color Selection joins
    bpy.ops.object.mode_set(mode='EDIT')
    assert d.mode == 'OBJECT' and not view.joined()
    assert bpy.ops.vertx_artist.reduce_select_points() == {'FINISHED'}
    assert d.mode == 'EDIT' and bpy.context.view_layer.objects.active == a and (face_flags(a), face_flags(b)) == flags
    assert not bpy.ops.vertx_artist.reduce_select_points.poll()  # (joined: the button is gone)
    # off while joined: removed, the meshes stay in Edit Mode as they were
    assert bpy.ops.vertx_artist.color_space() == {'FINISHED'}
    assert not view.shown() and a.mode == b.mode == 'EDIT' and (face_flags(a), face_flags(b)) == flags
    assert bpy.context.view_layer.objects.active == a and "Color Space" not in bpy.data.meshes
    bpy.ops.object.mode_set(mode='OBJECT')


def test_a_dot_is_picked_whole_or_not_at_all():
    """What a click leaves in part is completed: in vertex select mode one vertex of three (a click took it) picks the
    dot, two (a click took one away) do not; in edge mode a click's edge picks it. The picked dots show their rings."""
    a, b = two_plates_in_edit_mode()
    bpy.ops.vertx_artist.color_space()
    me = view.mesh()
    ts = bpy.context.tool_settings

    def click(i, verts=(), edges=(), off=False):
        bm = bmesh.from_edit_mesh(me)
        bm.faces.ensure_lookup_table()
        f = bm.faces[i]
        for k in verts:
            f.verts[k].select = not off
        for k in edges:
            f.edges[k].select_set(not off)
        bmesh.update_edit_mesh(me)
        bpy.context.view_layer.update()  # (the depsgraph handler completes it)

    ts.mesh_select_mode = (True, False, False)
    assert not view.whole()  # (every dot whole: nothing to do)
    click(2, verts=[0])
    assert dot_flags()[2] == (3, 3, 1) and sum(map(sum, dot_flags())) == 7
    assert view.picked().tolist() == [dots()[0][2]] and np.allclose(ring_sizes(), np.eye(len(dots()[0]))[2] * view.RING,
                                                                              atol=1e-5)
    click(2, verts=[1], off=True)
    assert sum(map(sum, dot_flags())) == 0 and view.picked().size == 0 and ring_sizes().max() == 0
    ts.mesh_select_mode = (False, True, False)
    click(4, edges=[0])
    assert dot_flags()[4] == (3, 3, 1) and view.picked().tolist() == [dots()[0][4]]
    ts.mesh_select_mode = (False, False, True)
    bm = bmesh.from_edit_mesh(me)
    bm.faces.ensure_lookup_table()
    bm.faces[4].select_set(False)  # (as a box taking it away)
    bmesh.update_edit_mesh(me)
    bpy.context.view_layer.update()
    assert view.picked().size == 0 and ring_sizes().max() == 0
    bpy.ops.object.mode_set(mode='OBJECT')


def test_picked_points_follow_sliders_and_new_colours():
    a, b = two_plates_in_edit_mode()
    bpy.ops.vertx_artist.color_space()
    keys = dots()[0]
    chosen = keys[[1, 5]]
    pick(chosen)
    assert view.picked().tolist() == chosen.tolist() and view.picked_count() == 2
    s = bpy.context.scene.vertx_reduce
    z0 = dot_centres()[:, 2]
    s.value = 100  # the dots move in their edit mesh, the picked ones stay picked
    z1 = dot_centres()[:, 2]
    assert np.ptp(z1) < 1e-5 < np.ptp(z0) and view.picked().tolist() == chosen.tolist()
    s.space = 'RGB'  # another space: laid out again, same picks
    assert view.picked().tolist() == chosen.tolist()
    s.space = 'HSV'
    # more colours in scope (the whole of A): rebuilt, the picks kept by colour
    bm = bmesh.from_edit_mesh(a.data)
    for f in bm.faces:
        f.select = True
    bmesh.update_edit_mesh(a.data)
    table.mark_selection()
    table.get()
    assert len(dots()[0]) > len(keys) and view.picked().tolist() == chosen.tolist()
    assert len(bmesh.from_edit_mesh(view.mesh()).verts) == 3 * len(dots()[0])
    assert (ring_sizes() > 0).sum() == 2
    s.value = 0
    bpy.ops.object.mode_set(mode='OBJECT')
    assert len(view.mesh().vertices) == 3 * len(dots()[0])


def test_active_color_can_be_edited_with_points_picked():
    """Editing the Active Color of a picked point: the row stays on that swatch on every tick and after the rescan, and
    the point stays picked under its new colour."""
    live = vx.mod("colors.live")
    two_plates_in_edit_mode()
    bpy.ops.mesh.select_all(action='DESELECT')
    table.mark_selection()
    table.get()
    bpy.ops.vertx_artist.color_space()
    sws = bpy.context.window_manager.vertx_swatches
    for chosen in ([5], [7, 9]):
        bm = bmesh.from_edit_mesh(view.mesh())
        for f in bm.faces:
            f.select_set(False)
        pick(dots()[0][chosen])
        bpy.context.view_layer.update()
        i = live.active_swatch(sws).index
        assert i > 0
        for k in range(4):
            sws[i].color = (0.1 + 0.2 * k, 0.9, 0.3 + 0.1 * len(chosen))
            assert live.active_swatch(sws).index == i, (chosen, k)
        key = live.key_of(sws[i])
        table.get()
        bpy.context.view_layer.update()
        assert live.key_of(live.active_swatch(sws)) == key
        assert key in view.picked() and len(view.picked()) == len(chosen)
    bpy.ops.object.mode_set(mode='OBJECT')


def test_nothing_selected_in_edit_mode_is_the_whole_meshes():
    """Edit Mode entered with nothing selected: the Color Space, the readouts, Cluster and the presets take every
    colour of the edited meshes; with faces selected, theirs alone."""
    a, b = two_plates_in_edit_mode()
    some = len(model.source(table.get())[0])
    bpy.ops.mesh.select_all(action='DESELECT')
    table.mark_selection()
    t = table.get()
    both = np.r_[colours(a), colours(b)][:, :3]
    n = len(np.unique(both, axis=0))
    s = bpy.context.scene.vertx_reduce
    sets = model.summary(t, s)
    assert sets[0][0] + sets[1][0] == n > some
    bpy.ops.vertx_artist.color_space()
    assert len(dots()[0]) == n and np.ptp(layout()[5], 0).max() > 1  # the dots and the space's outline
    assert bpy.ops.vertx_artist.reduce_cluster() == {'FINISHED'}
    assert len(np.unique(np.r_[colours(a), colours(b)][:, :3], axis=0)) == sets[0][1] + sets[1][1] < n
    bpy.ops.object.mode_set(mode='OBJECT')


def test_nothing_selected_leaves_hidden_faces_alone():
    """The whole meshes (nothing selected) are their visible faces: hidden ones are neither counted nor written."""
    a, b = two_plates_in_edit_mode()
    bpy.ops.mesh.select_all(action='DESELECT')
    bm = bmesh.from_edit_mesh(a.data)
    for f in bm.faces:
        f.hide_set(f.index < 10)
    bmesh.update_edit_mesh(a.data)
    table.mark_dirty(invalidate=True)
    before = colours(a)
    keys, counts = model.source(table.get())
    assert counts.sum() == len(before) - 40 + len(colours(b))
    assert bpy.ops.vertx_artist.reduce_auto(count=1) == {'FINISHED'}
    after = colours(a)
    assert (after[:40] == before[:40]).all() and len(np.unique(after[40:, :3], axis=0)) == 1
    bpy.ops.object.mode_set(mode='OBJECT')


def test_color_space_of_another_scene_stays():
    fresh()
    vx.activate(plate("A", shades((220, 40, 40), 5)))
    first = bpy.context.scene
    bpy.ops.vertx_artist.color_space()
    other = bpy.data.scenes.new("Other")
    bpy.context.window.scene = other
    bpy.context.scene.collection.objects.link(bpy.data.objects["A"])
    vx.activate(bpy.data.objects["A"])
    table.get()
    bpy.ops.vertx_artist.color_space()
    assert view.mesh(first) is not None and view.mesh(other) is not None and view.mesh(first) != view.mesh(other)
    bpy.ops.vertx_artist.color_space()
    assert view.mesh(first) is not None and view.find(other) is None
    bpy.context.window.scene = first
    bpy.ops.vertx_artist.color_space()
    assert view.find(first) is None


def test_the_most_used_picked_point_is_the_active_color():
    """The panel's Active Color shows the most used of the picked points (as of a mesh selection), whichever was picked
    last, also after Set Color."""
    live = vx.mod("colors.live")
    active = lambda: live.key_of(live.active_swatch(bpy.context.window_manager.vertx_swatches))
    a, b = two_plates_in_edit_mode()
    # colour uses of their own: the first selected face's colour on its neighbours too
    bm = bmesh.from_edit_mesh(a.data)
    bm.faces.ensure_lookup_table()
    lay = bm.loops.layers.color.get(a.data.color_attributes.active_color.name)
    for f in bm.faces[1:4]:
        for x in f.loops:
            x[lay] = bm.faces[0].loops[0][lay]
    bmesh.update_edit_mesh(a.data)
    table.mark_dirty(invalidate=True)
    table.get()
    bpy.ops.vertx_artist.color_space()
    keys, counts = dots()[0], np.array(view.mesh()["vx_counts"])
    top = int(np.argmax(counts))
    assert (counts == counts[top]).sum() == 1
    less = [i for i in range(len(keys)) if i != top][:3]
    for chosen, want in (([less[0]], less[0]), ([less[0], top], top), ([*less, top], top), ([], top),
                         ([less[1]], less[1])):
        bm = bmesh.from_edit_mesh(view.mesh())
        for f in bm.faces:
            f.select_set(False)
        pick(keys[sorted(chosen)])
        bpy.context.view_layer.update()
        assert active() == keys[want], (chosen, want)
    pick(keys[sorted([*less, top])])
    assert bpy.ops.vertx_artist.set_color(color=(1.0, 0.0, 1.0)) == {'FINISHED'}
    table.get()
    assert active() == 255 | 255 << 16
    bpy.ops.object.mode_set(mode='OBJECT')


def test_set_color_gives_the_picked_colours_one_colour():
    a, b = two_plates_in_edit_mode()
    bpy.ops.vertx_artist.color_space()
    before_a, before_b = colours(a), colours(b)
    # no point picked: Set Color as ever, on the selection
    assert bpy.ops.vertx_artist.set_color(color=(0.0, 1.0, 0.0)) == {'FINISHED'}
    plain = colours(a)
    assert (plain[:40, :3] == (0, 255, 0)).all() and (plain[40:] == before_a[40:]).all()
    assert (colours(b) == before_b).all()
    a, b = two_plates_in_edit_mode()
    bpy.ops.vertx_artist.color_space()
    assert (colours(a) == before_a).all()
    keys = dots()[0]
    chosen = keys[[0, 3, 7]]
    pick(chosen)
    assert bpy.ops.vertx_artist.set_color(color=(1.0, 0.0, 1.0)) == {'FINISHED'}
    after = colours(a)
    rgb = before_a[:, :3].astype(np.int64)
    hit = np.isin(rgb[:, 0] | rgb[:, 1] << 8 | rgb[:, 2] << 16, chosen)
    hit[40:] = False  # within the selection (A's first 10 faces)
    assert hit.any() and (after[hit, :3] == (255, 0, 255)).all() and (after[~hit] == before_a[~hit]).all()
    assert (after[:, 3] == before_a[:, 3]).all() and (colours(b) == before_b).all()
    magenta = 255 | 255 << 16
    assert view.picked().tolist() == [magenta] and magenta in dots()[0].tolist()  # the dots follow, picked
    assert not np.isin(chosen, dots()[0]).any()
    # nothing selected in the meshes: the whole edited meshes (alpha kept)
    bpy.ops.mesh.select_all(action='DESELECT')  # (only the meshes: the dots are hidden in this context)
    table.mark_selection()
    table.get()
    bgreen = colours(b)[:, :3].astype(np.int64)
    gkey = int((bgreen[0, 0] | bgreen[0, 1] << 8 | bgreen[0, 2] << 16))
    assert gkey in dots()[0].tolist()  # (the dots: both meshes' colours)
    pick([magenta])
    assert bpy.ops.vertx_artist.set_color(color=(0.0, 0.0, 0.0)) == {'FINISHED'}
    after2 = colours(a)
    was = (after[:, :3] == (255, 0, 255)).all(1)
    assert (after2[was, :3] == 0).all() and (after2[~was] == after[~was]).all()
    assert view.picked().tolist() == [0] and (colours(b) == before_b).all()
    # a palette colour's check mark: the same, with its colour
    pal = vx.mod("palettes.model").new("P")
    vx.mod("palettes.model").fill(pal, [("c", (1.0, 1.0, 1.0))])
    assert bpy.ops.vertx_artist.palette_apply(palette=pal.name, index=0) == {'FINISHED'}
    after3 = colours(a)
    assert (after3[was, :3] == 255).all() and (after3[~was] == after[~was]).all()
    assert view.picked().tolist() == [0xFFFFFF]
    bpy.data.palettes.remove(pal)
    bpy.ops.object.mode_set(mode='OBJECT')


def test_set_color_on_points_respects_channel_tags():
    fresh()
    ob = plate("T", np.r_[shades((200, 90, 30), 10, alpha=40), shades((30, 90, 200), 10, alpha=210, seed=4)])
    channels.put(ob.data, "Color", tag='R')  # the red channel alone is written
    vx.activate(ob)
    before = colours(ob)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.vertx_artist.color_space()
    pick(dots()[0][:3])
    assert bpy.ops.vertx_artist.set_color(color=(0.0, 1.0, 0.0)) == {'FINISHED'}
    after = colours(ob)
    changed = (after != before).any(1)
    assert changed.sum() >= 4 and (after[:, 1:] == before[:, 1:]).all() and (after[changed, 0] == 0).all()
    assert view.picked().tolist() == [0]  # the colour the layer shows now, also after the rescan
    table.get()
    assert view.picked().tolist() == [0]
    bpy.ops.object.mode_set(mode='OBJECT')


def test_slider_tick_speed_with_the_points_in_edit_mode():
    """~42,000 colours, the dots in Edit Mode: a tick moves their edit mesh's vertices; new colours rebuild it."""
    fresh()
    n = 280
    rng = np.random.default_rng(2)
    hue = rng.choice([0.0, 0.08, 0.33, 0.6, 0.8], n * n)
    rgb = np.array([colorsys.hsv_to_rgb(h, s, v) for h, s, v in
                    zip(hue, rng.uniform(0.55, 0.85, n * n), rng.uniform(0.1, 1, n * n))])
    ob = plate("Big", np.c_[u8(rgb), np.full(n * n, 255)])
    vx.activate(ob)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    table.mark_selection()
    bpy.ops.vertx_artist.color_space()
    k = len(dots()[0])
    pick(dots()[0][::1000])
    chosen = view.picked()
    s = bpy.context.scene.vertx_reduce
    runs = []
    for i in range(8):
        t0 = time.perf_counter()
        s.value = i * 12
        runs.append(time.perf_counter() - t0)
    t0 = time.perf_counter()
    view.assigned(chosen[:1], chosen[:1])  # new colours: the edit mesh rebuilt
    rebuild = time.perf_counter() - t0
    print(f"  {k} colours in Edit Mode: slider tick {1000 * np.median(runs):.0f} ms median, {1000 * max(runs):.0f} ms "
          f"max; rebuilt for new colours {1000 * rebuild:.0f} ms")
    assert k > 40000 and view.picked().tolist() == chosen[:1].tolist()
    assert np.median(runs) < 0.2
    s.value = 0
    bpy.ops.object.mode_set(mode='OBJECT')
