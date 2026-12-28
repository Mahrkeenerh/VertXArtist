"""Derived colour table: the distinct colours over every mesh in scope, each mesh on its own active colour layer.

Built from one `attrs.snapshot` per mesh and never patched: any colour / topology change marks it dirty and it is
rebuilt, by `get()` when something needs it now, otherwise once things go quiet (debounced timer); undo and redo
rebuild at once (their own depsgraph echo then costs one more rescan). A selection change only re-reads the
selection (by `get()` at once, else on the same quiet timer, for the panel's Active row): clicking around never costs
a full rescan. Colours are exact uint8 RGB packed as
`r | g << 8 | b << 16`. Meshes are identified by `session_uid`, never by name.

Scope (`objects()`): in Edit Mode every mesh being edited, in Object Mode every selected, visible mesh (linked library
meshes left out: they cannot be written; local view is not asked; never a gradient's path or the Color Space's dots,
which join the Edit Mode session for their points to be picked), each on its own active colour attribute (what solid
attribute shading shows and native tools edit), whatever its name; meshes whose active attribute is missing or not a
byte corner colour are skipped (`scope()`). In Object Mode the tools act on whole meshes: a scan has no selection,
hidden faces or corner vertices. A layer's mode (its channel tag and view toggle, core/channels.py) decides the colour
each corner is listed and matched by. Layer names the user switched off (stored per file on the Scene, see
`hidden_layers()`) stay scanned, for the tools that act on the selection, but are left out of the entries: the swatches,
Select By Color and the Active row.
"""
import colorsys
import time

import bmesh
import bpy
import numpy as np

from . import attrs, channels, watch

QUIET = 0.2    # rescan this long after the last change ...
FREEZE = 1.0   # ... but not while our own live edit (a picker drag) is this recent

rebuilt = []          # callbacks(table), called after every rebuild
reselected = []       # callbacks(table), called after the selection alone was re-read
_table = None
_dirty = True
_sel_dirty = False    # the selection changed since the last scan or re-read
_generation = 0       # bumped by anything that can invalidate loop references (see _on_depsgraph)
_sig = None           # (scope signature, select mode) seen last

# Own-write echo. A live write of ours reaches depsgraph_update_post on the next evaluation, after the write has
# returned (measured in the GUI: about 1 ms later, one geometry update for the mesh, also when several writes came
# first). Each write registers the meshes it touched; the first geometry update that lists such a mesh consumes the
# entry. An outside edit evaluated after that is therefore never taken for ours; only one evaluated together with
# our write (same main-loop pass) is. Known limit: with two view layers showing the mesh, the second depsgraph's
# echo counts as an outside edit (costs a loop re-resolve, never a wrong write).
_pending = {}         # mesh session_uid -> "write" | "select": changed by us, not yet seen by the depsgraph
_own_at = -1e9        # time of our last live write (UI pacing only, never correctness)


def pack(r, g, b):
    """uint8 RGB -> one int key."""
    return int(r) | int(g) << 8 | int(b) << 16


def unpack(key):
    """Int key -> (r, g, b)."""
    return key & 255, key >> 8 & 255, key >> 16


