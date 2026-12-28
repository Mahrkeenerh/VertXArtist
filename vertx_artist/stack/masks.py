"""Effect masks: where an effect applies. A mask is an ordinary colour layer (byte colour, face corner) of the stack's
meshes, named by the effect's `mask`; the effect applies by one channel of the layer (255: fully, 0: not; stack/build.py
reads it): its ALPHA, or for a layer tagged RGB or R its red, G its green, B its blue (`channel`, core/channels.py). A
mesh without the layer: not there.

The selection buttons write that channel of the effect's mask layer from the Edit Mode selection. An effect without a
mask first gets a new layer "Mask" ("Mask.001", ...; RGB white) and its `mask_made` set: the add-on deletes that layer
again with the effect or with Clear, unless the user has since picked a layer by hand (which clears the flag) or a stack
on those meshes uses it (`in_use`).
The corners a selection covers follow the colour tools (table.Scan.select): in vertex and edge select mode every corner
of a selected vertex on a visible face, in face select mode the corners of the selected faces. Hidden faces are never
on. The layer is created only on a mesh that gets some corner on, and never made the active or render layer.
"""
import bmesh
import numpy as np

from ..core import attrs, channels, table, watch
from . import members

NAME = "Mask"


def corner_selection(me):
    """(n_corners,) bool: the corners the selection of a snapshot mesh covers (see the module docstring)."""
    starts = attrs.starts_of(me)
    sizes = np.diff(np.append(starts, len(me.loops)))
    face = np.empty(len(me.polygons), bool)
    if table.faces_mode():
        me.polygons.foreach_get("select", face)
        return np.repeat(face, sizes)
    me.polygons.foreach_get("hide", face)
    vert = np.empty(len(me.vertices), bool)
    me.vertices.foreach_get("select", vert)
    cverts = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get("vertex_index", cverts)
    return vert[cverts] & ~np.repeat(face, sizes)


def _meshes(ng):
    """One object per mesh of the stack (linked duplicates share their mask), library meshes left out: what is written
    there is lost when the file is opened again."""
    return list({ob.data: ob for ob in members.members(ng) if ob.data.library is None}.values())


def _read(me, name):
    """(n_corners, 4) uint8 of a mask attribute on a snapshot mesh, None if the mesh lacks it."""
    attr = me.color_attributes.get(name)
    return attrs.colors_u8(me, name) if attr is not None and attrs.usable(attr) else None


def tag(ng, name):
    """The channel tag of the layer `name` on the first of the stack's meshes that has it (a tag set in the Color Layers
    panel is set on every mesh of the stack)."""
    me = next((ob.data for ob in members.members(ng) if name in ob.data.color_attributes), None)
    return channels.get(me, name) if me is not None else 'RGBA'


def channel(ng, name):
    """The channel (0-3) the stack's effects read of the mask layer `name`."""
    return channels.channel(tag(ng, name))


def _write(ob, name, values, old, ch=3, white=False):
    """Store (n_corners,) uint8 `values` in channel `ch` of the mask layer, only where it changed; `white`: the other
    channels become white too. `old`: the layer's (n_corners, 4) uint8 now, None to create it (white). A new colour
    attribute becomes the active and render one on a mesh that has none: those are kept."""
    me = ob.data
    keep = me.attributes.active_color_name, me.attributes.default_color_name
    white = white or old is None
    mask = tuple(white or i == ch for i in range(4))
    if me.is_editmode:
        bm = bmesh.from_edit_mesh(me)
        lay = attrs.loop_layer(bm, name) or bm.loops.layers.color.new(name)  # a new layer is white
        changed = np.arange(len(values)) if white else np.flatnonzero(values != old[:, ch])
        if not changed.size:
            return
        loops = [loop for f in bm.faces for loop in f.loops]  # corner order; cheaper than resolving many indices
        for v in np.unique(values[changed]):  # one group per value: a mask has few
            group = [loops[i] for i in changed[values[changed] == v].tolist()]
            rgba = np.full(4, 255, np.uint8)
            rgba[ch] = v
            attrs.write_loops(group, lay, rgba, mask)
    else:
        if old is None:
            me.color_attributes.new(name, 'BYTE_COLOR', 'CORNER')
        rgba = np.full((len(values), 4), 255, np.uint8) if white else old.copy()
        rgba[:, ch] = values
        me.color_attributes[name].data.foreach_set("color_srgb", (rgba / 255).astype(np.float32).ravel())
    if old is None:
        me.attributes.active_color_name, me.attributes.default_color_name = keep
    if me.is_editmode:
        bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)
    else:
        me.update()
    table.mark_dirty(invalidate=True)  # (a layer's colours changed outside the colour tools: see in_rgb)


def new_name(ng):
    """ "Mask", or "Mask.001", ...: the first name no mesh of the stack has."""
    taken = {a.name for ob in members.members(ng) for a in ob.data.attributes}
    name, k = NAME, 0
    while name in taken:
        k += 1
        name = f"{NAME}.{k:03d}"
    return name


