"""Swatches: refilled from the colour table, edited live through targeted bmesh writes.

Editing a swatch (the picker fires its update callback on every change) recolours exactly the corners of its colour,
in the channels each layer's mode says (its tag and view toggle, core/channels.py).
Their BMLoop references are resolved once per session; a session ends on any change that did not come from its own
writes, except selection (`table.generation()`: outside colour or topology edits, undo, redo, load, scope or mode
change), and when a refill cannot pin its slot.
"""
from collections import namedtuple

import bmesh
import bpy

from ..core import attrs, channels, table, undo

_active = None    # (where, key): the panel's Active row colour, and the listed meshes and layers it was seen on
_top = None       # top(), when _active was last set
_filling = False  # refilling the list assigns colours; that must not recolour the mesh
_session = None
_slots = {}       # packed colour -> index of its swatch, as of the last refill
_shown = []       # indices of the swatches to draw, as of the last refill (all but spare slots)


def key_of(sw):
    """Packed colour a swatch shows."""
    return table.pack(*attrs.to_u8(sw.color))


# One mesh of a session: its loops of the colour, the layer's mode, their alphas, and (vertices, faces) to notice
# topology changes.
Part = namedtuple("Part", "mesh bm layer mode loops alphas shape")


class Session:
    """The loops of one swatch's colour on the listed meshes, resolved once for a run of picker ticks. `key`: the
    colour they have now. Without a table: an empty session, which only keeps its slot in place through a rescan."""

    def __init__(self, index, key, t=None):
        self.index, self.key, self.gen, self.last, self.count = index, key, table.generation(), None, 0
        self.parts = []
        objs = table.edit_objects()
        for scan in t.listed.values() if t else ():
            corners = t.corners(key, scan.key)
            ob = objs.get(scan.key)
            if ob is None or not corners.size:
                continue
            bm = bmesh.from_edit_mesh(ob.data)
            self.count += corners.size
            self.parts.append(Part(ob.data, bm, attrs.loop_layer(bm, scan.layer), scan.mode,
                                   attrs.resolve_loops(bm, scan.starts, corners),
                                   (scan.rgba[corners, 3] / 255).tolist(), (len(bm.verts), len(bm.faces))))

    def valid(self):
        return self.gen == table.generation() and all(
            p.bm.is_valid and (len(p.bm.verts), len(p.bm.faces)) == p.shape for p in self.parts)

    def write(self, rgb):
        """Recolour the session's corners (RGB layers: alpha kept). Returns False if `rgb` is what was written last."""
        if rgb == self.last:  # the picker reports most changes twice
            return False
        self.last = rgb
        r, g, b = (c / 255 for c in rgb)
        for p in self.parts:
            if p.mode in ('RGBA', 'RGB'):
                for loop, a in zip(p.loops, p.alphas):  # whole-value writes: 4x faster than channel by channel
                    loop[p.layer] = (r, g, b, a)
            else:
                attrs.write_loops(p.loops, p.layer, *channels.written(rgb, p.mode))
            bmesh.update_edit_mesh(p.mesh, loop_triangles=False, destructive=False)
        self.key = table.pack(*channels.result(rgb, self.parts[0].mode if self.parts else 'RGB'))
        return True


def on_color(sw, context):
    """Swatch changed by the user (picker drag, hex field, typing)."""
    global _session, _filling
    if _filling:
        return
    t = table.peek()
    s = _session
    if s is None or s.index != sw.index or not s.valid():
        s = None
    if t is None or t.gen != table.generation() or (s is None and not table.matches(t)):
        table.rescan(invalidate=True)  # the swatches were showing stale data: show the truth, drop this edit
        return
    if s is None:
        if table.is_dirty():  # e.g. another swatch written a moment ago, maybe onto this colour: rescan first
            _session = Session(sw.index, sw.src)  # keeps this slot (the open picker's) in place
            t = table.get()
        s = _session = Session(sw.index, sw.src, t)
    old = s.key
    rgb = attrs.to_u8(sw.color).tolist()
    if s.write(rgb):
        recolored(old, s.key)
        table.mark_own(p.mesh.session_uid for p in s.parts)
        table.mark_dirty()
        undo.touch("VertX Recolor")  # Blender 5.2 records no undo step for a property edit in Edit Mode
    if s.key != table.pack(*rgb):  # an R, G, B or A layer took part of the colour: show what it shows
        _filling = True
        try:
            sw.color = [c / 255 for c in channels.result(rgb, s.parts[0].mode)]
        finally:
            _filling = False