class Scan:
    """One mesh's colours: everything is a per-corner array in loop order."""
    __slots__ = ("key", "layer", "mode", "shape", "starts", "rgba", "packed", "cverts", "sel", "vis")

    def __init__(self, key, layer, mode, shape, starts, rgba, cverts, face_hide):
        self.key, self.layer, self.mode = key, layer, mode     # mesh session_uid; the layer's name and channels.mode
        self.shape = shape                                     # (vertices, edges, faces) when scanned
        self.starts = starts                                   # first corner of every face
        self.rgba = rgba                                       # (n, 4) uint8 as stored
        self.packed = channels.shown(rgba, mode).view("<u4").ravel()  # (n,) key of the colour shown per corner
        self.cverts = cverts                                   # (n,) vertex of each corner; None until a vertex mode needs it
        # (n,) corner of a visible face (hiding and revealing are geometry updates: they cost a rescan); None in Object
        # Mode
        self.vis = None if face_hide is None else ~np.repeat(face_hide, self.sizes())
        self.sel = None                                        # set by select(): (n,) bool, corners tools act on
                                                               # (None in Object Mode: every corner)

    def select(self, vert_sel, face_sel):
        """Per-corner selection from vertex / face flags. Vertex and edge select modes act on every corner of a
        selected vertex on a visible face (v3.5.3 also wrote the corners of hidden faces); face-only mode on the
        corners of selected faces (never hidden)."""
        if faces_mode():
            self.sel = np.repeat(face_sel, self.sizes())
        else:
            self.sel = vert_sel[self.cverts] & self.vis

    def sizes(self):
        """Corner count of every face."""
        return np.diff(np.append(self.starts, len(self.packed)))


class Entry:
    """One distinct colour: its key, corner count and selected-corner count over the listed scans."""
    __slots__ = ("key", "count", "selected")

    def __init__(self, key, count, selected):
        self.key, self.count, self.selected = key, count, selected

    @property
    def rgb(self):
        return unpack(self.key)

    @property
    def hsv(self):
        return colorsys.rgb_to_hsv(*(c / 255 for c in self.rgb))


class Table:
    """The scans of all meshes in scope; the distinct colours of the listed ones (layer not switched off), sorted by
    hue, saturation, value."""

    def __init__(self, scans, skipped, hidden):
        self.scans, self.skipped = scans, skipped               # {mesh key: Scan}; names of objects skipped
        self.layers = {}                                        # {layer name: meshes using it}
        for s in scans.values():
            self.layers[s.layer] = self.layers.get(s.layer, 0) + 1
        self.hidden = hidden & self.layers.keys()               # switched-off names in use here
        self.listed = {k: s for k, s in scans.items() if s.layer not in self.hidden}
        self.entries = [Entry(k, c, 0) for k, c in _group(self.listed.values()).items()]
        self.entries.sort(key=lambda e: e.hsv)  # hue, saturation, value: shades of one hue sit together
        self.gen = _generation  # if generation() moved since, mesh topology / edit state may differ from this table
        self._by_key = {e.key: e for e in self.entries}
        _count_selected(self)

    def show_layers(self):
        """The panel's layer list is shown: the meshes use several layer names, or the one they use is switched off
        (otherwise it could not be switched on again)."""
        return len(self.layers) > 1 or bool(self.hidden)

    def entry(self, key):
        return self._by_key.get(key)

    def corners(self, key, mesh_key):
        """Corner indices of one colour on one mesh."""
        return np.flatnonzero(self.scans[mesh_key].packed == key)


def edit_objects():
    """{mesh session_uid: object} for the meshes in Edit Mode (one object per mesh), gradient paths and the Color
    Space's dots left out (no colour tool works on them). Walks the view layer: `context.objects_in_mode_unique_data`
    does not exist inside depsgraph handlers."""
    vl = bpy.context.view_layer
    act = vl.objects.active
    if act is None or act.mode != 'EDIT':  # objects enter Edit Mode together with the active one
        return {}
    return {ob.data.session_uid: ob for ob in vl.objects
            if ob.mode == 'EDIT' and ob.type == 'MESH' and not (attrs.is_path(ob.data) or attrs.is_space(ob.data))}


def objects():
    """{mesh session_uid: object} the colour tools work on (one object per mesh), gradient paths and the Color Space
    left out: in Edit Mode the meshes being edited, in Object Mode the selected, visible meshes that are not linked
    from a library; none in other modes."""
    vl = bpy.context.view_layer
    act = vl.objects.active
    if act is not None and act.mode != 'OBJECT':
        return edit_objects()
    with no_view():
        return {ob.data.session_uid: ob for ob in vl.objects if selected(ob)}


def no_view():
    """Ask `visible_get` without a 3D View: with one it also counts that view's local view, and a timer has none, so
    the scope would differ between a panel and a rescan."""
    return bpy.context.temp_override(area=None, region=None, space_data=None)


