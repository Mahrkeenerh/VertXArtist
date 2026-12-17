"""The stack group's nodes, generated from its model (stack/model.py).

The base layer is read once: its colour encoded to display space, its alpha as stored (never converted). Each shown
effect is mixed over them in display space (its content, factor = strength x the content's own gate x the mask) and
keeps the channels of its Target: RGB the mix itself; R, G, B, RG, RB, GB the mix in those channels and the colour
before it in the others; Alpha mixes the alpha (as a grey) with one value of the content (a Solid Color's or Gradient's
brightest channel; a Color Layer's channel by its tag, as masks read) and leaves the colour alone. The result is decoded
and stored back over the base (byte colour, face corner). A mesh without the base layer passes through untouched. With
no effect shown, or the stack switched off, the group passes its input straight through: what the viewport shows is
exactly what is stored.

A structural change rebuilds the nodes in place (`nodes.clear()`, refill): the modifiers keep pointing at the group.
A setting change writes one node value (`set_value`, `set_base`, `set_enabled`). Each effect's nodes are named after
its place in the list ("fx<i>.<part>"); every change of that place rebuilds. The nodes hold nothing the model does
not: whenever they no longer show what it says (a gradient object deleted, or back after an undo), `stale` tells.
"""
from ..core.nodes import SRGB_DECODE, SRGB_ENCODE, B, sk, srgb_group
from . import masks, members

PARTS = {"source": "source", "color": "color", "blend": "mix", "strength": "strength"}  # setting -> its node


def shown(e):
    """Is the effect built: visible, and its gradient object (if any) not deleted."""
    return e.visible and not e.gone()


def stale(ng):
    """The nodes do not build exactly the effects that are shown."""
    return any((f"fx{i}.mix" in ng.nodes) != shown(e) for i, e in enumerate(ng.vertx_stack.effects))


def _encode(b, col):
    n = b.group(srgb_group(SRGB_ENCODE))
    b.con(n.inputs[0], col)
    return n.outputs[0]


def _separate(b, col):
    n = b.new("FunctionNodeSeparateColor", mode='RGB')
    b.con(n.inputs[0], col)
    return n.outputs


def _world(b):
    """World position of the mesh being evaluated (gradients are placed in world space)."""
    oi = b.new("GeometryNodeObjectInfo", transform_space='ORIGINAL')
    b.con(oi.inputs[0], b.new("GeometryNodeSelfObject").outputs[0])
    tp = b.new("FunctionNodeTransformPoint")
    b.con(tp.inputs[0], b.new("GeometryNodeInputPosition").outputs[0])
    b.con(tp.inputs[1], oi.outputs["Transform"])
    return tp.outputs[0]


def _layer_channel(b, name, ch):
    """(channel `ch` of the colour layer `name`, exists): red, green and blue as displayed, alpha as stored. `name` is a
    string or a string socket."""
    col, exists = b.named(name, 'FLOAT_COLOR')
    return _separate(b, col if ch == 3 else _encode(b, col))[("Red", "Green", "Blue", "Alpha")[ch]], exists


def _brightest(b, col):
    """The brightest of a colour's R, G and B (a grey's value, exactly)."""
    ch = _separate(b, col)
    return b.math('MAXIMUM', b.math('MAXIMUM', ch["Red"], ch["Green"]), ch["Blue"])


def _content(b, i, e, world):
    """(display-space colour, gate factor or None) of an effect's content; for target Alpha one value instead of the
    colour."""
    alpha = e.target == 'ALPHA'
    if e.kind == 'SOLID':
        n = b.new("FunctionNodeInputColor", f"fx{i}.color")
        n.value = (*e.color, 1.0)
        return _brightest(b, n.outputs[0]) if alpha else n.outputs[0], None
    if e.kind == 'LAYER':
        s = b.new("FunctionNodeInputString", f"fx{i}.source", string=e.source)
        if alpha:
            return _layer_channel(b, s.outputs[0], masks.channel(e.id_data, e.source))
        col, exists = b.named(s.outputs[0], 'FLOAT_COLOR')
        return _encode(b, col), exists  # a mesh without the layer is left alone
    # gradient: the path is the evaluated gradient object minus its display tube (the wire is tagged vx_wire)
    oi = b.new("GeometryNodeObjectInfo", f"fx{i}.object", transform_space='ORIGINAL')
    oi.inputs[0].default_value = e.gradient
    wire, _ = b.named("vx_wire", 'BOOLEAN')
    sep = b.new("GeometryNodeSeparateGeometry", domain='POINT')
    b.con(sep.inputs["Geometry"], oi.outputs["Geometry"])
    b.con(sep.inputs["Selection"], wire)
    core = b.group(e.gradient.vertx_gradient.core, f"fx{i}.core")
    b.con(core.inputs["Path"], b.set_pos(sep.outputs["Selection"], oi.outputs["Transform"]))
    b.con(core.inputs["Position"], world)
    per_vertex = b.new("GeometryNodeFieldOnDomain", data_type='FLOAT_COLOR', domain='POINT')  # not once per corner
    b.con(sk(per_vertex.inputs, "Value"), core.outputs["Color"])
    col = sk(per_vertex.outputs, "Value")
    return _brightest(b, col) if e.target == 'ALPHA' else col, core.outputs["Valid"]


