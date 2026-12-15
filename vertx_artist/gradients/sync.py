"""Keep each gradient's stop list and nodes in step with its path mesh.

Moving points needs nothing from Python: the stack reads the path through its nodes. The pinned stops and their
colours are the mesh's (gradients/path.py), so a sync takes them from there: after an edit of the path, after an undo.
Python also makes the ends stops (an end that is not one yet, because the stop there was deleted, takes that stop's
colour), keeps the start and end marked (gradients/path.py), and shows when the path stops being one open line (the
error line). Only gradients
whose mesh had a geometry update are synced, and every gradient after undo, redo and load.
"""
import bpy

from . import model
from .path import COLOR, MAX_STOPS, PINNED, START, STOP, order_path, pinned, read_path, with_pins, write_points

_by_mesh = {}  # mesh session_uid -> [gradient objects using it]


def is_gradient(ob):
    """A gradient object (made by objects.create: a path mesh with its own core group)."""
    return ob is not None and ob.type == 'MESH' and ob.vertx_gradient.core is not None


def refresh():
    """Re-index the gradient objects of this file by mesh (after anything may have added, removed or copied one)."""
    _by_mesh.clear()
    for ob in bpy.data.objects:
        if is_gradient(ob) and ob.library is None:
            _by_mesh.setdefault(ob.data.session_uid, []).append(ob)


def of_mesh(mesh_uid):
    return _by_mesh.get(mesh_uid, ())


def sync(ob):
    g, me = ob.vertx_gradient, ob.data
    p = read_path(me)
    order, err = order_path(p)
    if not err:
        a, b = order[0], order[-1]
        old = [c for kind, c, _ in model.stops_of(g) if kind == PINNED] or [(1.0, 1.0, 1.0)]
        ends = {i: c for i, c in ((a, old[0]), (b, old[-1])) if p["stop"][i] < 0.999}
        if ends:
            write_points(me, STOP, dict.fromkeys(ends, 1.0))
            write_points(me, COLOR, ends)
        marks = (p["start"][a], p["start"][b]) != (1.0, 0.0)
        if marks:
            write_points(me, START, {a: 1.0, b: 0.0})
        if ends or marks:
            p = read_path(me)
        pins = [i for i, _, _ in pinned(p, order)]
        stops = with_pins(model.stops_of(g), [p["color"][i] for i in pins], [p["first"][i] for i in pins])
        if stops != model.stops_of(g):
            model.set_stops(g, stops)
        if len(stops) > MAX_STOPS:
            err = f"{len(stops)} color stops; a gradient holds at most {MAX_STOPS}"
    model.set_error(ob, err)
    model.write_nodes(ob)


def sync_all():
    for obs in list(_by_mesh.values()):
        for ob in obs:
            sync(ob)


def forget():
    _by_mesh.clear()