def refill(t):
    """Make the swatch collection match the table (called after each rebuild); only touches what differs.

    The slot being edited by an open picker is pinned: the picker is bound to that slot, so it keeps its place and
    colour until an outside change ends the session (then everything is re-sorted)."""
    global _filling, _session, _slots, _shown
    swatches = bpy.context.window_manager.vertx_swatches
    entries = list(t.entries)
    pin = None
    if _session is not None and _session.valid() and _session.index < len(swatches):
        e = t.entry(_session.key)
        if e is not None:
            pin = _session.index
            entries.remove(e)
            # A merge can shorten the list below the pinned slot. Blender closes a picker whose item is removed, so
            # spare slots (kept, not drawn) fill the gap.
            entries += [None] * (pin - len(entries))
            entries.insert(pin, e)
            if e.count != _session.count:  # merged with another colour: the next edit must resolve all its corners
                _session = None
    elif _session is not None:
        _session = None
    keep = len(entries)
    _filling = True
    try:
        while len(swatches) > keep:
            swatches.remove(len(swatches) - 1)
        while len(swatches) < keep:
            swatches.add()
        for i, sw in enumerate(swatches):
            if sw.index != i:
                sw.index = i
            e = entries[i]
            if e is None:
                continue
            if i != pin and (sw.src != e.key or key_of(sw) != e.key):
                sw.color = [c / 255 for c in e.rgb]
            sw.src = e.key
    finally:
        _filling = False
    _slots = {e.key: i for i, e in enumerate(entries) if e is not None}
    _shown = sorted(_slots.values())


def shown(swatches):
    """Indices of the swatches to draw, in order: every one but the spare slots of a pinned list."""
    return [i for i in _shown if i < len(swatches)]


def top(t):
    """(key, selected corners) of the colour with the most selected corners, and the selected corners of all colours;
    None while nothing is selected."""
    e = max(t.entries, key=lambda e: e.selected, default=None)
    return (e.key, e.selected, sum(x.selected for x in t.entries)) if e is not None and e.selected else None


def where(t):
    """The listed meshes and their layers, which the Active colour belongs to."""
    return tuple((k, s.layer) for k, s in t.listed.items())


def active_swatch(swatches):
    """The swatch of the Active row (v3.5.3's "Active Color"). It moves to the colour with the most selected corners
    whenever that colour or the counts change (a selection, Set Color, HSV Adjust); Select By Color sets the clicked
    colour (`pick`); editing its swatch carries it along (`recolored`); it is kept while nothing is selected. Before any
    selection, and if its colour is gone, the first swatch (as v3.5.3 after Refresh), which then stays the Active one.
    None only without swatches."""
    global _active, _top
    table.check_signature()  # a select mode switch by key comes without any depsgraph update
    t = table.peek()
    if t is None:
        return None
    here = where(t)
    if _active is not None and _active[0] != here:  # another file, layer or object: forget the old one
        _active = _top = None
    now = top(t)
    if now is not None and now != _top:
        _active, _top = (here, now[0]), now
    if (_active is None or _active[1] not in _slots) and _slots:
        _active = here, min(_slots, key=_slots.get)
    i = _slots.get(_active[1]) if _active else None
    return swatches[i] if i is not None and i < len(swatches) else None


def pick(t, key):
    """Select By Color: the clicked colour becomes the Active one (`t`: selection counts re-read after the click)."""
    global _active, _top
    _active, _top = (where(t), key), top(t)


def recolored(old, new):
    """A swatch edit renamed colour `old` to `new`: the Active row stays on that swatch."""
    global _active, _top
    if _active is not None and _active[1] == old:
        _active = (_active[0], new)
    if _top is not None and _top[0] == old:
        _top = (new, *_top[1:])


def reset(*_):
    """Forget the live session and the Active colour (unregister, file load). The slots stay: on load they come
    from the load's own rescan, which runs first."""
    global _session, _active, _top
    _session = _active = _top = None