def _mask(b, e):
    """The mask factor: the channel of the mask layer its tag says (masks.channel), 0 on a mesh without it."""
    return b.math('MULTIPLY', *_layer_channel(b, e.mask, masks.channel(e.id_data, e.mask)))


def _keep(b, old, new, target):
    """`new` in the target's channels, `old` in the others."""
    a, n = _separate(b, old), _separate(b, new)
    out = b.new("FunctionNodeCombineColor", mode='RGB')
    for k, c in enumerate(("Red", "Green", "Blue")):
        b.con(out.inputs[k], (n if "RGB"[k] in target else a)[c])
    return out.outputs[0]


def rebuild(ng):
    """Regenerate the group's nodes from its model, in place."""
    st = ng.vertx_stack
    effects = [(i, e) for i, e in enumerate(st.effects) if shown(e)]
    members.set_edit_display(ng, st.enabled and bool(effects))
    fill(ng, st, effects, st.enabled)


def fill(ng, st, effects, enabled):
    """Fill group `ng` with the nodes of stack `st` running these (index, effect) pairs, switched on or off. Bake fills
    a temporary group this way (stack/bake.py): the effects' `id_data` is still the stack, so their layers' tags
    resolve."""
    ng.nodes.clear()
    b = B(ng)
    gi, go = b.new("NodeGroupInput"), b.new("NodeGroupOutput")
    if not effects:
        b.con(go.inputs[0], gi.outputs[0])
        return
    name = b.new("FunctionNodeInputString", "base", string=st.base)
    col, exists = b.named(name.outputs[0], 'FLOAT_COLOR')
    rgb, alpha = _encode(b, col), _separate(b, col)["Alpha"]
    world = _world(b) if any(e.kind == 'GRADIENT' for _, e in effects) else None
    for i, e in effects:
        content, gate = _content(b, i, e, world)
        fac = b.new("ShaderNodeValue", f"fx{i}.strength").outputs[0]
        fac.default_value = e.strength
        if gate is not None:
            fac = b.math('MULTIPLY', fac, gate)
        if e.mask:
            fac = b.math('MULTIPLY', fac, _mask(b, e))
        mix = b.new("ShaderNodeMix", f"fx{i}.mix", data_type='RGBA', blend_type=e.blend, clamp_result=True)
        b.con(mix.inputs[0], fac)
        b.con(sk(mix.inputs, "A", 'RGBA'), alpha if e.target == 'ALPHA' else rgb)  # (a value links in as a grey)
        b.con(sk(mix.inputs, "B", 'RGBA'), content)
        out = sk(mix.outputs, None, 'RGBA')
        if e.target == 'ALPHA':
            alpha = _separate(b, out)["Red"]
        else:
            rgb = out if e.target == 'RGB' else _keep(b, rgb, out, e.target)
    ch = _separate(b, rgb)
    out = b.new("FunctionNodeCombineColor", mode='RGB')
    for k, c in enumerate(("Red", "Green", "Blue")):
        b.con(out.inputs[k], ch[c])
    b.con(out.inputs["Alpha"], alpha)
    dec = b.group(srgb_group(SRGB_DECODE))
    b.con(dec.inputs[0], out.outputs[0])
    stored = b.store(gi.outputs[0], name.outputs[0], 'BYTE_COLOR', dec.outputs[0], 'CORNER')
    has_base = b.sample(gi.outputs[0], 'BOOLEAN', exists, 0)
    on = b.new("FunctionNodeBooleanMath", operation='AND')
    b.con(on.inputs[0], has_base)
    b.con(on.inputs[1], b.new("FunctionNodeInputBool", "enabled", boolean=enabled).outputs[0])
    switch = b.new("GeometryNodeSwitch", input_type='GEOMETRY')
    b.con(switch.inputs["Switch"], on.outputs[0])
    b.con(switch.inputs["False"], gi.outputs[0])
    b.con(switch.inputs["True"], stored)
    b.con(go.inputs[0], switch.outputs[0])


def set_value(e, attr):
    """Write one setting of an effect into its node. An effect that is not built has none: nothing to do."""
    st = e.id_data.vertx_stack
    i = next(k for k, x in enumerate(st.effects) if x == e)
    n = e.id_data.nodes.get(f"fx{i}.{PARTS[attr]}")
    if n is None:
        return
    if attr == "strength":
        n.outputs[0].default_value = e.strength
    elif attr == "blend":
        n.blend_type = e.blend
    elif attr == "color":
        n.value = (*e.color, 1.0)
    else:
        n.string = e.source


def set_base(st):
    n = st.id_data.nodes.get("base")
    if n is not None:
        n.string = st.base


def set_enabled(st):
    """The stack switched on or off: one node value, and the Edit Mode display rule (off counts as nothing shown)."""
    n = st.id_data.nodes.get("enabled")
    if n is not None:
        n.boolean = st.enabled
    members.set_edit_display(st.id_data, st.enabled and n is not None)
