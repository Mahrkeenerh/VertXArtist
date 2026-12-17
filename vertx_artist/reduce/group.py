"""Grouping for Reduce Colors, in numpy alone (no bpy). Colours are rows of uint8 RGB, each with its corner count.

- `positions`: where each colour sits in the space shown (the RGB cube, or the HSV cylinder: saturation as the radius,
  hue as the angle, value as the height), every axis compressed towards a target by its slider (0 none, 1 flat);
  `place` does the compressing, for the colours and for the space's outline alike. The presets use it directly.
- `manual`: Manual's grouping: greys (`is_grey`: saturation, noise faded, at most the Grey Limit) and colours apart;
  only the colours are compressed (towards the midpoints set), greys are grouped by value alone.
  `flat`: Apply, the colours where the compression moves them.
- `group`: groups of those positions. Ward linkage (merge the two groups whose merge adds the least spread), a group
  weighing the log of its usage, so that a small accent is not swallowed by large areas; worked out on a few hundred
  representatives (the colours thinned on a grid), every colour then joins its representative's group. The automatic
  count stops merging once the groups to be merged are too different (a merge height above CUT).
- `clean_up`: near-duplicates: the most-used colour absorbs every colour within the distance, then the next one left.
- `pick`: the colour a group gets: the existing one nearest the group's usage-weighted mean (true counts).
"""
from types import SimpleNamespace

import numpy as np

REPS = 200          # representatives the grouping works on
CUT = 0.5           # the automatic count: no merge of groups this different (Ward height; tuned on real models)
NOISE = (2, 8)      # chroma in bytes: at the first, saturation counts for nothing (8-bit noise), from the second fully
GREY = (0.15, 0.35)  # Flatten: up to the first saturation a colour keeps its value, from the second it goes flat
HUES = 36           # hue bins for the most-used hue


def unpack(keys):
    """Packed colours (r | g << 8 | b << 16) -> (n, 3) uint8."""
    keys = np.asarray(keys, np.uint32)
    return np.stack([keys & 255, keys >> 8 & 255, keys >> 16 & 255], 1).astype(np.uint8)


def hsv(rgb):
    """(n, 3) uint8 -> hue (0-1), saturation, value; as colorsys does it."""
    f = rgb / 255.0
    mx, mn = f.max(1), f.min(1)
    c = mx - mn
    s = np.divide(c, mx, out=np.zeros_like(mx), where=mx > 0)
    safe = np.where(c > 0, c, 1)
    r, g, b = f.T
    h = np.where(mx == r, (g - b) / safe, np.where(mx == g, 2 + (b - r) / safe, 4 + (r - g) / safe))
    h = np.where(c > 0, h / 6 % 1.0, 0.0)
    return h, s, mx


def noise_fade(rgb):
    """0-1 per colour: how much its saturation counts. Near black a byte of difference between the channels is already
    a strong saturation ((2, 1, 1) is 50 % red): there the hue is 8-bit noise and fades out."""
    chroma = rgb.max(1).astype(np.int32) - rgb.min(1)
    return np.clip((chroma - NOISE[0]) / (NOISE[1] - NOISE[0]), 0, 1)


