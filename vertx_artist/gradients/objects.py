"""Gradient objects: creation, removal, and giving a copy its own node groups.

A gradient object is a wire mesh (its path) with `vx_stop` / `vx_start` flags and `vx_color` colours on its points, a
core group holding its settings and a display modifier that draws it as a coloured tube. Not rendered; drawn in
front.
"""
import math

import bpy
from mathutils import Vector

from .. import prefs
from ..core.nodes import MARKER
from . import model, nodes, sync
from .path import COLOR, PINNED, START, STOP

CORE, DISPLAY = "gradient_core", "gradient_display"  # MARKER values of its two groups
RADIUS = 0.034  # the tube's radius at size 1 per square root of the path's current length (nodes.scale_by_length):
#   1.5% of a 5 m path; 4x the length draws it 2x as thick
MARKER_RADIUS = 2.4  # a stop marker's radius, in tube radii at size 1


def display_modifier(ob):
    return next((md for md in ob.modifiers if md.type == 'NODES' and md.node_group is not None
                 and md.node_group.get(MARKER) == DISPLAY), None)


def create(collection, points, colors, name="Gradient"):
    """A gradient object along `points` (world positions), one pinned stop per point with `colors` (display space),
    linked to `collection` (the caller adds its effect)."""
    origin = sum((Vector(p) for p in points), Vector()) / len(points)
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(Vector(p) - origin) for p in points], [(i, i + 1) for i in range(len(points) - 1)], [])
    me.attributes.new(STOP, 'FLOAT', 'POINT').data.foreach_set("value", [1.0] * len(points))
    me.attributes.new(START, 'FLOAT', 'POINT').data[0].value = 1.0
    me.attributes.new(COLOR, 'FLOAT_VECTOR', 'POINT').data.foreach_set("vector", [x for c in colors for x in c])
    me.color_attributes.new("vx_display", 'FLOAT_COLOR', 'CORNER')  # the tube's colours (attribute shading shows it)
    ob = bpy.data.objects.new(name, me)
    ob.location = origin
    ob.hide_render = True
    ob.show_in_front = True
    collection.objects.link(ob)
    core = nodes.build_core("VertX Gradient")
    core[MARKER] = CORE
    display = nodes.build_display("VertX Gradient Display", core)
    display[MARKER] = DISPLAY
    resize(display)
    md = ob.modifiers.new("VertX Gradient", 'NODES')
    md.node_group = display
    md.show_in_editmode = True
    g = ob.vertx_gradient
    g.core = core
    model.set_stops(g, [(PINNED, tuple(c), 0.0) for c in colors])
    sync.refresh()
    sync.sync(ob)
    return ob


def resize(display):
    """The tube's and the stop markers' radius in a display group, per square root of the path's length: their own at
    size 1 times the Gradient Path Size and Gradient Stop Size preferences, each written only where it differs. An
    older file's group is brought to radii that follow the path's length first."""
    nodes.scale_by_length(display)
    p = prefs.get()
    for name, size in (("radius", p.gradient_path_size), ("stop", MARKER_RADIUS * p.gradient_stop_size)):
        out = display.nodes[name].outputs[0]
        if not math.isclose(out.default_value, RADIUS * size, rel_tol=1e-6):
            out.default_value = RADIUS * size


def resize_all():
    for ob in bpy.data.objects:
        md = display_modifier(ob) if sync.is_gradient(ob) and ob.library is None else None
        if md is not None and md.node_group.library is None:
            resize(md.node_group)


def copy(ob, collection):
    """An independent copy of a gradient object (its own mesh and node groups: same path, same stops) in
    `collection`."""
    new = ob.copy()
    new.data = ob.data.copy()
    collection.objects.link(new)
    own_groups(new)
    sync.refresh()
    return new


def own_groups(ob):
    """Give a copied gradient object its own core and display groups (Blender's duplicate shares its original's), so
    that its stops are its own."""
    g = ob.vertx_gradient
    others = [o for o in bpy.data.objects if o != ob and sync.is_gradient(o)]
    if any(o.vertx_gradient.core == g.core for o in others):
        g.core = g.core.copy()
    md = display_modifier(ob)
    if md is None:
        return
    if any(display_modifier(o) and display_modifier(o).node_group == md.node_group for o in others):
        md.node_group = md.node_group.copy()
    md.node_group.nodes["core"].node_tree = g.core


def remove(ob):
    """Delete a gradient object with its mesh and node groups (those nothing else uses)."""
    md = display_modifier(ob)
    left = [x for x in (ob.data, md and md.node_group, ob.vertx_gradient.core) if x is not None and x.library is None]
    bpy.data.objects.remove(ob)
    drop_unused(left)
    sync.refresh()


def drop_unused(ids):
    """Remove those of `ids` that nothing points at, again while a removal leaves another one unused. Counted with
    user_map, not taken from `users`: after an undo a datablock's user count can be off, and a used one removed
    crashes Blender."""
    while ids:
        users = bpy.data.user_map(subset=ids)
        gone = [x for x in ids if not users[x]]
        if not gone:
            return
        ids = [x for x in ids if users[x]]
        bpy.data.batch_remove(gone)