def selected(ob):
    """Object Mode (inside `no_view`): a mesh the tools work on."""
    return (ob.type == 'MESH' and ob.select_get() and ob.visible_get() and ob.data.library is None
            and not (attrs.is_path(ob.data) or attrs.is_space(ob.data)))


def layer_of(ob):
    """Name of the layer the tools work on for this object (its active colour attribute, if usable), or None (also
    for a gradient's path)."""
    if ob is None or ob.type != 'MESH' or attrs.is_path(ob.data):
        return None
    attr = ob.data.color_attributes.active_color
    return attr.name if attr is not None and attrs.usable(attr) else None


def scope():
    """([(object, its layer name)] to scan, names of the objects skipped for having no usable active layer)."""
    objs, skipped = [], []
    for ob in objects().values():
        layer = layer_of(ob)
        if layer is None:
            skipped.append(ob.name)
        else:
            objs.append((ob, layer))
    return objs, skipped


def usable_in(context):
    """Edit or Object Mode with at least one mesh in scope whose active layer the tools can use (operator polls,
    panel). Fast path: the active object, as polls run for every button drawn."""
    act = context.active_object
    if layer_of(act) is not None:
        if context.mode == 'EDIT_MESH':
            return True
        if context.mode == 'OBJECT':
            with no_view():
                if selected(act):
                    return True
    return context.mode in ('EDIT_MESH', 'OBJECT') and any(layer_of(ob) is not None for ob in objects().values())


def hidden_layers():
    """Layer names switched off in the panel, stored on the scene (saved with the file)."""
    return frozenset(item.name for item in bpy.context.scene.vertx_hidden_layers)


def _flags(seq, name="select"):
    """Select (or hide) flags of a snapshot mesh's vertices or polygons as a bool array."""
    out = np.empty(len(seq), bool)
    seq.foreach_get(name, out)
    return out


def faces_mode():
    """Face select mode alone (no vertex or edge mode): the tools act on face corners only."""
    mode = bpy.context.tool_settings.mesh_select_mode
    return mode[2] and not (mode[0] or mode[1])


def _cverts(me):
    """Vertex index of every corner."""
    cv = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get("vertex_index", cv)  # 0.15 s on 2.49M corners: only read in vertex / edge mode
    return cv


def shape_of(bm):
    """(vertices, edges, faces) of an edit mesh: free to read, unlike its corner count."""
    return len(bm.verts), len(bm.edges), len(bm.faces)


def _scan(ob, layer):
    with attrs.snapshot(ob) as me:
        args = (ob.data.session_uid, layer, channels.mode(ob.data, layer), shape_now(me))
        rgba = attrs.colors_u8(me, layer)
        if not ob.data.is_editmode:  # Object Mode: whole meshes, nothing else to read
            return Scan(*args, None, rgba, None, None)
        scan = Scan(*args, attrs.starts_of(me), rgba, None if faces_mode() else _cverts(me),
                    _flags(me.polygons, "hide"))
        scan.select(_flags(me.vertices), _flags(me.polygons))
    return scan


def _group(scans):
    """Distinct colours with their corner counts over all scans: {key: count}."""
    out = {}
    for s in scans:
        keys, counts = np.unique(s.packed, return_counts=True)  # beats bincount over all 2^24 colours at any size
        for k, c in zip(keys.tolist(), counts.tolist()):
            out[k] = out.get(k, 0) + c
    return out


def _count_selected(t):
    """Set every entry's selected-corner count from the listed scans' selection."""
    keys = np.array(sorted(t._by_key), np.uint32)
    total = np.zeros(len(keys), np.int64)
    for s in t.listed.values():
        if s.sel is None:  # (Object Mode)
            continue
        total += np.bincount(np.searchsorted(keys, s.packed[s.sel]), minlength=len(keys))
    for k, n in zip(keys.tolist(), total.tolist()):
        t.entry(k).selected = n


