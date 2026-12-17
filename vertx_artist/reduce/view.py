"""Show Color Space: a "Color Space" collection in the scene, its eye closed in every view layer (no viewport shows it
until one isolates it through Local Collections), holding three objects far below the scene (OFFSET: objects right in
the Scene Collection, which Local Collections cannot hide, fall outside that viewport's view or clipping). The dots:
every colour in scope a point in the RGB cube or the HSV cylinder of the Manual settings, a triangle of size zero
(nothing to see: what Blender's selection tools pick); the colours compressed by the sliders, the greys
(group.is_grey) where they are. The colours, drawn in front: at every dot a tiny double pyramid in its colour, sized
by its log usage. The groups, behind them (X-Ray mixes the colours of faces one behind the other, but only among the
objects in front, or among the others): in Edit Mode at every dot an orange double pyramid a little (RING) bigger than
its colour, shown only while the dot is picked (a ring around it); and (hidden with Show Groups off) each group's
colour (the one Cluster gives the whole group) marked at its dot by a small double pyramid in that plain colour, and a
line to it from every representative of the grouping (a few hundred at most per set: one line per colour would be a
hairball). Always drawn: the space's outline, compressed by the sliders as the colours are (so their dots always lie
within it), and the grey limit's thin inner outline, never compressed (a cylinder in HSV, the cone of that saturation
in RGB). Lines and outlines are thin black tubes (WIDTH): real faces, drawn with the viewport's overlays off. No
object is selectable or rendered.

The dots' mesh is the whole state: it stores the colours it shows (`vx_keys`, `vx_counts`), the settings it was laid
out with (`vx_layout`) and each vertex's colour (`vx_key`), so undo, redo and a reload need nothing else. It follows
the scope: after every rescan (and re-read selection) with colours in scope it takes them; with none (Object Mode,
nothing selected) it keeps the last ones. The sliders move the dots in place; new colours or another space rebuild the
meshes.

Picking points (Edit Mode only): `join()` puts the dots into the Edit Mode session of the meshes, so Blender's own
selection tools pick them in the viewport that isolates them (each viewport's tools act on the objects it shows: the
meshes' selection stays). That viewport shows X-Ray at just under full opacity: Blender's box, circle and lasso then
select through (hidden and overlapping points too), the colours in front look as without it; its overlays are off, so
Edit Mode draws no marks over the colours (the rings show what is picked). A dot's three vertices
share one place, so those take a dot whole or not at all; a click takes one vertex (vertex select mode) or one edge,
and `whole()` completes it right after (see there). While they are in Edit Mode every write goes through their edit
mesh: the sliders move the vertices (the selection stays as it is), new colours rebuild it with the same colours
picked. Leaving Edit Mode takes them out with the meshes. The colours and the groups never enter Edit Mode.
"""
import bmesh
import bpy
import numpy as np

from ..colors import live
from ..core import attrs, table, undo
from . import group, model

MARK = attrs.SPACE   # on the collection and its meshes
NAME = "Color Space"
LAYER = "Color"
KEY = "vx_key"  # the dots' colour on each of their vertices
RING = 0.012  # a picked dot's orange ring: its radius is this much more than its colour's, however small the dot
WIDTH = 0.003  # the lines' and outlines' tubes: their radius (about a pixel across at the viewport's first zoom)
PICK = (1.0, 0.262, 0.0)  # the ring's linear colour (sRGB 255, 140, 0: Blender's selection orange)
SIZE = 0.45  # the most used colour's dot radius is SIZE / n ** 0.4 for n colours, within 0.012-0.0375 (the space is 2
            # units wide); the least used one's a third of that; a group's mark is twice the former, 0.0375 at least
OFFSET = (0.0, 0.0, -2000.0)  # where the objects sit: beyond a viewport's default clipping (1000) from the scene
OCT_V = np.array([(1, 0, 0), (0, 1, 0), (-1, 0, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)], np.float32)
OCT_F = np.array([(0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4), (1, 0, 5), (2, 1, 5), (3, 2, 5), (0, 3, 5)], np.int32)
MARKS = 2 * group.REPS  # room for a mark per group and a line per representative (at most REPS per set)


