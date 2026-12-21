"""Per-gradient node groups, ported from the path-gradient demo.

Core group: Path (world-space wire mesh) + Position -> Color (display space), Valid, Curve, Stops. It holds the stop
colours in one Color Ramp ("ramp"; "ramp.path" is the same list evaluated on the path itself), the path setting
("smooth"), Soften ("soften") and the valid flag ("valid"). Display group: modifier on the gradient object; keeps the
wire (tagged `vx_wire`) and adds a coloured tube with balls on pinned stops and bulges at percentage stops.
"""
from ..core.nodes import SRGB_DECODE, B, new_tree, sk, srgb_group

SAMPLES = 400
SOFT_SEGS = 48
PATHS = (("STRAIGHT", "Straight", 'POLY', "Straight lines from point to point"),
         ("THROUGH", "Smooth", 'CATMULL_ROM', "A smooth curve through the points"),
         ("ROUNDED", "Rounded", 'NURBS', "Rounded corners: the curve passes near the points"))
CORE_IO = ([("Path", "NodeSocketGeometry"), ("Position", "NodeSocketVector")],
           [("Color", "NodeSocketColor"), ("Valid", "NodeSocketFloat"), ("Curve", "NodeSocketGeometry"),
            ("Stops", "NodeSocketGeometry")])
MARK = 0.012  # half width of a percentage-stop bulge, in ramp position


def _vec(b, op, x, y=None, scale=None):
    n = b.new("ShaderNodeVectorMath", operation=op)
    b.con(n.inputs[0], x)
    if y is not None:
        b.con(n.inputs[1], y)
    if scale is not None:
        b.con(n.inputs["Scale"], scale)
    return sk(n.outputs)


def _project(b, wire, pos):
    """Exact projection of pos onto the nearest edge of the sampled path; returns vx_t there."""
    near = b.new("GeometryNodeSampleNearest", domain='EDGE')
    b.con(near.inputs[0], wire)
    b.con(near.inputs["Sample Position"], pos)
    ev = b.new("GeometryNodeInputMeshEdgeVertices")
    t_at, _ = b.named("vx_t", 'FLOAT')

    def t_vert(which):
        f = b.new("GeometryNodeFieldAtIndex", data_type='FLOAT', domain='POINT')
        b.con(sk(f.inputs, "Value"), t_at)
        b.con(f.inputs["Index"], ev.outputs[which])
        return sk(f.outputs, "Value")
    ix = near.outputs["Index"]
    p1 = b.sample(wire, 'FLOAT_VECTOR', ev.outputs["Position 1"], ix, 'EDGE')
    p2 = b.sample(wire, 'FLOAT_VECTOR', ev.outputs["Position 2"], ix, 'EDGE')
    t1 = b.sample(wire, 'FLOAT', t_vert("Vertex Index 1"), ix, 'EDGE')
    t2 = b.sample(wire, 'FLOAT', t_vert("Vertex Index 2"), ix, 'EDGE')
    d = _vec(b, 'SUBTRACT', p2, p1)
    num = _vec(b, 'DOT_PRODUCT', _vec(b, 'SUBTRACT', pos, p1), d)
    den = _vec(b, 'DOT_PRODUCT', d, d)
    cl = b.new("ShaderNodeClamp")
    b.con(cl.inputs["Value"], b.math('DIVIDE', num, b.math('MAXIMUM', den, 1e-12)))
    return b.math('ADD', t1, b.math('MULTIPLY', b.math('SUBTRACT', t2, t1), cl.outputs[0]))


def _zone(b, n, items):
    """Repeat zone running n times; items: [(socket type, name, initial value)]. Returns (input node, output node)."""
    ri, ro = b.new("GeometryNodeRepeatInput"), b.new("GeometryNodeRepeatOutput")
    ri.pair_with_output(ro)
    ri.inputs["Iterations"].default_value = n
    for typ, name, init in items:
        ro.repeat_items.new(typ, name)
        b.con(ri.inputs[name], init)
    return ri, ro