def build():
    """Scan everything in scope now and return a new Table."""
    objs, skipped = scope()
    return Table({ob.data.session_uid: _scan(ob, layer) for ob, layer in objs}, skipped, hidden_layers())


def shape_now(me):
    """(vertices, edges, faces) of a mesh (an edit mesh's from its bmesh)."""
    return shape_of(bmesh.from_edit_mesh(me)) if me.is_editmode else (len(me.vertices), len(me.edges), len(me.polygons))


def matches(t):
    """The meshes in scope still have the shape `t` scanned. A table is only ever used against the live meshes after
    this check: a missed update must cost a rescan, never an exception or a write to the wrong corners."""
    objs = objects()
    return all(s.key in objs and shape_now(objs[s.key].data) == s.shape for s in t.scans.values())


def reselect(t):
    """Re-read only the selection of an up-to-date table (same topology and colours), straight from the edit
    meshes: no snapshot copy (2.49M corners: 0.03-0.06 s against 0.11-0.25 s through a snapshot)."""
    objs = edit_objects()
    faces = faces_mode()  # read only the flags this mode uses
    for s in t.scans.values():
        if s.sel is None:  # Object Mode: no selection
            continue
        if not faces and s.cverts is None:  # first vertex-mode use since the scan (made in face mode)
            with attrs.snapshot(objs[s.key]) as me:
                s.cverts = _cverts(me)
        bm = bmesh.from_edit_mesh(objs[s.key].data)
        s.select(None if faces else np.fromiter((v.select for v in bm.verts), bool, len(bm.verts)),
                 np.fromiter((f.select for f in bm.faces), bool, len(bm.faces)) if faces else None)
    _count_selected(t)
    for fn in list(reselected):
        fn(t)


# --- state ------------------------------------------------------------------------------------------------

def peek():
    """The last table, possibly stale. Never rescans."""
    return _table


def is_dirty():
    """The colours changed since the last scan (a selection change alone does not count)."""
    return _dirty


def generation():
    """Changes on every outside change to colours, topology, scope or edit state (not on selection): loop references
    and a pinned swatch slot (see colors.live.refill) are only good within one generation."""
    return _generation


def rescan(invalidate=False):
    """Rebuild now and refill everything derived from the table. `invalidate`: something other than our own live
    write changed the meshes (see generation())."""
    global _table, _dirty, _sel_dirty, _generation
    if invalidate:
        _generation += 1
    check_signature()  # a scope change must still end live sessions, even when this scan absorbs it
    _table = build()
    _dirty = _sel_dirty = False
    _debounce.cancel()  # nothing is left for the timer
    for fn in list(rebuilt):
        fn(_table)
    redraw()  # the layer list and skip line are module data: refilling the swatches may change no property
    return _table


def get():
    """A table that is current right now: rescans if anything changed, re-reads only the selection if only that did.

    Trusts the dirty flags, which the depsgraph handler sets when pending edits are evaluated. Operators are safe
    (Blender evaluates before running each operator, also back to back from a script); other callers must make sure
    nothing is left unevaluated."""
    global _sel_dirty
    check_signature()  # a select mode switch comes without any depsgraph update
    if _dirty or _table is None:
        return rescan()
    if not matches(_table):  # an edit went by unseen
        return rescan(invalidate=True)
    if _sel_dirty:
        reselect(_table)
        _sel_dirty = False
        redraw()  # counts are module data: no property change redraws the panel
    return _table


def mark_dirty(invalidate=False):
    """Rebuild soon. `invalidate`: the change did not come from our own live write."""
    global _dirty, _generation
    _dirty = True
    if invalidate:
        _generation += 1
    _debounce.call()


def mark_selection():
    """Only the selection changed: re-read it when something needs it, or once things go quiet."""
    global _sel_dirty
    _sel_dirty = True
    _debounce.call()