def coords(rgb, counts, space):
    """(the colours in the space's own coordinates, the target every axis compresses towards, `cut`). RGB: 0-1 per
    channel, and the usage-weighted mean. HSV: hue, saturation (noise faded), value; the targets are the most-used hue
    (usage x saturation summed over hue bins, each with its neighbours; greys have no hue; the hue of the top
    colour there), no saturation, and the usage-weighted mean value. Hues run from `cut`, where the least colour is, once
    around (cut .. cut + 1): compressing closes the cylinder like a fan whose mouth opens at the cut."""
    w = np.asarray(counts, np.float64)
    if space == 'RGB':
        f = rgb / 255.0
        return f, w @ f / w.sum(), 0.0
    h, s, v = hsv(rgb)
    s = s * noise_fade(rgb)
    b = np.minimum((h * HUES).astype(np.int64), HUES - 1)
    sums = np.bincount(b, w * s, HUES)
    top = int(np.argmax(sums + np.roll(sums, 1) + np.roll(sums, -1)))
    around = (b - top + 1) % HUES <= 2  # (`top` itself can be empty: a hue in one bin alone ties with its neighbours)
    h0 = h[np.argmax(np.where(around, w * s, -1))]
    near = sum(np.roll(sums, i) for i in range(-3, 4))
    away = np.abs((np.arange(HUES) - top + HUES // 2) % HUES - HUES // 2)  # (of equally empty bins the farthest)
    cut = (np.lexsort((-away, near))[0] + 0.5) / HUES
    return (np.stack([cut + (h - cut) % 1.0, s, v], 1),
            np.array([cut + (h0 - cut) % 1.0, 0.0, w @ v / w.sum()]), cut)


def place(p, space, comp, target):
    """Points `p` in the space's own coordinates (`coords`) -> (n, 3) positions with the axes compressed by `comp`
    (three 0-1 values, or one row per point): every coordinate moves towards its target. The HSV cylinder: hue the
    angle, saturation the radius, value the height. Used for the colours and the outline of the space alike."""
    q = p + np.asarray(comp, np.float64) * (target - p)
    if space == 'RGB':
        return q
    ang = q[:, 0] * (2 * np.pi)
    return np.stack([q[:, 1] * np.cos(ang), q[:, 1] * np.sin(ang), q[:, 2]], 1)


def positions(rgb, counts, space, comp, greys=False):
    """(n, 3) positions of the colours in `space` ('RGB' or 'HSV') with the axes compressed by `comp` (three 0-1
    values: R, G, B or H, S, V), see `place`. `greys` (Flatten): near-grey colours keep their value, smoothly
    by saturation (GREY), so black, grey and white stay apart while coloured surfaces go flat."""
    p, target, _ = coords(rgb, counts, space)
    return place(p, space, keep_greys(p, comp) if greys else comp, target)


def keep_greys(p, comp):
    """Flatten's compression per colour (HSV coordinates `p`): value compressed in full from saturation
    GREY[1], not at all up to GREY[0]."""
    return np.c_[np.full(len(p), comp[0]), np.full(len(p), comp[1]),
                 comp[2] * np.clip((p[:, 1] - GREY[0]) / (GREY[1] - GREY[0]), 0, 1)]


def is_grey(rgb, limit):
    """Manual's greys: colours whose saturation, noise faded (the radius the HSV cylinder shows), is at most `limit`
    (0: perfect greys and the noise near black only; below 0: none)."""
    return hsv(rgb)[1] * noise_fade(rgb) <= limit


def split(rgb, counts, space, targets, limit):
    """Manual's colours in `space` (`coords`) -> (coordinates, targets, cut, greys). The targets are the
    settings' midpoints (`targets`, three 0-1 values); a hue of None: the colours' most used one (greys have no
    say: they are not compressed)."""
    grey = is_grey(rgb, limit)
    w = np.where(grey, 0, np.asarray(counts, np.float64)) if not grey.all() else counts
    p, target, cut = coords(rgb, w, space)
    if space == 'RGB':
        return p, np.array(targets, np.float64), cut, grey
    h = target[0] if targets[0] is None else cut + (targets[0] - cut) % 1.0
    return p, np.array([h, *targets[1:]]), cut, grey


def manual(rgb, counts, space, comp, targets, limit, colours, greys):
    """Manual's grouping: the colours and the greys (`is_grey`) apart. The compressions `comp` move the colours
    alone (towards `split`'s targets); greys stay where they are and are grouped by value alone. `colours` and
    `greys`: (on, number of groups or None for the automatic count); a set turned off keeps its colours. Each group
    gets its colour as `pick` says. -> namespace: pts (positions of every colour, as `place`), new (the colour every
    colour gets, uint8), grey, sets ((colours, after), (greys, after)), picks (indices of the groups' colours),
    reps (positions of the representatives), rep_pick (index of each one's group colour), target, cut."""
    counts = np.asarray(counts, np.float64)
    p, target, cut, grey = split(rgb, counts, space, targets, limit)
    pts = place(p, space, np.where(grey[:, None], 0.0, comp), target)
    new = rgb.copy()
    sets, picks, reps, rep_pick = [], [], [], []
    for sel, (on, k), at in ((~grey, colours, pts), (grey, greys, np.c_[0 * p[:, :2], rgb.max(1) / 255.0])):
        idx = np.flatnonzero(sel)
        if not on or not len(idx):
            sets.append((len(idx), len(idx)))
            continue
        lab, k, (c, rlab, which) = group(at[idx], counts[idx], k)
        pk = idx[pick(rgb[idx], counts[idx], lab, k)]
        new[idx] = rgb[pk][lab]
        sets.append((len(idx), k))
        picks.append(pk)
        w = counts[idx]  # the representatives where their colours are shown (greys: grouped on value alone)
        tot = np.bincount(which, w, len(c))
        reps.append(np.stack([np.bincount(which, w * pts[idx, d], len(c)) for d in range(3)], 1) / tot[:, None])
        rep_pick.append(pk[rlab])
    cat = lambda x, shape: np.concatenate(x) if x else np.zeros(shape)
    return SimpleNamespace(pts=pts, new=new, grey=grey, sets=tuple(sets), picks=cat(picks, 0).astype(np.int64),
                           reps=cat(reps, (0, 3)), rep_pick=cat(rep_pick, 0).astype(np.int64), target=target, cut=cut)


def flat(rgb, counts, space, comp, targets, limit):
    """Apply: (n, 3) float colours (0-1): the colours compressed by `comp` towards their targets (`split`), as the space
    shows them (in HSV: saturation with the noise near black faded out); greys as they are."""
    p, target, _, grey = split(rgb, counts, space, targets, limit)
    p = p + np.asarray(comp, np.float64) * (target - p)
    out = p if space == 'RGB' else hsv_to_rgb(*p.T)
    out[grey] = rgb[grey] / 255.0
    return out


def hsv_to_rgb(h, s, v):
    """Arrays of hue (0-1), saturation, value -> (n, 3) float RGB, as colorsys does it."""
    i = np.floor(h * 6.0)
    f = h * 6.0 - i
    p, q, t = v * (1 - s), v * (1 - s * f), v * (1 - s * (1 - f))
    i = i.astype(np.int64) % 6
    choices = [(v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q)]
    return np.stack([np.choose(i, [c[k] for c in choices]) for k in range(3)], 1)


def thin(pts, w, reps=REPS):
    """Thin the points to at most `reps` representatives on a grid that coarsens until few enough cells are used.
    -> (representative of every point, representative centres, their summed weights)."""
    n = len(pts)
    if n <= reps:
        return np.arange(n), pts, np.asarray(w, np.float64)
    lo = pts.min(0)
    cell = max((pts.max(0) - lo).max() / 64, 1e-9)
    which = np.arange(n)
    p, wt = pts, np.asarray(w, np.float64)
    while True:
        q = np.maximum(np.floor((p - lo) / cell), 0).astype(np.int64)  # a mean can round a hair below lo
        _, inv = np.unique((q[:, 0] << 42) | (q[:, 1] << 21) | q[:, 2], return_inverse=True)
        inv = inv.ravel()
        m = inv.max() + 1
        tot = np.bincount(inv, wt, m)
        p = np.stack([np.bincount(inv, wt * p[:, d], m) for d in range(3)], 1) / tot[:, None]
        wt, which = tot, inv[which]
        if m <= reps:
            return which, p, wt
        cell *= 1.25


def ward(c, counts):
    """Ward linkage of points `c` used `counts` times, a group weighing the log of its usage (so a small accent is
    not swallowed by a large area before the area's own shades merge): the merges, cheapest first, as (kept,
    absorbed, height), the height being the merge's distance. A group's centre is its usage-weighted mean."""
    m = len(c)
    c, t = c.astype(np.float64), np.asarray(counts, np.float64).copy()
    w = np.log1p(t)
    cost = w[:, None] * w / (w[:, None] + w) * ((c[:, None] - c) ** 2).sum(-1)
    np.fill_diagonal(cost, np.inf)
    alive = np.ones(m, bool)
    out = []
    for _ in range(m - 1):
        i, j = divmod(int(np.argmin(cost)), m)
        out.append((i, j, np.sqrt(2 * cost[i, j])))
        c[i] = (t[i] * c[i] + t[j] * c[j]) / (t[i] + t[j])
        t[i] += t[j]
        w[i] = np.log1p(t[i])
        alive[j] = False
        row = w[i] * w / (w[i] + w) * ((c - c[i]) ** 2).sum(1)
        row[~alive] = np.inf
        row[i] = np.inf
        cost[i], cost[:, i] = row, row
        cost[j], cost[:, j] = np.inf, np.inf
    return out


def cut(merges, m, k):
    """(m,) group of every point (0..k-1) after the first m - k merges."""
    lab = np.arange(m)
    for i, j, _ in merges[:m - k]:
        lab[lab == j] = i
    return np.unique(lab, return_inverse=True)[1].ravel()


def auto_count(merges, m):
    """The natural number of groups of m points: merge until the groups to be merged are too different (height above
    CUT). Log weights make the heights not quite rising, so their running maximum is what is cut."""
    h = np.maximum.accumulate([x for _, _, x in merges]) if merges else np.zeros(0)
    return m - int((h <= CUT).sum())


def group(pts, counts, k=None):
    """Group the colours at `pts` (usage `counts`) into `k` groups (None: the automatic count).
    -> (group of every colour, number of groups, (representatives' positions, their groups, the representative of
    every colour))."""
    counts = np.asarray(counts, np.float64)
    which, c, tot = thin(pts, counts)
    m = len(c)
    merges = ward(c, tot)
    if k is None:
        k = auto_count(merges, m)
    k = max(1, min(int(k), m))
    lab = cut(merges, m, k)
    return lab[which], k, (c, lab, which)


def clean_up(rgb, counts, dist):
    """Near-duplicates in RGB (0-1 units): the most-used colour absorbs every colour left within `dist`, then the next
    most-used one left, and so on (no chaining through a gradient). -> (group of every colour, number of groups)."""
    n = len(rgb)
    f = rgb / 255.0
    lab = np.full(n, -1)
    if dist < 1 / 255:  # (no two byte colours are closer)
        return np.arange(n), n
    cell = np.floor(f / dist).astype(np.int64)
    key = (cell[:, 0] << 42) | (cell[:, 1] << 21) | cell[:, 2]
    order = np.argsort(key, kind="stable")
    ukey, start = np.unique(key[order], return_index=True)
    bins = dict(zip(ukey.tolist(), np.split(order, start[1:])))
    near = [(dx << 42) + (dy << 21) + dz for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)]
    g = 0
    for i in np.argsort(-np.asarray(counts), kind="stable").tolist():
        if lab[i] >= 0:
            continue
        ki = int(key[i])
        cand = np.concatenate([bins[ki + o] for o in near if ki + o in bins])
        cand = cand[lab[cand] < 0]
        lab[cand[((f[cand] - f[i]) ** 2).sum(1) <= dist * dist]] = g
        g += 1
    return lab, g


def pick(rgb, counts, lab, k):
    """Index of every group's colour: the existing one nearest (RGB) the group's usage-weighted mean."""
    w = np.asarray(counts, np.float64)
    tot = np.bincount(lab, w, k)
    mean = np.stack([np.bincount(lab, w * rgb[:, d], k) for d in range(3)], 1) / tot[:, None]
    d = ((rgb - mean[lab]) ** 2).sum(1)
    order = np.lexsort((d, lab))
    first = np.r_[True, lab[order][1:] != lab[order][:-1]]
    return order[first]