def _soft(b, dense, pos, sigma):
    """Colour as a smooth weighted blend over SOFT_SEGS straight pieces of the path. Each piece contributes the colour
    at its own closest point, weighted exp(-(its distance - the smallest distance) / sigma).

    The demo unrolled the pieces into about 1000 nodes (4 s to create from Python: node creation is quadratic). Two
    repeat zones do the same sums in the same order: the first finds the smallest distance, the second blends."""
    rs = b.new("GeometryNodeResampleCurve")
    b.con(rs.inputs["Curve"], dense)
    rs.inputs["Count"].default_value = SOFT_SEGS + 1
    c2p = b.new("GeometryNodeCurveToPoints", mode='EVALUATED')
    b.con(c2p.inputs["Curve"], rs.outputs[0])
    pts = c2p.outputs["Points"]
    P = b.new("GeometryNodeInputPosition").outputs[0]
    col_at, _ = b.named("vx_c", 'FLOAT_COLOR')

    def piece(i):
        """(distance from pos to piece i, fraction along it) and the piece's index."""
        p0 = b.sample(pts, 'FLOAT_VECTOR', P, i)
        d = _vec(b, 'SUBTRACT', b.sample(pts, 'FLOAT_VECTOR', P, b.math('ADD', i, 1.0)), p0)
        cl = b.new("ShaderNodeClamp")
        b.con(cl.inputs["Value"], b.math('DIVIDE', _vec(b, 'DOT_PRODUCT', _vec(b, 'SUBTRACT', pos, p0), d),
                                         b.math('MAXIMUM', _vec(b, 'DOT_PRODUCT', d, d), 1e-12)))
        f = cl.outputs[0]
        return _vec(b, 'DISTANCE', pos, _vec(b, 'ADD', p0, _vec(b, 'SCALE', d, scale=f))), f

    ri, ro = _zone(b, SOFT_SEGS, [('FLOAT', "dmin", 1e30)])
    dist, _ = piece(ri.outputs["Iteration"])
    b.con(ro.inputs["dmin"], b.math('MINIMUM', ri.outputs["dmin"], dist))
    dmin = ro.outputs["dmin"]
    inv = b.math('DIVIDE', 1.0, b.math('MAXIMUM', sigma, 1e-6))
    ri, ro = _zone(b, SOFT_SEGS, [('VECTOR', "color", (0.0, 0.0, 0.0)), ('FLOAT', "weight", 0.0)])
    i = ri.outputs["Iteration"]
    dist, f = piece(i)
    w = b.math('EXPONENT', b.math('MULTIPLY', b.math('SUBTRACT', dmin, dist), inv))
    m = b.new("ShaderNodeMix", data_type='RGBA', blend_type='MIX')
    b.con(m.inputs[0], f)
    A = [x for x in m.inputs if x.type == 'RGBA']
    b.con(A[0], b.sample(pts, 'FLOAT_COLOR', col_at, i))
    b.con(A[1], b.sample(pts, 'FLOAT_COLOR', col_at, b.math('ADD', i, 1.0)))
    wc = _vec(b, 'SCALE', [o for o in m.outputs if o.type == 'RGBA'][0], scale=w)
    b.con(ro.inputs["color"], _vec(b, 'ADD', ri.outputs["color"], wc))
    b.con(ro.inputs["weight"], b.math('ADD', ri.outputs["weight"], w))
    return _vec(b, 'SCALE', ro.outputs["color"], scale=b.math('DIVIDE', 1.0, ro.outputs["weight"]))