def _on_quiet():
    """Timer, once things are quiet: rescan if the colours changed (not while our own live edit is recent and nothing
    else changed them: a picker may still be open, keep the order of its swatches), else re-read the selection counts
    for the panel's Active row. Waits while a Grab or the like is running: a rescan would only stall it."""
    if watch.dragging():
        _debounce.call()
    elif _dirty and _table is not None and _table.gen == _generation and FREEZE > own_age():
        _debounce.call(FREEZE - own_age())
    elif _dirty or _sel_dirty:
        get()


_debounce = watch.Debounce(_on_quiet, QUIET)


def redraw():
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def mark_own(mesh_uids, kind="write"):
    """Call right after a change of ours to these meshes: "write" for a live write (swatch tick), "select" for a
    selection-only change (whose bmesh update the depsgraph reports as geometry)."""
    global _own_at
    for u in mesh_uids:
        if _pending.get(u) != "write":  # a write in the same pass outranks a selection
            _pending[u] = kind
    if kind == "write":
        _own_at = time.monotonic()


def own_age():
    """Seconds since our last live write."""
    return time.monotonic() - _own_at


def last_own_write():
    """When our last live write was (time.monotonic()): a new value with each one."""
    return _own_at


def _signature():
    """(what is in scope, select mode): neither has a depsgraph flag of its own. Scope: the active object and its
    mode, every mesh in scope with its layer and the layer's mode (tag and view), the switched-off layer names."""
    ctx = bpy.context
    act = ctx.view_layer.objects.active
    return ((act.session_uid if act else 0, act.mode if act else '',
             tuple(sorted((k, layer_of(ob) or '', channels.mode(ob.data, layer_of(ob) or ''))
                          for k, ob in objects().items())), hidden_layers()),
            tuple(ctx.tool_settings.mesh_select_mode))


def check_signature():
    """Mark what a scope / select mode change since the last look invalidates."""
    global _sig
    sig = _signature()
    old, _sig = _sig, sig
    if old is None or sig[0] != old[0]:
        mark_dirty(invalidate=True)
    elif sig[1] != old[1]:
        mark_selection()


def _on_depsgraph(scene, depsgraph):
    """Sort the updates of meshes in scope: our own writes, our own selections, outside edits, selection changes."""
    check_signature()
    watched = _table.scans if _table else ()
    outside = select = False
    for u in depsgraph.updates:
        me = u.id
        if not isinstance(me, bpy.types.Mesh):
            continue
        me = me.original  # updates carry evaluated copies, whose session_uid is 0
        if me.session_uid not in watched and (not me.is_editmode or attrs.is_path(me) or attrs.is_space(me)):
            continue
        if u.is_updated_geometry:
            kind = _pending.pop(me.session_uid, None)  # the echo of our own change, consumed
            if kind == "select":
                select = True  # our Select By Color: bmesh can only tag it as a geometry change
            elif kind is None:
                outside = True  # ("write": our live write, already marked dirty; loop references stay valid)
        elif u.is_updated_shading:  # an edit-mode selection change sets only this one
            select = True
    if outside:
        mark_dirty(invalidate=True)
    if select:
        mark_selection()


def _on_restore(*_):
    """Undo, redo, load: everything derived is suspect. Rescan at once, so the swatches never show colours of the
    previous state (a picker opened on one would edit another, a stale select button would pick the wrong colour)."""
    _pending.clear()  # nothing pending survives them
    # Its depsgraph echo follows as an outside change: the redo panel (undo + the operator again) sends both as one
    # update, so the echo cannot be told apart from an edit and costs a second rescan.
    rescan(invalidate=True)


def register():
    watch.subscribe("depsgraph_update_post", _on_depsgraph)
    for e in ("undo_post", "redo_post", "load_post"):
        watch.subscribe(e, _on_restore)


def unregister():
    global _table, _dirty, _sel_dirty, _sig, _own_at
    _debounce.cancel()
    rebuilt.clear()
    reselected.clear()
    _pending.clear()
    _table, _dirty, _sel_dirty, _sig, _own_at = None, True, False, None, -1e9
