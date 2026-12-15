"""Node builder helpers and the shared sRGB encode / decode groups.

The Named Attribute node reads a byte colour attribute as linear floats, while effects blend in display (sRGB) space:
encode, blend, decode, then store. Both groups apply the exact piecewise sRGB curve to R, G and B and leave alpha
alone; encode then decode (and decode then encode) gives back every byte value exactly.
"""
import bpy

MARKER = "vertx_group"  # custom property naming what an add-on group is (users may rename groups)
SRGB_DECODE = "srgb_decode"
SRGB_ENCODE = "srgb_encode"


def sk(socks, name=None, typ=None):
    """The first enabled socket with this name and / or type (nodes with a data type keep one socket per type)."""
    c = [x for x in socks if x.enabled and (name is None or x.name == name) and (typ is None or x.type == typ)]
    if not c:
        raise KeyError(f"socket {name} {typ} in {[(x.name, x.type, x.enabled) for x in socks]}")
    return c[0]


class B:
    """Builds into one node tree: b.new(type, name, **props), b.con(input, socket or value), and shorthands."""

    def __init__(self, ng):
        self.ng, self.nodes, self.links = ng, ng.nodes, ng.links

    def new(self, t, name=None, **props):
        n = self.nodes.new(t)
        if name:
            n.name = n.label = name
        for k, v in props.items():
            setattr(n, k, v)
        return n

    def con(self, dst, src):
        """Link a socket into `dst`, or set its value (None: leave it)."""
        if isinstance(src, bpy.types.NodeSocket):
            self.links.new(src, dst)
        elif src is not None:
            dst.default_value = src

    def math(self, op, a, b=None):
        n = self.new("ShaderNodeMath", operation=op)
        self.con(n.inputs[0], a)
        self.con(n.inputs[1], b)
        return n.outputs[0]

    def named(self, name, dt):
        """(value, exists) of a named attribute; `name` is a string or a string socket."""
        n = self.new("GeometryNodeInputNamedAttribute", data_type=dt)
        self.con(n.inputs["Name"], name)
        return sk(n.outputs, "Attribute"), n.outputs["Exists"]

    def store(self, geo, name, dt, value, domain='POINT'):
        n = self.new("GeometryNodeStoreNamedAttribute", data_type=dt, domain=domain)
        self.con(n.inputs["Name"], name)
        self.con(n.inputs["Geometry"], geo)
        self.con(sk(n.inputs, "Value"), value)
        return n.outputs["Geometry"]

    def sample(self, geo, dt, value, index, domain='POINT'):
        n = self.new("GeometryNodeSampleIndex", data_type=dt, domain=domain, clamp=True)
        self.con(n.inputs["Geometry"], geo)
        self.con(sk(n.inputs, "Value"), value)
        self.con(n.inputs["Index"], index)
        return sk(n.outputs, "Value")

    def compare(self, op, a, b):
        n = self.new("FunctionNodeCompare", data_type='FLOAT', operation=op)
        self.con(sk(n.inputs, "A"), a)
        self.con(sk(n.inputs, "B"), b)
        return n.outputs[0]

    def set_pos(self, geo, matrix):
        """Geometry with every position transformed by `matrix`."""
        tp = self.new("FunctionNodeTransformPoint")
        self.con(tp.inputs[0], self.new("GeometryNodeInputPosition").outputs[0])
        self.con(tp.inputs[1], matrix)
        n = self.new("GeometryNodeSetPosition")
        self.con(n.inputs["Geometry"], geo)
        self.con(n.inputs["Position"], tp.outputs[0])
        return n.outputs["Geometry"]

    def group(self, tree, name=None):
        n = self.new("GeometryNodeGroup", name)
        n.node_tree = tree
        return n


def new_tree(name, ins, outs):
    """A new geometry node group with these (name, socket type) inputs and outputs: (group, builder, input node,
    output node)."""
    g = bpy.data.node_groups.new(name, "GeometryNodeTree")
    for n, t in ins:
        g.interface.new_socket(n, in_out="INPUT", socket_type=t)
    for n, t in outs:
        g.interface.new_socket(n, in_out="OUTPUT", socket_type=t)
    b = B(g)
    return g, b, b.new("NodeGroupInput"), b.new("NodeGroupOutput")


def _channel(b, c, kind):
    """One channel of the sRGB curve. decode: display -> linear. encode: linear -> display."""
    c = b.math('MAXIMUM', c, 0.0)
    if kind == SRGB_DECODE:
        cut = b.math('LESS_THAN', c, 0.04045)
        low = b.math('DIVIDE', c, 12.92)
        high = b.math('POWER', b.math('DIVIDE', b.math('ADD', c, 0.055), 1.055), 2.4)
    else:
        cut = b.math('LESS_THAN', c, 0.0031308)
        low = b.math('MULTIPLY', c, 12.92)
        high = b.math('SUBTRACT', b.math('MULTIPLY', b.math('POWER', c, 1 / 2.4), 1.055), 0.055)
    return b.math('ADD', b.math('MULTIPLY', cut, low), b.math('MULTIPLY', b.math('SUBTRACT', 1.0, cut), high))


def _build_srgb(kind):
    g, b, gi, go = new_tree("VertX sRGB " + ("Decode" if kind == SRGB_DECODE else "Encode"),
                            [("Color", "NodeSocketColor")], [("Color", "NodeSocketColor")])
    sep = b.new("FunctionNodeSeparateColor", mode='RGB')
    comb = b.new("FunctionNodeCombineColor", mode='RGB')
    b.con(sep.inputs[0], gi.outputs[0])
    for i, ch in enumerate(("Red", "Green", "Blue")):
        b.con(comb.inputs[i], _channel(b, sep.outputs[ch], kind))
    b.con(comb.inputs["Alpha"], sep.outputs["Alpha"])
    b.con(go.inputs[0], comb.outputs[0])
    g[MARKER] = kind
    return g


def srgb_group(kind):
    """The shared SRGB_DECODE / SRGB_ENCODE group of this file (found by its marker, never by name), created on first
    use."""
    return next((g for g in bpy.data.node_groups if g.library is None and g.bl_idname == "GeometryNodeTree"
                 and g.get(MARKER) == kind), None) or _build_srgb(kind)
