"""What Reduce Colors works on and writes: the colours in scope with their corner counts, and the new colour of each.

Scope as HSV Adjust's (colors/ops.py): every mesh in scope on its own active layer, listed or not; in Edit Mode the
selected corners (with nothing selected, unlike there: every corner), in Object Mode every corner. All meshes are
grouped together, by the colour each corner shows in its layer's mode (core/channels.py); a write puts each new colour
into the channels that mode says (alpha left alone on an RGBA layer). """
import bmesh
import numpy as np

from ..core import attrs, channels, table
from . import group

_source = [None, None]  # [(table, its selection version), (keys, counts)]: the last source worked out
_grouping = [None] * 4  # Manual's last grouping: [settings, keys, counts, result], shared by the dots, marks,
                        # previews and readouts
_version = [0]          # bumped when a table's selection is re-read in place


def on_reselect(t):
    _version[0] += 1


def whole(t):
    """Edit Mode with nothing selected in the meshes: they are worked on whole (but for hidden faces)."""
    return not any(s.sel is None or s.sel.any() for s in t.scans.values())


def _scope(s, every):
    """The corners of scan `s` worked on, a mask (None: all of them, Object Mode); `every`: `whole`."""
    return s.vis if every and s.sel is not None else s.sel


def source(t):
    """(sorted packed colours, their corner counts) of the corners in scope of table `t`."""
    tag = (t, _version[0])
    if _source[0] != tag:
        every = whole(t)
        masks = [(s.packed, _scope(s, every)) for s in t.scans.values()]
        parts = [p if m is None else p[m] for p, m in masks]
        allk = np.concatenate(parts) if parts else np.zeros(0, np.uint32)
        _source[0], _source[1] = tag, np.unique(allk, return_counts=True)
    return _source[1]


def forget():
    _source[:] = [None, None]
    _grouping[:] = [None] * 4


def pack(rgb):
    rgb = rgb.astype(np.uint32)
    return rgb[:, 0] | rgb[:, 1] << 8 | rgb[:, 2] << 16


def clean_up(keys, counts, dist):
    """New colour (uint8 RGB) of every colour: near-duplicates merged."""
    rgb = group.unpack(keys)
    lab, k = group.clean_up(rgb, counts, dist)
    return rgb[group.pick(rgb, counts, lab, k)][lab]


def grouped(keys, counts, space, comp, count=None, greys=False):
    """The presets: (new colour of every colour, number of groups): grouped in `space` with the axes compressed by
    `comp`, into `count` groups (None: automatic); `greys`: Flatten's near-greys keep their value (group.positions).
    Each group gets its existing colour nearest the group's mean."""
    rgb = group.unpack(keys)
    lab, k, _ = group.group(group.positions(rgb, counts, space, comp, greys and space == 'HSV'), counts, count)
    return rgb[group.pick(rgb, counts, lab, k)][lab], k


def manual(keys, counts, s):
    """Manual's grouping (group.manual) under the settings `s`. The last result is kept: a slider tick lays out the
    dots, the marks, the preview and the readouts from one grouping."""
    tag = s.key()
    g = _grouping
    if g[0] != tag or not (np.array_equal(g[1], keys) and np.array_equal(g[2], counts)):
        g[:] = tag, keys, counts, group.manual(group.unpack(keys), counts, s.space, s.comp(), s.targets(),
                                               s.limit(), *s.sets())
    return g[3]


def auto_hue():
    """The most used hue of the colours last grouped (0-1): Hue's midpoint until one is set."""
    g = _grouping[3]
    return float(g.target[0] % 1.0) if g is not None and _grouping[0][0] == 'HSV' else 0.0


def flattened(keys, counts, s):
    """Apply under the settings `s`: the new colour of every colour: the colours where the sliders moved them (none
    moved: as they are)."""
    rgb = group.unpack(keys)
    if not any(s.comp()):
        return rgb
    return attrs.to_u8(group.flat(rgb, counts, s.space, s.comp(), s.targets(), s.limit()))


def write(t, keys, new):
    """Every corner in scope of colour keys[i] gets colour new[i] (corners whose colour stays are not touched).
    -> number of corners changed. Edit Mode: one loop resolution per mesh, one write per new colour."""
    changed = pack(new) != keys
    every = whole(t)
    objs = table.objects()
    total = 0
    for scan in t.scans.values():
        mask = _scope(scan, every)
        corners = np.arange(len(scan.packed)) if mask is None else np.flatnonzero(mask)
        i = np.searchsorted(keys, scan.packed[corners])
        hit = changed[i]
        corners, i = corners[hit], i[hit]
        if not corners.size:
            continue
        total += corners.size
        ob = objs[scan.key]
        if scan.sel is None:  # Object Mode: the whole layer at once
            vals, mask = channels.written_rows(new[i], scan.mode)
            m = np.array(mask)
            rgba = scan.rgba.copy()
            rgba[np.ix_(corners, np.flatnonzero(m))] = vals[:, m]
            attrs.write_all(ob, scan.layer, rgba)
            continue
        out, which = np.unique(pack(new[i]), return_inverse=True)
        which = which.ravel()
        order = np.argsort(which, kind="stable")
        bm = bmesh.from_edit_mesh(ob.data)
        lay = attrs.loop_layer(bm, scan.layer)
        loops = attrs.resolve_loops(bm, scan.starts, corners[order])
        at = 0
        for rgb, n in zip(group.unpack(out), np.bincount(which).tolist()):
            attrs.write_loops(loops[at:at + n], lay, *channels.written(rgb, scan.mode))
            at += n
        bmesh.update_edit_mesh(ob.data, loop_triangles=False, destructive=False)
    return total


def shows(t, picked, rgb):
    """The colours (sorted, packed) that the corners of the `picked` colours show once `rgb` is written into them: a
    layer with a channel tag or shown as a grey takes part of it."""
    modes = {s.mode for s in t.scans.values() if np.isin(s.packed, picked).any()}
    return np.unique([pack(np.array([channels.result(rgb, m)]))[0] for m in modes]).astype(np.uint32)


def assign(t, picked, rgb):
    """Set Color on points picked in the Color Space: every corner of the edited meshes showing one of the `picked`
    colours gets `rgb` (uint8): within the mesh selection when there is one, otherwise everywhere. -> number of corners
    changed."""
    keys = np.unique(np.concatenate([scan.packed for scan in t.scans.values()]))
    new = group.unpack(keys)
    new[np.isin(keys, picked)] = rgb
    return write(t, keys, new)


def summary(t, s):
    """((colours, after Cluster), (greys, after)) in scope of table `t` under the Manual settings `s`, for the panel's
    readouts; None when nothing is in scope."""
    keys, counts = source(t)
    return manual(keys, counts, s).sets if len(keys) else None