def _frame(space):
    """(points in the space's own coordinates (group.coords), edges between them: drawn as tubes) outlining the space:
    the cube's twelve edges, or the cylinder's two rims (once around from the hue it opens at, which the caller adds),
    two more at no saturation (the hole that compressing saturation towards a midpoint above 0 leaves), its axis, and
    the edges of the mouth that compressing hue opens, from each rim's ends to the axis (their inner points last)."""
    if space == 'RGB':
        p = np.array([(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)], np.float64)
        e = [(a, b) for a in range(8) for b in range(a + 1, 8) if bin(a ^ b).count("1") == 1]
        return p, np.array(e, np.int32)
    n = 48
    h, one = np.arange(n + 1) / n, np.ones(n + 1)
    p = np.r_[np.c_[h, one, 0 * one], np.c_[h, one, one], np.c_[h, 0 * one, 0 * one], np.c_[h, 0 * one, one],
              [(0, 0, 0), (0, 0, 1)],
              [(0, 0, 0), (1, 0, 0), (0, 0, 1), (1, 0, 1)]]
    top, axis = n + 1, 4 * (n + 1)
    e = [(r + i, r + i + 1) for r in range(0, axis, n + 1) for i in range(n)] + [(axis, axis + 1)]
    e += [(0, axis + 2), (n, axis + 3), (top, axis + 4), (top + n, axis + 5)]
    return p, np.array(e, np.int32)