def build_core(name):
    """A gradient's core group (see the module docstring)."""
    g, b, gi, go = new_tree(name, *CORE_IO)
    idx = b.new("GeometryNodeInputIndex").outputs[0]
    m2c = b.new("GeometryNodeMeshToCurve")
    b.con(m2c.inputs[0], b.store(gi.outputs["Path"], "vx_i", 'INT', idx))
    curve = m2c.outputs[0]
    # orientation: start = the end with the larger vx_start, else the one with the lower vertex index (path.py)
    ds = b.new("GeometryNodeAttributeDomainSize", component='CURVE')
    b.con(ds.inputs[0], curve)
    last = b.math('SUBTRACT', ds.outputs["Point Count"], 1.0)
    mk, _ = b.named("vx_start", 'FLOAT')
    vi, _ = b.named("vx_i", 'INT')
    score = b.math('SUBTRACT', b.math('MULTIPLY', mk, 1e6), vi)
    rev = b.compare('GREATER_THAN', b.sample(curve, 'FLOAT', score, last), b.sample(curve, 'FLOAT', score, 0))
    rc = b.new("GeometryNodeReverseCurve")
    b.con(rc.inputs["Curve"], curve)
    b.con(rc.inputs["Selection"], rev)
    # pinned = flagged or an end of the path
    stp, _ = b.named("vx_stop", 'FLOAT')
    ends = b.new("GeometryNodeCurveEndpointSelection")
    orn = b.new("FunctionNodeBooleanMath", operation='OR')
    b.con(orn.inputs[0], b.compare('GREATER_EQUAL', stp, 0.999))
    b.con(orn.inputs[1], ends.outputs[0])
    pinned = b.store(rc.outputs[0], "vx_pin", 'BOOLEAN', orn.outputs[0])
    # path setting
    msw = b.new("GeometryNodeMenuSwitch", "smooth", data_type='GEOMETRY')
    msw.enum_items.clear()
    for _, label, spline, _ in PATHS:
        msw.enum_items.new(label)
        st = b.new("GeometryNodeCurveSplineType", spline_type=spline)
        b.con(st.inputs["Curve"], pinned)
        out = st.outputs[0]
        if spline == 'NURBS':  # order 4 (the default) needs 4 points; fewer would evaluate as the straight path
            order = b.new("GeometryNodeSetNURBSOrder")
            b.con(order.inputs["Curves"], out)
            b.con(order.inputs["Order"], b.math('MINIMUM', ds.outputs["Point Count"], 4.0))
            out = order.outputs[0]
        b.con(msw.inputs[label], out)
    msw.inputs[0].default_value = PATHS[0][1]
    # arc length, running count of pinned stops
    sp = b.new("GeometryNodeSplineParameter")
    c1 = b.store(msw.outputs[0], "vx_s", 'FLOAT', sp.outputs["Length"])
    pin, _ = b.named("vx_pin", 'BOOLEAN')
    acc = b.new("GeometryNodeAccumulateField", data_type='INT', domain='POINT')
    b.con(sk(acc.inputs, "Value"), pin)
    c2 = b.store(c1, "vx_rank", 'INT', sk(acc.outputs, "Leading"))
    sep = b.new("GeometryNodeSeparateGeometry", domain='POINT')
    b.con(sep.inputs["Geometry"], c2)
    b.con(sep.inputs["Selection"], pin)
    stops = sep.outputs["Selection"]
    ds2 = b.new("GeometryNodeAttributeDomainSize", component='CURVE')
    b.con(ds2.inputs[0], stops)
    k1 = b.math('MAXIMUM', b.math('SUBTRACT', ds2.outputs["Point Count"], 1.0), 1.0)
    # t: 0 at the first pinned stop, 1 at the second, ... arc length in between
    rank, _ = b.named("vx_rank", 'INT')
    s_at, _ = b.named("vx_s", 'FLOAT')
    prev = b.math('SUBTRACT', rank, 1.0)
    lp = b.sample(stops, 'FLOAT', s_at, prev)
    ln = b.sample(stops, 'FLOAT', s_at, rank)
    frac = b.math('DIVIDE', b.math('SUBTRACT', s_at, lp), b.math('SUBTRACT', ln, lp))
    cl = b.new("ShaderNodeClamp")
    b.con(cl.inputs["Value"], b.math('ADD', b.math('MAXIMUM', prev, 0.0), frac))
    cl.inputs["Min"].default_value = 0.0
    b.con(cl.inputs["Max"], k1)
    c3 = b.store(c2, "vx_t", 'FLOAT', cl.outputs[0])
    rs = b.new("GeometryNodeResampleCurve")
    b.con(rs.inputs["Curve"], c3)
    rs.inputs["Count"].default_value = SAMPLES
    t_at, _ = b.named("vx_t", 'FLOAT')
    marks = b.new("ShaderNodeFloatCurve", "marks")  # bulges at percentage stops: no 32-point limit, unlike a ramp
    b.con(marks.inputs["Value"], b.math('DIVIDE', t_at, k1))
    ramp_p = b.new("ShaderNodeValToRGB", "ramp.path")  # the same colours, evaluated on the path itself
    b.con(ramp_p.inputs[0], b.math('DIVIDE', t_at, k1))
    dense = b.store(b.store(rs.outputs[0], "vx_bump", 'FLOAT', marks.outputs[0]),
                    "vx_c", 'FLOAT_COLOR', ramp_p.outputs["Color"])
    # position -> t: exact projection onto the nearest segment of the sampled path
    c2m = b.new("GeometryNodeCurveToMesh")
    b.con(c2m.inputs["Curve"], dense)
    wire, pos = c2m.outputs[0], gi.outputs["Position"]
    ramp = b.new("ShaderNodeValToRGB", "ramp")
    b.con(ramp.inputs[0], b.math('DIVIDE', _project(b, wire, pos), k1))
    # Soften: smooth blend of the colours of every part of the path that is nearly as close as the closest one
    soften = b.new("ShaderNodeValue", "soften")
    soften.outputs[0].default_value = 0.0
    sw = b.new("GeometryNodeSwitch", "soften.switch", input_type='RGBA')  # only pay for the blend when it is on
    b.con(sw.inputs["Switch"], b.compare('GREATER_THAN', soften.outputs[0], 1e-6))
    b.con(sw.inputs["False"], ramp.outputs["Color"])
    b.con(sw.inputs["True"], _soft(b, dense, pos, soften.outputs[0]))
    # valid: the path checks out (set from Python) and there is a path at all (a deleted object leaves none)
    valid = b.new("FunctionNodeInputBool", "valid", boolean=True)
    ok = b.new("FunctionNodeBooleanMath", operation='AND')
    b.con(ok.inputs[0], valid.outputs[0])
    b.con(ok.inputs[1], b.compare('GREATER_EQUAL', ds.outputs["Point Count"], 2.0))
    # pinned stops as points (for the markers)
    sp_poly = b.new("GeometryNodeCurveSplineType", spline_type='POLY')
    b.con(sp_poly.inputs["Curve"], stops)
    s2p = b.new("GeometryNodeCurveToPoints", mode='EVALUATED')
    b.con(s2p.inputs["Curve"], sp_poly.outputs[0])
    b.con(go.inputs["Color"], sw.outputs[0])
    b.con(go.inputs["Valid"], ok.outputs[0])
    b.con(go.inputs["Curve"], dense)
    b.con(go.inputs["Stops"], s2p.outputs["Points"])
    return g


