"""Colour attribute access: uint8 RGBA reads, bmesh loop resolution and targeted bmesh writes (no mode switching).

Colours are display (sRGB) values: `color_srgb` outside Edit Mode, bmesh loop colours inside it. Both quantise to the
same bytes. Corner indices are mesh loop indices (face order, as in `Mesh.polygons[i].loop_start`).
`attribute.data` is empty in Edit Mode, so an edit-mode read goes through a temporary mesh.
"""
from contextlib import contextmanager
from itertools import repeat

import bmesh
import bpy
import numpy as np


def in_edit_mode(ob):
    """Asked of the mesh, not the object: of two objects sharing a mesh only one is in Edit Mode."""
    return ob.data.is_editmode


def is_path(me):
    """A gradient's path mesh (flags its pinned stops in `vx_stop`, see gradients/path.py): no tool edits its colours."""
    return "vx_stop" in me.attributes


SPACE = "vx_color_space"  # on the Color Space's collection and meshes (reduce/view.py)


def is_space(me):
    """A mesh of the Color Space (reduce/view.py): never in the tools' scope, also while its dots are in Edit Mode."""
    return SPACE in me


def usable(attr):
    """The add-on works on byte colours per face corner only."""
    return attr.data_type == 'BYTE_COLOR' and attr.domain == 'CORNER'


@contextmanager
def snapshot(ob):
    """A mesh holding the object's current stored data: ob.data, or in Edit Mode a temporary copy of the edit mesh
    that is removed on exit. Read everything needed from one snapshot.

    The copy is made in a datablock store of its own (`temp_data`), not in the file: adding or removing a datablock
    of the file in Edit Mode makes Blender store the whole file with its next undo step, and Ctrl+Z to a step before
    that one then also resets settings changed by hand in Edit Mode (a modifier's Edit Mode display, say)."""
    if not in_edit_mode(ob):
        yield ob.data
        return
    with bpy.data.temp_data() as data:
        tmp = data.meshes.new("vx_tmp")
        bmesh.from_edit_mesh(ob.data).to_mesh(tmp)
        yield tmp


def to_u8(x):
    """Float colour values (0-1) -> uint8, as Blender stores them and its hex field shows them: in float32,
    x * 255 + 0.5 truncated (0.7 -> 179, 0.9 -> 230; rounding in float64 gives 178, 229)."""
    f = np.clip(np.asarray(x, np.float32), np.float32(0), np.float32(1))
    return (f * np.float32(255) + np.float32(0.5)).astype(np.uint8)


def to_float(rgba):
    """uint8 colours -> float32 values for `color_srgb`, without float64 temporaries (Blender stores them back as the
    same bytes)."""
    out = np.asarray(rgba, np.uint8).astype(np.float32)
    out *= np.float32(1 / 255)
    return out


def colors_u8(me, layer):
    """(n_corners, 4) uint8 RGBA of the named attribute on a snapshot mesh."""
    attr = me.color_attributes[layer]
    if not usable(attr):
        raise ValueError(f"{layer}: {attr.data_type} on {attr.domain} is not a byte corner colour")
    buf = np.empty(len(attr.data) * 4, np.float32)
    attr.data.foreach_get("color_srgb", buf)
    return to_u8(buf.reshape(-1, 4))


def starts_of(me):
    """Index of the first corner of every face of a snapshot mesh, in face order."""
    out = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("loop_start", out)
    return out


def loop_layer(bm, name):
    """bmesh byte-colour loop layer for an attribute name, or None."""
    return bm.loops.layers.color.get(name)


def resolve_loops(bm, starts, corners):
    """BMLoop references for corner indices (face by searchsorted on loop_start, then offset). Do once per
    session, then write many times."""
    corners = np.atleast_1d(np.asarray(corners, np.int64))
    face = np.searchsorted(starts, corners, side="right") - 1
    offset = corners - starts[face]
    bm.faces.ensure_lookup_table()
    faces = bm.faces
    return [faces[f].loops[o] for f, o in zip(face.tolist(), offset.tolist())]


def write_loops(loops, lay, rgba, mask=(True, True, True, True)):
    """Set the masked channels (uint8 values) on loop references: one (4,) value for all loops, or (n, 4).

    Measured on 2.49M corners: one value on all four channels as a whole-value assignment 0.13 s, on some channels
    item by item 0.33 s; converting an (n, 4) array to Python lists alone costs 0.5 s, so callers group corners by
    value where they can. (n, 4) on all channels: whole values, 0.3 s against 0.62 s item by item on 1M corners."""
    rgba = np.asarray(rgba)
    idx = [i for i in range(4) if mask[i]]
    if len(idx) == 4:
        vals = (rgba / 255).tolist()
        for loop, v in zip(loops, repeat(vals) if rgba.ndim == 1 else vals):
            loop[lay] = v
        return
    if rgba.ndim == 1:
        pairs = [(i, v) for i, v in enumerate((rgba / 255).tolist()) if mask[i]]
        for loop in loops:
            c = loop[lay]
            for i, v in pairs:
                c[i] = v
        return
    cols = [(rgba[:, i] / 255).tolist() for i in idx]
    for loop, *vals in zip(loops, *cols):
        c = loop[lay]
        for i, v in zip(idx, vals):
            c[i] = v


def write_all(ob, name, rgba):
    """Write the colour layer `name` on every corner: (4,) uint8 one value, or (n_corners, 4) uint8 in corner order. Any
    mode; the mesh is updated."""
    me = ob.data
    rgba = np.asarray(rgba, np.uint8)
    if me.is_editmode:
        bm = bmesh.from_edit_mesh(me)
        write_loops([loop for f in bm.faces for loop in f.loops], loop_layer(bm, name), rgba)
        bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)
        return
    if rgba.ndim == 1:
        rgba = np.tile(rgba, (len(me.loops), 1))
    me.color_attributes[name].data.foreach_set("color_srgb", to_float(rgba).ravel())
    me.update()


def read_all(ob, name):
    """(n_corners, 4) uint8 of the colour layer `name`, in any mode."""
    with snapshot(ob) as me:
        return colors_u8(me, name)