def _limit(space, t):
    """(points in the space's own coordinates, edges between them) outlining the greys of saturation up to `t`: in HSV a
    cylinder of radius t (two rims and four upright lines), in RGB the cone of that saturation from black to the six
    points around white where it leaves the cube (on its faces, at 1 and 1 - t)."""
    if space == 'RGB':
        a, b = 1.0, 1 - t
        p = np.array([(0, 0, 0), (a, b, b), (a, a, b), (b, a, b), (b, a, a), (b, b, a), (a, b, a)], np.float64)
        e = [(0, i) for i in range(1, 7)] + [(i, i % 6 + 1) for i in range(1, 7)]
        return p, np.array(e, np.int32)
    n = 48
    h, one = np.arange(n) / n, np.ones(n)
    p = np.r_[np.c_[h, t * one, 0 * one], np.c_[h, t * one, one]]
    e = [(r + i, r + (i + 1) % n) for r in (0, n) for i in range(n)] + [(i, n + i) for i in range(0, n, n // 4)]
    return p, np.array(e, np.int32)


def find(scene=None):
    """The scene's Color Space collection, or None."""
    for c in (scene or bpy.context.scene).collection.children:
        if c.get(MARK):
            return c
    return None


def _object(scene, prop):
    c = find(scene)
    return next((o for o in c.objects if o.type == 'MESH' and prop in o.data), None) if c else None


def mesh(scene=None):
    """The dots' mesh, or None when the Color Space is not shown."""
    ob = _object(scene, "vx_keys")
    return ob.data if ob else None


def dots_object():
    return _object(None, "vx_keys")


def marks_object():
    return _object(None, "vx_marks")


def cores_object():
    return _object(None, "vx_cores")


def marks(scene=None):
    """The groups' mesh (marks, lines, outline), or None."""
    ob = _object(scene, "vx_marks")
    return ob.data if ob else None


def shown():
    return find() is not None


def _remove(ob):
    me = ob.data
    bpy.data.objects.remove(ob)
    if me is not None and me.users == 0:
        bpy.data.meshes.remove(me)


def show():
    """Add the Color Space collection with its objects, laid out from the colours in scope. Leftover objects of an
    earlier one (its collection deleted in the Outliner leaves them in the Scene Collection) go first, not those of
    another scene's."""
    kept = {o for c in bpy.data.collections if c.get(MARK) for o in c.objects}
    for ob in [o for o in bpy.data.objects if o.type == 'MESH' and MARK in o.data and o not in kept]:
        _remove(ob)
    _activated[0] = ()
    scene = bpy.context.scene
    coll = bpy.data.collections.new(NAME)
    coll[MARK] = True
    coll.hide_select = coll.hide_render = True
    scene.collection.children.link(coll)
    for vl in scene.view_layers:
        lc = next((x for x in vl.layer_collection.children if x.collection == coll), None)
        if lc is not None:
            lc.hide_viewport = True  # the eye: only a viewport isolating it shows it
    for name, prop in ((NAME, "vx_keys"), (NAME + " Colors", "vx_cores"), (NAME + " Groups", "vx_marks")):
        me = bpy.data.meshes.new(name)
        me[prop] = []
        me[MARK] = True
        ob = bpy.data.objects.new(name, me)
        ob.hide_select = ob.hide_render = True
        ob.location = OFFSET
        ob.show_in_front = prop == "vx_cores"  # the colours over everything else (X-Ray mixes only within a pass)
        coll.objects.link(ob)
    _store(mesh(), np.zeros(0, np.uint32), np.zeros(0, np.int64))


def hide():
    """Remove the Color Space with its data; viewports isolating it show everything again. Dots in Edit Mode leave it
    first (with the meshes, which then enter it again, as they were)."""
    scene = bpy.context.scene
    coll = find()
    for win, area in _areas():
        if win.scene == scene and isolated(win, area):
            isolate(win, area, False)
    edit = joined()
    if edit:
        bpy.ops.object.mode_set(mode='OBJECT')
    for ob in list(coll.objects):
        _remove(ob)
    bpy.data.collections.remove(coll)
    _moved.clear()
    if edit:
        with table.no_view():  # (as join())
            bpy.ops.object.mode_set(mode='EDIT')


def joined():
    """The dots are in Edit Mode: their points can be picked."""
    ob = dots_object()
    return ob is not None and ob.mode == 'EDIT'


def join():
    """Put the dots into the Edit Mode session of the meshes (Edit Mode on a mesh, the Color Space shown): Edit Mode is
    left and entered again with the dots selected, selectable and their collection's eye open for that moment. The
    active object, the selected objects, the meshes' selection and the select mode stay as they were."""
    ob, coll = dots_object(), find()
    lc = next(x for x in bpy.context.view_layer.layer_collection.children if x.collection == coll)
    bpy.ops.object.mode_set(mode='OBJECT')
    coll.hide_select = ob.hide_select = lc.hide_viewport = False
    ob.select_set(True)
    with table.no_view():  # every selected mesh, whichever viewport the mouse is over (the dots' shows no mesh)
        bpy.ops.object.mode_set(mode='EDIT')
    ob.select_set(False)
    coll.hide_select = ob.hide_select = lc.hide_viewport = True
    refresh()  # (the rings)


def picked():
    """Sorted colours of the dots picked in Edit Mode; none outside Edit Mode."""
    me = mesh()
    if me is None or not me.is_editmode:
        return np.zeros(0, np.uint32)
    return _picked(bmesh.from_edit_mesh(me))


def _picked(bm):
    lay = bm.verts.layers.int.get(KEY)
    if lay is None:
        return np.zeros(0, np.uint32)
    return np.unique(np.fromiter((f.verts[0][lay] for f in bm.faces if f.select), np.uint32))


def whole():
    """Complete the dots a click picked in part, in their edit mesh: in vertex select mode a dot with one vertex
    selected is picked (a click took it), with two not (a click took one away, Shift or Ctrl); in edge or face select
    mode a dot with any vertex selected is picked (a click takes an edge; Blender never lets a triangle's edge go while
    its other two hold the vertices). Box, circle, lasso, (de)select all and invert take every dot whole. The rule looks
    at the selection alone, so a click step loaded again by undo or redo completes the same way. -> whether anything
    changed."""
    me = mesh()
    if me is None or not me.is_editmode or me.total_vert_sel == 3 * me.total_face_sel:  # (every dot whole)
        return False
    vert = bpy.context.tool_settings.mesh_select_mode[0]
    bm = bmesh.from_edit_mesh(me)
    for f in bm.faces:
        n = sum(v.select for v in f.verts)
        if 0 < n < 3:
            f.select_set(n == 1 or not vert)
    bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)
    return True


_count = [None]  # number of dots picked, for the panel: worked out again after the dots' mesh changed


def picked_count():
    if _count[0] is None:
        _count[0] = len(picked())
    return _count[0]


_activated = [()]  # the picked colours the panel's Active Color was last set for


def activate(t):
    """After a pick: the panel's Active Color (Adjust Object Colors) becomes the most used of the picked colours, as it
    is the most used of a mesh selection's. Waits for a table that lists it (after Set Color: the next rescan)."""
    now = tuple(picked().tolist()) if joined() else ()
    if now == _activated[0] or t is None:
        return
    if now:
        keys, counts = _keys(mesh()), _counts(mesh())
        key = int(keys[np.argmax(np.where(np.isin(keys, now), counts, -1))])
        if t.entry(key) is None:
            return
        live.pick(t, key)
    _activated[0] = now


_moved = {}  # colours renamed by swatch edits since the dots last took the colours in scope: old key -> key now


def renamed(old, new):
    """A swatch edit (colors/live.py): the point of that colour stays picked under its new colour (`follow`)."""
    if joined():
        was = next((k for k, v in _moved.items() if v == old), old)
        _moved[was] = new


def assigned(old, new):
    """After Set Color on picked points: the dots of the colours `old` become the dots of the colours `new` (one, unless
    meshes whose layers show it differently are edited together), the only ones picked."""
    me = mesh()
    keys, counts = _keys(me), _counts(me)
    hit = np.isin(keys, old)
    merged, at = np.unique(np.r_[keys[~hit], new], return_inverse=True)
    each = np.full(len(new), counts[hit].sum() / len(new))  # (the rescan that follows counts them)
    _store(me, merged.astype(np.uint32), np.bincount(at.ravel(), np.r_[counts[~hit], each]).astype(np.int64))
    refresh(new)


def follow(t):
    """After a rescan / re-read selection: take the colours in scope (none: keep the last ones), lay out again if
    anything changed."""
    me = mesh()
    if me is None:
        put_back()
        return
    keys, counts = model.source(t)
    if len(keys) and not (np.array_equal(keys, _keys(me)) and np.array_equal(counts, _counts(me))):
        chosen = [_moved.get(k, k) for k in picked().tolist()] if _moved else None
        _store(me, keys, counts)
        refresh(chosen)
        if chosen is not None:
            _activated[0] = tuple(picked().tolist())  # (Active Color is on the edited swatch: it stays)
        _moved.clear()
    elif me.get("vx_layout") != _layout_tag():
        refresh()
    activate(t)


def refresh(chosen=None):
    """Lay the dots out for the current Manual settings: every colour at its place; each group's colour marked by a
    larger dot, a line to it from every representative of the grouping (Show Groups on); the space's outline
    compressed as the colours are, the grey limit's outline as it is (none
    with Separate Greys off). In Edit Mode, when the dots' edit mesh is
    rebuilt, the colours `chosen` are the picked ones (None: those picked now)."""
    me = mesh()
    if me is None:
        return
    gm, cm = marks(), cores_object().data
    s = bpy.context.scene.vertx_reduce
    keys, counts = _keys(me), _counts(me)
    n = len(keys)
    edit = me.is_editmode
    rebuilt = not edit and len(me.polygons) != n
    if rebuilt:
        _triangles(me, n)
    fresh = len(cm.polygons) != 8 * n
    if fresh:
        _octahedra(cm, n)
    (fp, fe), (lp, le) = _frame(s.space), _limit(s.space, s.grey_limit / 100)
    edges = np.r_[np.arange(2 * MARKS).reshape(-1, 2), le + 2 * MARKS, fe + 2 * MARKS + len(lp)]
    nr = n if edit else 0  # rings: Edit Mode only (nothing is picked otherwise)
    if len(gm.polygons) != 8 * (MARKS + nr) + 6 * len(edges):
        _build_marks(gm, nr, len(edges))
    new_keys = not me.get("vx_layout") or rebuilt  # (`_store` clears it: the dots' colours change only then)
    me["vx_layout"] = _layout_tag()
    _count[0] = None
    if not n:
        return
    rgb = group.unpack(keys)
    g = model.manual(keys, counts, s)
    world = _world(g.pts, s.space)
    big = np.clip(SIZE / n ** 0.4, 0.012, 0.0375)
    r = big * (1 + 2 * np.log1p(counts) / np.log1p(counts.max())) / 3
    world, r = world.astype(np.float32), r.astype(np.float32)  # (foreach_set: float32 is ~100x faster)
    pos = np.repeat(world, 3, axis=0)
    if edit:
        sel = _edit_write(me, keys, pos, new_keys, chosen)
    else:
        sel = np.zeros(n, bool)
        me.attributes["position"].data.foreach_set("vector", pos.ravel())
        if new_keys:
            me.attributes[KEY].data.foreach_set("value", np.repeat(keys.astype(np.int32), 3))
        me.update()
    cm.attributes["position"].data.foreach_set("vector", (world[:, None] + OCT_V[None] * r[:, None, None]).ravel())
    if new_keys or fresh:
        _colour(cm, _linear(rgb))
    cm.update()
    picks, reps, rep_pick = g.picks, g.reps, g.rep_pick
    if not s.show_groups:
        picks, reps, rep_pick = picks[:0], reps[:0], rep_pick[:0]
    k = len(picks)
    mk = np.zeros((MARKS, 6, 3), np.float32)  # (unused: size zero at 0)
    mk[:k] = world[picks][:, None] + OCT_V[None] * max(2 * big, 0.0375)
    lines = np.zeros((MARKS, 2, 3))
    lines[:len(reps), 0] = _world(reps, s.space)
    lines[:len(reps), 1] = world[rep_pick]
    if s.space == 'HSV':
        fp[:, 0] += g.cut
        if not s.hue:
            fp[-4:, 1] = 1  # closed: no mouth, its edges shrink to nothing
    comp = np.tile(s.comp(), (len(fp), 1))
    if s.space == 'HSV':
        comp[-6:-4, 1] = 0  # (the axis stays in the middle)
    outline = _world(group.place(fp, s.space, comp, g.target), s.space)
    inner = _world(group.place(lp, s.space, (0, 0, 0), g.target), s.space)
    if not s.separate_greys:
        inner[:] = 0  # (no limit: its tubes have size zero)
    pts = np.r_[lines.reshape(-1, 3), inner, outline]
    rings = _rings(world, r, sel) if edit else np.zeros((0, 3), np.float32)
    gm.attributes["position"].data.foreach_set("vector", np.r_[mk.reshape(-1, 3), rings, _tubes(pts, edges)].ravel())
    mc = np.zeros((MARKS, 3), np.float32)
    mc[:k] = _linear(rgb)[picks]
    _colour(gm, np.r_[mc, np.tile(np.float32(PICK), (nr, 1))])  # (the tubes: black)
    gm.update()


def _rings(world, r, sel):
    """Vertex positions of the dots' rings: RING bigger than their colours when picked (`sel`), of size zero
    otherwise."""
    return (world[:, None] + OCT_V[None] * ((r + RING) * sel)[:, None, None]).reshape(-1, 3)


def _tubes(pts, edges):
    """Vertex positions of a thin three-sided tube (WIDTH) along each edge between points `pts`: three around its
    first end, then three around its other end. An edge of length zero has a tube of size zero."""
    a, b = pts[edges[:, 0]], pts[edges[:, 1]]
    d = b - a
    n = np.linalg.norm(d, axis=1, keepdims=True)
    d = np.divide(d, n, out=np.zeros_like(d), where=n > 0)
    ref = np.where(np.abs(d[:, 2:3]) < 0.9, [[0.0, 0.0, 1.0]], [[1.0, 0.0, 0.0]])
    u = np.cross(d, ref)
    u /= np.maximum(np.linalg.norm(u, axis=1, keepdims=True), 1e-12)
    v = np.cross(d, u)
    ang = 2 * np.pi * np.arange(3) / 3
    off = WIDTH * (np.cos(ang)[None, :, None] * u[:, None] + np.sin(ang)[None, :, None] * v[:, None])
    off *= (n > 0)[:, :, None]
    return np.concatenate([a[:, None] + off, b[:, None] + off], 1).astype(np.float32).reshape(-1, 3)


def rings():
    """After the dots' selection may have changed (Edit Mode): every picked dot's ring shown, the others' hidden."""
    me = mesh()
    if me is None or not me.is_editmode:
        return
    cm, gm = cores_object().data, marks()
    bm = bmesh.from_edit_mesh(me)
    n = len(bm.faces)
    if not n or len(cm.polygons) != 8 * n or len(gm.polygons) < 8 * (MARKS + n):
        return
    sel = np.fromiter((f.select for f in bm.faces), bool, n)
    core = np.empty(18 * n, np.float32)
    cm.attributes["position"].data.foreach_get("vector", core)
    core = core.reshape(n, 6, 3)
    world = core.mean(1)
    co = np.empty(3 * len(gm.vertices), np.float32)
    gm.attributes["position"].data.foreach_get("vector", co)
    co = co.reshape(-1, 3)
    co[6 * MARKS:6 * (MARKS + n)] = _rings(world, core[:, 0, 0] - world[:, 0], sel)
    gm.attributes["position"].data.foreach_set("vector", co.ravel())
    gm.update()


def _colour(me, lin):
    """Every double pyramid of the mesh (its first vertices) in its linear colour; the vertices after them black."""
    col = np.zeros((len(me.vertices), 4), np.float32)
    col[:, 3] = 1
    col[:6 * len(lin), :3] = np.repeat(lin, 6, axis=0)
    me.color_attributes[LAYER].data.foreach_set("color", col.ravel())


def _edit_write(me, keys, pos, new_keys, chosen):
    """The dots in Edit Mode: their vertices moved (the selection stays), or with new colours (or vertices deleted by
    hand) their edit mesh rebuilt through a mesh made as in Object Mode, the colours `chosen` picked (None: those
    picked now). -> which dots are picked."""
    bm = bmesh.from_edit_mesh(me)
    n = len(keys)
    if not new_keys and len(bm.verts) == 3 * n and len(bm.faces) == n:
        for v, co in zip(bm.verts, pos.tolist()):
            v.co = co
        bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)  # (same faces: same triangles)
        return np.fromiter((f.select for f in bm.faces), bool, n)
    if chosen is None:
        chosen = _picked(bm)
    sel = np.isin(keys, chosen)
    with bpy.data.temp_data() as data:  # (not in the file: see core/attrs.py snapshot)
        tmp = data.meshes.new("vx_tmp")
        _triangles(tmp, n)
        tmp.attributes["position"].data.foreach_set("vector", pos.ravel())
        tmp.attributes[KEY].data.foreach_set("value", np.repeat(keys.astype(np.int32), 3))
        tmp.vertices.foreach_set("select", np.repeat(sel, 3))
        ev = np.empty(2 * len(tmp.edges), np.int32)
        tmp.edges.foreach_get("vertices", ev)
        tmp.edges.foreach_set("select", sel[ev[::2] // 3])
        tmp.polygons.foreach_set("select", sel)
        bm.clear()
        bm.from_mesh(tmp)
    bmesh.update_edit_mesh(me, loop_triangles=True, destructive=True)
    return sel


def _world(pts, space):
    """Positions in the space (group.place) -> object coordinates: both spaces 2 units wide and high, centred on the
    origin."""
    if space == 'RGB':
        return (pts - 0.5) * 2
    return np.c_[pts[:, :2], (pts[:, 2] - 0.5) * 2]


def _layout_tag():
    s = bpy.context.scene.vertx_reduce
    return repr((s.key(), s.show_groups, mesh().is_editmode))


def _linear(rgb):
    f = rgb / 255.0
    return np.where(f <= 0.04045, f / 12.92, ((f + 0.055) / 1.055) ** 2.4).astype(np.float32)


def _keys(me):
    return np.array(me.get("vx_keys", ()), np.uint32)


def _counts(me):
    return np.array(me.get("vx_counts", ()), np.int64)


def _store(me, keys, counts):
    me["vx_keys"] = keys.tolist()
    me["vx_counts"] = counts.tolist()
    me["vx_layout"] = ""


def _octahedra(me, n, tubes=0):
    """Topology for n double pyramids (6 vertices each), then `tubes` thin three-sided tubes (6 vertices and 6
    triangles each: _tubes()); positions are set by refresh()."""
    side = np.array([(0, 1, 4), (0, 4, 3), (1, 2, 5), (1, 5, 4), (2, 0, 3), (2, 3, 5)], np.int32)
    me.clear_geometry()
    me.vertices.add(6 * (n + tubes))
    me.loops.add(24 * n + 18 * tubes)
    me.polygons.add(8 * n + 6 * tubes)
    me.polygons.foreach_set("loop_start", np.arange(0, 24 * n + 18 * tubes, 3, dtype=np.int32))
    me.loops.foreach_set("vertex_index", np.r_[
        (OCT_F[None] + 6 * np.arange(n, dtype=np.int32)[:, None, None]).ravel(),
        (side[None] + 6 * (n + np.arange(tubes, dtype=np.int32))[:, None, None]).ravel()])
    me.update(calc_edges=True)
    if LAYER in me.color_attributes and me.color_attributes[LAYER].domain != 'POINT':  # (an earlier build's)
        me.color_attributes.remove(me.color_attributes[LAYER])
    if LAYER not in me.color_attributes:
        me.color_attributes.new(LAYER, 'FLOAT_COLOR', 'POINT')  # (no vertex is shared: a colour per vertex)
    me.color_attributes.active_color = me.color_attributes[LAYER]


def _triangles(me, n):
    """The dots' topology: n triangles (their vertices share a place: refresh()), nothing picked, and `vx_key`."""
    me.clear_geometry()
    me.vertices.add(3 * n)
    me.loops.add(3 * n)
    me.polygons.add(n)
    me.polygons.foreach_set("loop_start", np.arange(0, 3 * n, 3, dtype=np.int32))
    me.loops.foreach_set("vertex_index", np.arange(3 * n, dtype=np.int32))
    me.update(calc_edges=True)
    for seq in (me.vertices, me.edges, me.polygons):  # nothing picked when they enter Edit Mode
        seq.foreach_set("select", np.zeros(len(seq), bool))
    if KEY not in me.attributes:
        me.attributes.new(KEY, 'INT', 'POINT')


def _build_marks(me, n, e):
    """The groups' topology: MARKS marks, the n dots' rings, then `e` tubes (the lines, the grey limit's outline, the
    space's outline)."""
    _octahedra(me, MARKS + n, e)


# --- the viewport button ------------------------------------------------------------------------------------------

def _areas():
    """(window, area) of every 3D View."""
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                yield win, area


def _override(win, area):
    return bpy.context.temp_override(window=win, area=area, region=next(r for r in area.regions if r.type == 'WINDOW'))


def _layer_collection(win):
    coll = find(win.scene)
    return next((x for x in win.view_layer.layer_collection.children if x.collection == coll), None)


def isolated(win, area):
    """The viewport shows the Color Space through its Local Collections."""
    lc = _layer_collection(win)
    if lc is None or not area.spaces.active.use_local_collections:
        return False
    with _override(win, area):
        return lc.visible_get()  # with a 3D View in the context: that view's local visibility


# Dots in their true colours (VERTEX: "Attribute"); X-Ray just under full opacity: Edit Mode's box, circle and lasso
# select through (Blender takes exactly 1 as X-Ray off), the colours, alone in front, look as without it; overlays off:
# no grid, and none of Edit Mode's black vertex and face marks over the colours (selecting works the same without them;
# the outlines and lines are real geometry).
SHADING = dict(type='SOLID', light='FLAT', color_type='VERTEX', show_xray=True, xray_alpha=0.999, show_overlays=False)
DEFAULT = dict(type='SOLID', light='STUDIO', color_type='MATERIAL', show_xray=False, xray_alpha=0.5,
               show_overlays=True)  # Blender's own solid shading, overlays on
OVERLAY = ("show_overlays",)  # (the viewport's overlay settings among them)
VIEW = ("view_location", "view_distance", "view_rotation", "view_perspective")
_saved = {}  # SpaceView3D pointer -> its shading and view before it isolated the Color Space (in memory only)


def put_back(*_):
    """When the scene's Color Space is gone (Ctrl+Z, deleted by hand), every viewport that isolated it shows
    everything again with its shading and view (after rescans and depsgraph updates; nothing to do mostly)."""
    if not _saved or shown():
        return
    for win, area in _areas():
        space = area.spaces.active
        if win.scene == bpy.context.scene and space.as_pointer() in _saved and space.use_local_collections:
            isolate(win, area, False)


def reset(*_):
    """Another file was loaded, or the add-on is going: a viewport left isolated is put back, the rest forgotten."""
    put_back()
    for x in (_saved, _moved):
        x.clear()
    _count[0] = _mode[0] = None
    _activated[0], _active[0] = (), ""


_active = [""]  # name of the last active object that is not the dots


def keep_active(*_):
    """Blender's click select makes the object of the clicked element active: when that is the dots, the object
    active before is again (or another mesh in Edit Mode). Runs first after every evaluation, undo and redo, so the
    table never sees the dots active."""
    vl = bpy.context.view_layer
    act = vl.objects.active
    if act is None or act.type != 'MESH' or not attrs.is_space(act.data):
        _active[0] = act.name if act else ""
        return
    back = vl.objects.get(_active[0])
    if back is None or back.mode != act.mode:
        back = next(iter(table.edit_objects().values()), None)
    vl.objects.active = back


_mode = [None]  # the active object's mode at the last evaluation; None: not known (an undo or redo is going on)


def entering():
    """Edit Mode entered while the Color Space is shown (Tab; not by undo or redo): its points join right after, so
    that they can be picked without another click."""
    act = bpy.context.view_layer.objects.active
    was, _mode[0] = _mode[0], act.mode if act else None
    if was == 'OBJECT' and _mode[0] == 'EDIT' and table.edit_objects() and shown() and not joined():
        if not bpy.app.timers.is_registered(_join_now):
            bpy.app.timers.register(_join_now, first_interval=0)


def _join_now():
    if any(w.modal_operators for w in bpy.context.window_manager.windows):
        return 0.1
    ov = undo.view3d_override()
    if ov:
        with bpy.context.temp_override(**ov):
            if bpy.ops.vertx_artist.reduce_select_points.poll():
                bpy.ops.vertx_artist.reduce_select_points('EXEC_DEFAULT', True)
    return None


def restoring(*_):
    """Before an undo or a redo: what follows is no Tab, and swatch edits not yet taken over are moot."""
    _mode[0] = None
    _moved.clear()


def on_depsgraph(scene=None, depsgraph=None):
    """After every evaluation: keep_active(), entering(), put_back(); after a change of the dots' mesh (a pick)
    picks_changed()."""
    keep_active()
    entering()
    put_back()
    if _mode[0] == 'EDIT' and depsgraph is not None and joined():
        me = mesh()
        if any(isinstance(u.id, bpy.types.Mesh) and u.id.original == me for u in depsgraph.updates):
            picks_changed()


def picks_changed(*_):
    """After the dots' mesh changed, an undo or a redo (Edit Mode): dots picked in part completed (whole()), the rings
    shown, the panel's count worked out again."""
    if not joined():
        return
    whole()
    rings()
    _count[0] = None
    activate(table.peek())
    table.redraw()


def isolate(win, area, on):
    """Let the viewport show the Color Space alone (SHADING), looking at it; or everything again with the shading,
    overlays and view it had (after a reload nothing is remembered: Blender's default solid shading with overlays, the
    view as it is)."""
    space = area.spaces.active
    sh, r3d = space.shading, space.region_3d
    if not on:
        space.use_local_collections = False
        saved = _saved.pop(space.as_pointer(), DEFAULT)
        for k, v in saved.items():
            setattr(r3d if k in VIEW else space.overlay if k in OVERLAY else sh, k, v)
        return
    saved = {k: getattr(space.overlay if k in OVERLAY else sh, k) for k in SHADING}
    saved.update((k, getattr(r3d, k).copy() if k in ("view_location", "view_rotation") else getattr(r3d, k))
                 for k in VIEW)
    _saved[space.as_pointer()] = saved
    for k, v in SHADING.items():
        setattr(space.overlay if k in OVERLAY else sh, k, v)
    space.use_local_collections = True
    with _override(win, area):
        bpy.ops.object.hide_collection(collection_index=_index(win.view_layer, find(win.scene)), toggle=False,
                                       extend=False)
    r3d.view_location = OFFSET  # the space is centred on the objects' origin, 2 units wide
    r3d.view_distance = 4.5
    if r3d.view_perspective == 'CAMERA':
        r3d.view_perspective = 'PERSP'


def _index(vl, coll):
    """Index of the collection's layer collection as Hide Collection counts them (depth first, from 1)."""
    n = 0

    def walk(lc):
        nonlocal n
        for c in lc.children:
            n += 1
            if c.collection == coll:
                return n
            got = walk(c)
            if got:
                return got
        return 0
    return walk(vl.layer_collection)
