"""Gradient object data: the stop list, the path settings and the error state. The settings live in nodes of the
object's own core group (`core`), which both the stack and the object's display modifier run; a pinned stop's colour
also lives on its point of the path mesh (see gradients/path.py), which is where a sync takes it from. The stack a
gradient belongs to is the one whose effect points at it (stack/members.py)."""
from contextlib import contextmanager

import bpy

from ..core import undo
from . import nodes
from .path import MAX_STOPS, PERCENT, PINNED, ramp_items, write_pins

_quiet = [0]


@contextmanager
def quiet():
    """Change stops without each change rewriting the ramp (the caller writes it once at the end)."""
    _quiet[0] += 1
    try:
        yield
    finally:
        _quiet[0] -= 1


def stops_of(g):
    return [(s.kind, tuple(s.color), s.percent) for s in g.stops]


def set_stops(g, stops):
    with quiet():
        g.stops.clear()
        for kind, col, pc in stops:
            s = g.stops.add()
            s.kind, s.color, s.percent = kind, col, pc


def write_nodes(ob):
    """The core group's values from the model, each written only where it differs: the two Color Ramps and the
    percentage-stop marks, Path, Soften. Over the limit no ramp is written (the error line says why)."""
    g = ob.vertx_gradient
    if g.core is None or _quiet[0]:
        return
    n = g.core.nodes
    smooth = next(p[1] for p in nodes.PATHS if p[0] == g.path)
    menu = n["smooth"]
    if menu.inputs[0].default_value != smooth:
        menu.inputs[0].default_value = smooth
    if n["soften"].outputs[0].default_value != g.soften:
        n["soften"].outputs[0].default_value = g.soften
    if not len(g.stops) or len(g.stops) > MAX_STOPS:
        return
    items, marks = ramp_items(stops_of(g))
    items = [(p, (*c, 1.0)) for p, c in items]
    for name in ("ramp", "ramp.path"):
        nodes.fill_ramp(n[name].color_ramp, items)
    nodes.fill_marks(n["marks"].mapping, marks)


def set_error(ob, text):
    """Show why the gradient does not apply ("": it does), and switch it off in the nodes meanwhile."""
    g = ob.vertx_gradient
    if g.error != text:
        g.error = text
    valid = g.core.nodes["valid"]
    if valid.boolean != (not text):
        valid.boolean = not text


def _nodes(self, context):
    if _quiet[0]:
        return
    write_nodes(self.id_data)
    undo.edited("Gradient")


def _color(self, context):
    """A pinned stop's colour goes to its point too."""
    ob = self.id_data
    if _quiet[0]:
        return
    if self.kind == PINNED:
        write_pins(ob.data, stops_of(ob.vertx_gradient))
    write_nodes(ob)
    undo.edited("Gradient Color")


class VertXStop(bpy.types.PropertyGroup):
    kind: bpy.props.EnumProperty(items=[(PINNED, "Pinned", "Pinned to a point of the path"),
                                        (PERCENT, "Percent", "A percentage between the neighbouring pinned stops")])
    color: bpy.props.FloatVectorProperty(name="Color", subtype='COLOR_GAMMA', size=3, min=0.0, max=1.0,
                                         default=(1.0, 1.0, 1.0), update=_color)
    percent: bpy.props.FloatProperty(name="Percent", subtype='PERCENTAGE', min=0.0, max=100.0, default=50.0,
                                     precision=0, update=_nodes)


class VertXGradient(bpy.types.PropertyGroup):
    core: bpy.props.PointerProperty(type=bpy.types.NodeTree, options={'HIDDEN'})  # None: not a gradient object
    stops: bpy.props.CollectionProperty(type=VertXStop)
    error: bpy.props.StringProperty()
    path: bpy.props.EnumProperty(name="Shape", items=[(p[0], p[1], p[3]) for p in nodes.PATHS], update=_nodes,
                                 description="How the path runs between its points")
    soften: bpy.props.FloatProperty(name="Soften", min=0.0, soft_max=1.0, default=0.0, update=_nodes,
                                    description="Blend the colors of nearby parts of the path (0: off)")


classes = (VertXStop, VertXGradient)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Object.vertx_gradient = bpy.props.PointerProperty(type=VertXGradient)


def unregister():
    del bpy.types.Object.vertx_gradient
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