def build_display(name, core):
    """Modifier group of the gradient object itself: keeps the wire (tagged `vx_wire`), adds a tube coloured by the
    gradient, balls on the pinned stops and bulges at the percentage stops. The tube's and the balls' radius are the
    "radius" and "stop" values times the square root of the path's current length (`scale_by_length`)."""
    g, b, gi, go = new_tree(name, [("Geometry", "NodeSocketGeometry")], [("Geometry", "NodeSocketGeometry")])
    so = b.new("GeometryNodeSelfObject")
    oi = b.new("GeometryNodeObjectInfo", transform_space='ORIGINAL')
    b.con(oi.inputs[0], so.outputs[0])
    M = oi.outputs["Transform"]
    inv = b.new("FunctionNodeInvertMatrix")
    b.con(inv.inputs[0], M)
    Mi = inv.outputs[0]
    wire = b.store(gi.outputs[0], "vx_wire", 'BOOLEAN', True)
    pos = b.new("GeometryNodeInputPosition").outputs[0]
    wp = b.new("FunctionNodeTransformPoint")
    b.con(wp.inputs[0], pos)
    b.con(wp.inputs[1], M)
    c = b.group(core, "core")
    b.con(c.inputs["Path"], b.set_pos(gi.outputs[0], M))
    b.con(c.inputs["Position"], wp.outputs[0])
    size = b.new("ShaderNodeValue", "radius")
    ball = b.new("ShaderNodeValue", "stop")
    bump, _ = b.named("vx_bump", 'FLOAT')
    circ = b.new("GeometryNodeCurvePrimitiveCircle")
    circ.inputs["Resolution"].default_value = 10
    b.con(circ.inputs["Radius"], size.outputs[0])
    c2m = b.new("GeometryNodeCurveToMesh")
    b.con(c2m.inputs["Curve"], b.set_pos(c.outputs["Curve"], Mi))
    b.con(c2m.inputs["Scale"], b.math('ADD', 1.0, b.math('MULTIPLY', bump, 0.9)))  # bulge at each percentage stop
    b.con(c2m.inputs["Profile Curve"], circ.outputs[0])
    c2m.inputs["Fill Caps"].default_value = True
    ico = b.new("GeometryNodeMeshIcoSphere")
    ico.inputs["Subdivisions"].default_value = 2
    b.con(ico.inputs["Radius"], ball.outputs[0])
    iop = b.new("GeometryNodeInstanceOnPoints")
    b.con(iop.inputs["Points"], b.set_pos(c.outputs["Stops"], Mi))
    smooth = b.new("GeometryNodeSetShadeSmooth")
    b.con(smooth.inputs[0], ico.outputs[0])
    b.con(iop.inputs["Instance"], smooth.outputs[0])
    rz = b.new("GeometryNodeRealizeInstances")
    b.con(rz.inputs[0], iop.outputs[0])
    j1 = b.new("GeometryNodeJoinGeometry")
    b.con(j1.inputs[0], c2m.outputs[0])
    b.con(j1.inputs[0], rz.outputs[0])
    dec = b.group(srgb_group(SRGB_DECODE))
    b.con(dec.inputs[0], c.outputs["Color"])
    skin = b.store(j1.outputs[0], "vx_display", 'FLOAT_COLOR', dec.outputs[0], 'CORNER')
    j2 = b.new("GeometryNodeJoinGeometry")
    b.con(j2.inputs[0], skin)
    b.con(j2.inputs[0], wire)
    b.con(go.inputs[0], j2.outputs[0])
    scale_by_length(g)
    return g