def write(ng, e, mode):
    """Set effect `e`'s mask from the Edit Mode selection: REPLACE (on where selected, off everywhere else, on every
    mesh of the stack), ADD or SUBTRACT (no mask counts as on everywhere). Only the channel the effect reads is
    written. Returns False, changing nothing, when nothing is selected. The caller rebuilds the stack."""
    name = e.mask or new_name(ng)
    ch = channel(ng, name)
    reads = []  # (object, corner selection or None, corners, the mask layer now)
    for ob in _meshes(ng):
        with attrs.snapshot(ob) as me:  # one copy of each mesh: everything is read from it
            sel = corner_selection(me) if ob.data.is_editmode else None
            reads.append((ob, sel, len(me.loops), _read(me, name)))
    if not any(sel is not None and sel.any() for _, sel, *_ in reads):
        return False
    for ob, sel, n, old in reads:
        before = old[:, ch] if old is not None else np.full(n, 0 if e.mask else 255, np.uint8)
        on = sel if sel is not None else np.zeros(n, bool)
        value = (np.where(on, 255, 0) if mode == 'REPLACE' else np.where(on, 255, before) if mode == 'ADD'
                 else np.where(on, 0, before)).astype(np.uint8)
        if old is None and (not value.any() or name in ob.data.attributes):
            continue  # off everywhere: a mesh without the layer already is (or has another kind of attribute so named)
        _write(ob, name, value, old, ch)
    if not e.mask:
        set_mask(e, name, made=True)
    return True


def set_mask(e, name, made=False):
    """Set an effect's mask from code: stored without the update of a mask picked in the panel (which clears
    `mask_made`, rebuilds and pushes an undo step); the caller rebuilds."""
    e["mask"], e.mask_made = name, made


def in_use(ng, name, as_mask=True):
    """Does stack `ng` use the layer `name`: as its base, as a Color Layer effect's source or (`as_mask`) as an
    effect's mask."""
    st = ng.vertx_stack
    return name == st.base or any(e.kind == 'LAYER' and e.source == name or as_mask and e.mask == name
                                  for e in st.effects)


def drop(ng, name, made):
    """Delete the mask layer `name` from the stack's meshes if the add-on made it (`made`: the effect's `mask_made`)
    and no stack running on any of those meshes uses it. Call after the effect left the stack or its mask was
    cleared."""
    if not (name and made):
        return
    meshes = {ob.data for ob in _meshes(ng)}
    if any(in_use(s, name) for s in members.stacks() if any(ob.data in meshes for ob in members.members(s))):
        return
    for ob in _meshes(ng):
        me = ob.data
        if me.is_editmode:
            bm = bmesh.from_edit_mesh(me)
            lay = attrs.loop_layer(bm, name)
            if lay is not None:
                bm.loops.layers.color.remove(lay)
                bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)
        elif name in me.attributes:
            me.attributes.remove(me.attributes[name])
        channels.prune(me)


_checked = [None, False]  # (what in_rgb last looked at, its answer): the Effects panel asks on every redraw


def in_rgb(ng, name):
    """The layer `name` is an RGBA layer (the effects read its alpha) holding no mask in its alpha (one value on every
    corner of the stack's meshes) while its RGB varies: a mask painted in black and white, which they cannot
    read. Read once per change of the meshes (an edit, undo, a live write of ours), but not during a Grab or the like
    (the last answer holds until it ends), and stops as soon as the answer is known."""
    key = (ng.session_uid, name, table.generation(), table.last_own_write())
    if _checked[0] != key and not (_checked[0] and _checked[0][:2] == key[:2] and watch.dragging()):
        _checked[:] = key, tag(ng, name) == 'RGBA' and _in_rgb(ng, name)
    return _checked[1]


def _in_rgb(ng, name):
    first, varies = None, False
    for ob in _meshes(ng):
        attr = ob.data.color_attributes.get(name)
        if attr is None or not attrs.usable(attr):
            continue
        with attrs.snapshot(ob) as me:
            c = attrs.colors_u8(me, name)
        if not len(c):
            continue
        first = c[0] if first is None else first
        if (c[:, 3] != first[3]).any():
            return False  # a mask in alpha
        varies = varies or bool((c[:, :3] != first[:3]).any())
    return varies


def to_alpha(ng, name):
    """Move a black and white mask into alpha: alpha = the layer's red, RGB white, on every mesh of the stack that has
    the layer."""
    for ob in _meshes(ng):
        attr = ob.data.color_attributes.get(name)
        if attr is None or not attrs.usable(attr):
            continue
        with attrs.snapshot(ob) as me:
            old = attrs.colors_u8(me, name)
        _write(ob, name, old[:, 0].copy(), old, white=True)  # (into alpha)
