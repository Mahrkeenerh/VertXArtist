"""Stop operators, ported from the demo. They act on the gradient object the panel hands them (context member
`vx_gradient`, set with `layout.context_pointer_set`). Each one changes the stop list first and then the path mesh
(pinned flags, then each pinned point's colour and `vx_first`: gradients/path.py), so that the sync that follows finds
the two in step."""
import bpy

from ..core import undo
from . import model, sync
from .path import (MAX_STOPS, PERCENT, PINNED, STOP, order_path, pin_at, pinned, read_path, reverse, spans, write_pins,
                   write_points)

FULL = f"A gradient holds at most {MAX_STOPS} color stops"


class _StopOp:
    bl_options = {'UNDO', 'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return sync.is_gradient(getattr(context, "vx_gradient", None))


def _path(op, ob):
    """(path, its order, its pinned stops), or None with a warning when it is not one open line."""
    p = read_path(ob.data)
    order, err = order_path(p)
    if err:
        op.report({'WARNING'}, err)
        return None
    return p, order, pinned(p, order)


class VERTX_OT_stop_add(_StopOp, bpy.types.Operator):
    bl_idname = "vertx_artist.stop_add"
    bl_label = "Add Percent Stop"
    bl_description = "Add a percentage stop after this one, halfway to the next"

    index: bpy.props.IntProperty()

    def execute(self, context):
        undo.flush()
        ob = context.vx_gradient
        g = ob.vertx_gradient
        stops = model.stops_of(g)
        i = self.index
        if not 0 <= i < len(stops) - 1:
            return {'CANCELLED'}
        if len(stops) >= MAX_STOPS:
            self.report({'WARNING'}, FULL)
            return {'CANCELLED'}
        sp = spans(stops)
        f0 = sp[i][3]
        f1 = sp[i + 1][3] if sp[i + 1][1] == PERCENT else 1.0
        col = tuple((a + b) / 2 for a, b in zip(stops[i][1], stops[i + 1][1]))
        stops.insert(i + 1, (PERCENT, col, 100 * (f0 + f1) / 2))
        model.set_stops(g, stops)
        write_pins(ob.data, stops)
        sync.sync(ob)
        undo.store_file()
        return {'FINISHED'}


class VERTX_OT_stop_remove(_StopOp, bpy.types.Operator):
    bl_idname = "vertx_artist.stop_remove"
    bl_label = "Remove Stop"
    bl_description = "Remove this stop. A pinned point stays on the path as a shape point"

    index: bpy.props.IntProperty()

    def execute(self, context):
        undo.flush()
        ob = context.vx_gradient
        g = ob.vertx_gradient
        if not 0 <= self.index < len(g.stops):
            return {'CANCELLED'}
        kind = g.stops[self.index].kind
        k = sum(s.kind == PINNED for s in g.stops[:self.index])
        path = _path(self, ob) if kind == PINNED else None
        if kind == PINNED and path is None:
            return {'CANCELLED'}
        if kind == PINNED and k in (0, len(path[2]) - 1):
            self.report({'WARNING'}, "The start and end of the path are always color stops")
            return {'CANCELLED'}
        g.stops.remove(self.index)  # (the percentage stops keep their places in the list)
        if kind == PINNED:
            write_points(ob.data, STOP, {path[2][k][0]: 0.0})
        write_pins(ob.data, model.stops_of(g))
        sync.sync(ob)  # (also clears an over-the-limit error)
        undo.store_file()
        return {'FINISHED'}


class VERTX_OT_stop_pin(_StopOp, bpy.types.Operator):
    bl_idname = "vertx_artist.stop_pin"
    bl_label = "Pin Selected Points"
    bl_description = ("Turn the selected points of the gradient's path into color stops, of the color shown there "
                      "(Edit Mode)")

    def execute(self, context):
        undo.flush()
        ob = context.vx_gradient
        if not ob.data.is_editmode:
            self.report({'WARNING'}, "Select points of the gradient's path in Edit Mode first")
            return {'CANCELLED'}
        path = _path(self, ob)
        if path is None:
            return {'CANCELLED'}
        p, order, pins = path
        arc, new = 0.0, {}  # vertex index -> arc length of the selected points that are no stop yet
        for k, i in enumerate(order):
            arc += (p["co"][i] - p["co"][order[k - 1]]).length if k else 0.0
            if p["sel"][i] and p["stop"][i] < 0.999:
                new[i] = arc
        if not new:
            self.report({'WARNING'}, "No unpinned points of the gradient's path are selected")
            return {'CANCELLED'}
        g = ob.vertx_gradient
        if len(g.stops) + len(new) > MAX_STOPS:
            self.report({'WARNING'}, FULL)
            return {'CANCELLED'}
        stops = pin_at(model.stops_of(g), [a for _, _, a in pins], list(new.values()))
        model.set_stops(g, stops)
        write_points(ob.data, STOP, dict.fromkeys(new, 1.0))
        write_pins(ob.data, stops)
        sync.sync(ob)
        undo.store_file()
        return {'FINISHED'}


class VERTX_OT_stop_reverse(_StopOp, bpy.types.Operator):
    bl_idname = "vertx_artist.stop_reverse"
    bl_label = "Reverse Colors"
    bl_description = "Reverse the order of the colors along the path"

    def execute(self, context):
        undo.flush()
        ob = context.vx_gradient
        if _path(self, ob) is None:
            return {'CANCELLED'}
        g = ob.vertx_gradient
        stops = reverse(model.stops_of(g))
        model.set_stops(g, stops)
        write_pins(ob.data, stops)
        sync.sync(ob)
        undo.store_file()
        return {'FINISHED'}


def edited(context):
    """The gradients whose paths are being edited (Set Color colours their selected stops)."""
    if context.mode != 'EDIT_MESH':
        return []
    return list({ob.data: ob for ob in context.view_layer.objects if ob.mode == 'EDIT' and sync.is_gradient(ob)}
                .values())


def color_selected(ob, color):
    """Give the pinned stops at the selected points of the gradient's path `color`, through the stop list (nodes and
    points follow). Returns how many; 0 on a path that is not one open line (its error line says why)."""
    p = read_path(ob.data)
    order, err = order_path(p)
    if err:
        return 0
    hit = [k for k, (i, _, _) in enumerate(pinned(p, order)) if p["sel"][i]]
    if not hit:
        return 0
    g = ob.vertx_gradient
    stops = model.stops_of(g)
    at = [j for j, s in enumerate(stops) if s[0] == PINNED]
    for k in hit:
        stops[at[k]] = (PINNED, tuple(color), stops[at[k]][2])
    model.set_stops(g, stops)
    write_pins(ob.data, stops)
    sync.sync(ob)
    return len(hit)


classes = (VERTX_OT_stop_add, VERTX_OT_stop_remove, VERTX_OT_stop_pin, VERTX_OT_stop_reverse)