def scale_by_length(g):
    """Make a display group's tube and ball radius its "radius" and "stop" values times the square root of the path's
    current length (in the object's own space: its scale applies on top, as to the tube), so short paths are not drawn
    tiny nor long ones huge. Added to a group of an older file: one with absolute radii (its "vx_radius", the radius at
    creation, is dropped) or one scaled by the length itself."""
    if "sqrt" in g.nodes:
        return
    b = B(g)
    if "length" not in g.nodes:
        kind = lambda t: next(n for n in g.nodes if n.bl_idname == t)
        length = b.new("GeometryNodeCurveLength", "length")
        b.con(length.inputs[0], kind("GeometryNodeCurveToMesh").inputs["Curve"].links[0].from_socket)
        for value, target in (("radius", "GeometryNodeCurvePrimitiveCircle"), ("stop", "GeometryNodeMeshIcoSphere")):
            b.con(kind(target).inputs["Radius"], b.math('MULTIPLY', g.nodes[value].outputs[0], length.outputs[0]))
        g.pop("vx_radius", None)
    length = g.nodes["length"].outputs[0]
    root = b.new("ShaderNodeMath", "sqrt", operation='SQRT')
    targets = [link.to_socket for link in length.links]
    b.con(root.inputs[0], length)
    for t in targets:
        b.con(t, root.outputs[0])


def _same(a, b):
    """Two lists of points (tuples of numbers or of tuples of numbers) equal to float precision."""
    def flat(xs):
        return [v for x in xs for y in x for v in (y if isinstance(y, tuple) else (y,))]
    fa, fb = flat(a), flat(b)
    return len(a) == len(b) and len(fa) == len(fb) and all(abs(x - y) < 1e-6 for x, y in zip(fa, fb))


def fill_ramp(cr, items):
    """items: [(position, rgba)], at most 32 (a Color Ramp's limit). Left alone when it holds them already."""
    items = sorted(items, key=lambda x: x[0])
    el = cr.elements
    if _same([(e.position, tuple(e.color)) for e in el], items):
        return
    while len(el) > 1:
        el.remove(el[-1])
    el[0].position, el[0].color = items[0]
    for pos, c in items[1:]:
        el.new(pos).color = c
    cr.interpolation = 'LINEAR'
    cr.color_mode = 'RGB'


def fill_marks(mapping, positions):
    """Float curve that is 0 everywhere except a narrow bulge (peak 1) at each position. Left alone when it is that
    curve already."""
    pts = [(0.0, 0.0), (1.0, 0.0)]
    for p in positions:
        pts += [(max(p - MARK, 0.0), 0.0), (p, 1.0), (min(p + MARK, 1.0), 0.0)]
    pts.sort()
    cps = mapping.curves[0].points
    if _same([tuple(cp.location) for cp in cps], pts):
        return
    while len(cps) > 2:
        cps.remove(cps[-1])
    while len(cps) < len(pts):
        cps.new(0.0, 0.0)
    for cp, (x, y) in zip(cps, pts):
        cp.location = (x, y)
        cp.handle_type = 'VECTOR'
    mapping.update()
