# Spike F: what replaces the single Color Ramp (no cap on gradient stops).
#
# Run:  /opt/games/steam_library/steamapps/common/Blender/blender -b --factory-startup \
#         --python tests/spikes/spike_f_stop_table.py -- [--rounds 3] [--reps 3] [--grid 500] [--skip-timing]
#
# Variants (all produce a colour per element from t = Position.x * Scale + Offset, stored as colour attribute):
#   R    one Color Ramp (<= 32 stops)                     reference for cost
#   C    chained Color Ramps (31 new stops per ramp) picked by Index Switch on t
#   A    stop table (mesh: t + color per point) on an Object, branch-free binary search, Sample Index gathers
#   L    same search, but the table is first turned into Lists (Field to List) and read with List Get Item
#   S    stop table as a polyline (x = t), colour read with Sample Curve by length
#   B256 / B1024 / B4096   baked strip of N colours on a mesh, 2 gathers + lerp
#   BI   baked 1024 px float Image read with Image Texture node (linear)
#   T0   no lookup at all (grey = t): baseline for the lookup cost
import sys, os, time, math, random, statistics, json
sys.dont_write_bytecode = True
import numpy as np
import bpy

ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def arg(name, default, cast=int):
    return cast(ARGS[ARGS.index(name) + 1]) if name in ARGS else default


ROUNDS, REPS, GRID = arg("--rounds", 3), arg("--reps", 3), arg("--grid", 500)
SKIP_TIMING = "--skip-timing" in ARGS
EXTRA = "--extra" in ARGS      # more stops in the accuracy run + save/reload/purge test of the table object
USE_MOD_TIME = False
AMP = arg("--amp", 1)       # evaluate the lookup AMP times per corner (t shifted) to lift it out of the fixed mesh-copy cost
K_STEPS = arg("--steps", 12)          # binary search depth: up to 2**K_STEPS - 1 stops
OUT = "vx"


# ============================================================ node builder
def sk(socks, name=None, typ=None):
    c = [x for x in socks if x.enabled and (name is None or x.name == name) and (typ is None or x.type == typ)]
    if not c:
        raise KeyError(f"socket {name} {typ} in {[(x.name, x.type, x.enabled) for x in socks]}")
    return c[0]


class B:
    def __init__(s, ng):
        s.ng, s.N, s.L = ng, ng.nodes, ng.links

    def new(s, t, **props):
        n = s.N.new(t)
        for k, v in props.items():
            setattr(n, k, v)
        return n

    def con(s, dst, src):
        if isinstance(src, bpy.types.NodeSocket):
            s.L.new(src, dst)
        elif src is not None:
            dst.default_value = src

    def math(s, op, a, b=None):
        n = s.new("ShaderNodeMath", operation=op)
        s.con(n.inputs[0], a)
        s.con(n.inputs[1], b)
        return n.outputs[0]

    def imath(s, op, a, b=None):
        n = s.new("FunctionNodeIntegerMath", operation=op)
        s.con(n.inputs[0], a)
        if b is not None:
            s.con(n.inputs[1], b)
        return n.outputs[0]

    def compare(s, op, a, b):
        n = s.new("FunctionNodeCompare", data_type='FLOAT', operation=op)
        s.con(sk(n.inputs, "A", 'VALUE'), a)
        s.con(sk(n.inputs, "B", 'VALUE'), b)
        return n.outputs[0]

    def named(s, name, dt):
        n = s.new("GeometryNodeInputNamedAttribute", data_type=dt)
        s.con(n.inputs["Name"], name)
        return sk(n.outputs, "Attribute")

    def sample_index(s, geo, dt, value, index, domain='POINT'):
        n = s.new("GeometryNodeSampleIndex", data_type=dt, domain=domain, clamp=True)
        s.con(n.inputs["Geometry"], geo)
        s.con(sk(n.inputs, "Value"), value)
        s.con(n.inputs["Index"], index)
        return sk(n.outputs, "Value")

    def mix(s, fac, a, b_):
        n = s.new("ShaderNodeMix", data_type='RGBA')
        s.con(sk(n.inputs, "Factor", 'VALUE'), fac)
        s.con(sk(n.inputs, "A", 'RGBA'), a)
        s.con(sk(n.inputs, "B", 'RGBA'), b_)
        return sk(n.outputs, "Result", 'RGBA')

    def clamp01(s, v):
        n = s.new("ShaderNodeClamp")
        s.con(n.inputs["Value"], v)
        n.inputs["Min"].default_value, n.inputs["Max"].default_value = 0.0, 1.0
        return n.outputs[0]

    def point_count(s, geo, comp='MESH'):
        n = s.new("GeometryNodeAttributeDomainSize", component=comp)
        s.con(n.inputs[0], geo)
        return n.outputs["Point Count"]


def count_nodes(ng):
    return sum(1 + (count_nodes(n.node_tree) if n.type == 'GROUP' and n.node_tree else 0) for n in ng.nodes)


# ============================================================ colour functions (build lookup from t)
# each takes (b, t, ctx) and returns an RGBA socket. ctx: table geometry socket, lut geometry, image socket, stops.
def f_none(b, t, ctx):
    n = b.new("FunctionNodeCombineColor", mode='RGB')
    for i in range(3):
        b.con(n.inputs[i], t)
    n.inputs[3].default_value = 1.0
    return n.outputs[0]


def fill_ramp(cr, pos, col):
    el = cr.elements
    while len(el) > 1:
        el.remove(el[-1])
    el[0].position, el[0].color = float(pos[0]), tuple(col[0])
    for p, c in zip(pos[1:], col[1:]):
        el.new(float(p)).color = tuple(c)
    cr.interpolation = 'LINEAR'
    cr.color_mode = 'RGB'


def ramp_node(b, t, pos, col):
    r = b.new("ShaderNodeValToRGB")
    b.con(r.inputs[0], t)
    fill_ramp(r.color_ramp, pos, col)
    return r.outputs["Color"]


def f_ramp(b, t, ctx):
    pos, col = ctx["stops"]
    assert len(pos) <= 32
    return ramp_node(b, t, pos, col)


CHUNK = 31      # own stops per chained ramp (the 32nd slot holds the first stop of the next chunk)


def f_chain(b, t, ctx):
    pos, col = ctx["stops"]
    n = len(pos)
    starts = list(range(0, n, CHUNK)) or [0]
    if len(starts) == 1:
        return ramp_node(b, t, pos, col)
    ramps = []
    for s in starts:
        e = min(s + CHUNK + 1, n)
        if e - s < 2 and s > 0:                    # a lone trailing stop: keep the previous stop as neighbour
            s -= 1
        ramps.append(ramp_node(b, t, pos[s:e], col[s:e]))
    # chunk i is valid for t < pos[starts[i+1]]; index = number of boundaries <= t
    idx = None
    for s in starts[1:]:
        ge = b.compare('GREATER_EQUAL', t, float(pos[s]))
        idx = ge if idx is None else b.imath('ADD', idx, ge)
    sw = b.new("GeometryNodeIndexSwitch", data_type='RGBA')
    while len(sw.index_switch_items) < len(ramps):
        sw.index_switch_items.new()
    b.con(sw.inputs["Index"], idx)
    for i, r in enumerate(ramps):
        b.con(sw.inputs[str(i)], r)
    return sw.outputs[0]


def search(b, t, getT, n_minus_1):
    """Branch-free binary search. getT(index_socket) -> float socket. Returns (lo, hi) int sockets,
    lo = last index with T[lo] <= t (0 if none), hi = min(lo + 1, n - 1)."""
    lo = None
    for k in range(K_STEPS - 1, -1, -1):
        step = 1 << k
        cand = b.imath('ADD', lo, step) if lo is not None else step
        cand = b.imath('MINIMUM', cand, n_minus_1)
        cond = b.compare('LESS_EQUAL', getT(cand), t)
        inc = b.imath('MULTIPLY', cond, step)
        lo = inc if lo is None else b.imath('ADD', lo, inc)
    lo = b.imath('MINIMUM', lo, n_minus_1)
    hi = b.imath('MINIMUM', b.imath('ADD', lo, 1), n_minus_1)
    return lo, hi


def interp(b, t, tlo, thi, clo, chi):
    f = b.clamp01(b.math('DIVIDE', b.math('SUBTRACT', t, tlo), b.math('SUBTRACT', thi, tlo)))
    return b.mix(f, clo, chi)


def table_geo(b, gi):
    oi = b.new("GeometryNodeObjectInfo", transform_space='ORIGINAL')
    b.con(oi.inputs["Object"], gi.outputs["Table"])
    return oi.outputs["Geometry"]


def f_search_gather(b, t, ctx):
    geo = ctx["table"]
    nm1 = b.imath('SUBTRACT', b.point_count(geo), 1)
    tat = b.named("t", 'FLOAT')
    cat = b.named("color", 'FLOAT_COLOR')
    lo, hi = search(b, t, lambda i: b.sample_index(geo, 'FLOAT', tat, i), nm1)
    return interp(b, t, b.sample_index(geo, 'FLOAT', tat, lo), b.sample_index(geo, 'FLOAT', tat, hi),
                  b.sample_index(geo, 'FLOAT_COLOR', cat, lo), b.sample_index(geo, 'FLOAT_COLOR', cat, hi))


def to_list(b, count, items):
    """items: [(name, type, field socket)] -> list sockets (Field to List)"""
    n = b.new("GeometryNodeFieldToList")
    for nm, ty, _ in items:
        n.list_items.new(ty, nm)
    b.con(n.inputs["Count"], count)
    for nm, _, src in items:
        b.con(n.inputs[nm], src)
    return [n.outputs[nm] for nm, _, _ in items]


def list_get(b, lst, ty, index):
    n = b.new("GeometryNodeListGetItem", socket_type=ty)
    b.con(n.inputs["List"], lst)
    b.con(n.inputs["Index"], index)
    return n.outputs["Value"]


def f_search_list(b, t, ctx):
    geo = ctx["table"]
    cnt = b.point_count(geo)
    nm1 = b.imath('SUBTRACT', cnt, 1)
    idx = b.new("GeometryNodeInputIndex").outputs[0]
    tat = b.named("t", 'FLOAT')
    cat = b.named("color", 'FLOAT_COLOR')
    lt, lc = to_list(b, cnt, [("t", 'FLOAT', b.sample_index(geo, 'FLOAT', tat, idx)),
                              ("color", 'RGBA', b.sample_index(geo, 'FLOAT_COLOR', cat, idx))])
    gT = lambda i: list_get(b, lt, 'FLOAT', i)
    lo, hi = search(b, t, gT, nm1)
    return interp(b, t, gT(lo), gT(hi), list_get(b, lc, 'RGBA', lo), list_get(b, lc, 'RGBA', hi))


def f_sample_curve(b, t, ctx):
    m2c = b.new("GeometryNodeMeshToCurve")
    b.con(m2c.inputs[0], ctx["table"])
    sc = b.new("GeometryNodeSampleCurve", mode='LENGTH', data_type='FLOAT_COLOR')
    b.con(sc.inputs["Curves"], m2c.outputs[0])
    b.con(sk(sc.inputs, "Value"), b.named("color", 'FLOAT_COLOR'))
    b.con(sc.inputs["Length"], t)
    return sk(sc.outputs, "Value")


def f_baked(N, via_list=False):
    def fn(b, t, ctx):
        geo = ctx["lut"]
        cat = b.named("color", 'FLOAT_COLOR')
        x = b.math('MULTIPLY', b.clamp01(t), float(N - 1))
        i0 = b.new("FunctionNodeFloatToInt", rounding_mode='FLOOR')
        b.con(i0.inputs[0], x)
        i0 = i0.outputs[0]
        f = b.math('SUBTRACT', x, b.math('FLOOR', x))
        i1 = b.imath('MINIMUM', b.imath('ADD', i0, 1), N - 1)
        return b.mix(f, b.sample_index(geo, 'FLOAT_COLOR', cat, i0), b.sample_index(geo, 'FLOAT_COLOR', cat, i1))
    return fn


def f_image(N):
    def fn(b, t, ctx):
        u = b.math('DIVIDE', b.math('ADD', b.math('MULTIPLY', b.clamp01(t), float(N - 1)), 0.5), float(N))
        cv = b.new("ShaderNodeCombineXYZ")
        b.con(cv.inputs["X"], u)
        cv.inputs["Y"].default_value = 0.5
        it = b.new("GeometryNodeImageTexture", interpolation='Linear', extension='EXTEND')
        b.con(it.inputs["Image"], ctx["image"])
        b.con(it.inputs["Vector"], cv.outputs[0])
        return sk(it.outputs, "Color")
    return fn


# ============================================================ Eval group: t = Position.x * Scale + Offset -> colour attribute
def build_eval(name, fn, stops=None, byte=False, domain='POINT', g=None):
    if g is None:
        g = bpy.data.node_groups.new(name, "GeometryNodeTree")
        for nm, ty in (("Geometry", "NodeSocketGeometry"), ("Scale", "NodeSocketFloat"), ("Offset", "NodeSocketFloat"),
                       ("Table", "NodeSocketObject"), ("Lut", "NodeSocketObject"), ("Image", "NodeSocketImage")):
            it = g.interface.new_socket(nm, in_out="INPUT", socket_type=ty)
            if nm == "Scale":
                it.default_value = 1.0
        g.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    else:
        g.nodes.clear()
    b = B(g)
    gi, go = b.new("NodeGroupInput"), b.new("NodeGroupOutput")
    sx = b.new("ShaderNodeSeparateXYZ")
    b.con(sx.inputs[0], b.new("GeometryNodeInputPosition").outputs[0])
    t = b.math('ADD', b.math('MULTIPLY', sx.outputs["X"], gi.outputs["Scale"]), gi.outputs["Offset"])
    ctx = dict(stops=stops, image=gi.outputs["Image"])
    for key, sock in (("table", "Table"), ("lut", "Lut")):
        oi = b.new("GeometryNodeObjectInfo", transform_space='ORIGINAL')
        b.con(oi.inputs["Object"], gi.outputs[sock])
        ctx[key] = oi.outputs["Geometry"]
    col = fn(b, t, ctx)
    for i in range(1, AMP):
        col = b.mix(1.0 / (i + 1), col, fn(b, b.math('ADD', t, 1e-3 * i), ctx))
    st = b.new("GeometryNodeStoreNamedAttribute", data_type='BYTE_COLOR' if byte else 'FLOAT_COLOR', domain=domain)
    b.con(st.inputs["Geometry"], gi.outputs["Geometry"])
    b.con(st.inputs["Name"], OUT)
    b.con(sk(st.inputs, "Value"), col)
    b.con(go.inputs[0], st.outputs["Geometry"])
    return g


def ident(g, name):
    return next(i.identifier for i in g.interface.items_tree if i.item_type == 'SOCKET' and i.in_out == 'INPUT' and i.name == name)


# ============================================================ data: stops, table, bake
def make_stops(n, seed, ties=True, edge_gap=True):
    rng = np.random.default_rng(seed)
    pos = np.sort(rng.random(n))
    if edge_gap:
        pos = 0.07 + pos * 0.86                 # first > 0, last < 1: exercises clamping
    if ties and n >= 3:
        for _ in range(max(1, n // 7)):         # duplicate positions = hard edges
            i = rng.integers(1, n)
            pos[i] = pos[i - 1]
        for i in (31, 62, 93, 124):             # ties exactly at chunk boundaries
            if i < n:
                pos[i] = pos[i - 1]
        if n >= 6:
            pos[3] = pos[2] = pos[1]            # a triple tie
        pos[1] = pos[0] if n > 4 else pos[1]    # tie on the very first position
    pos = np.sort(pos).astype(np.float32)
    col = rng.random((n, 4)).astype(np.float32)
    return pos, col


def ideal(t, pos, col):
    """piecewise linear, later stop wins at ties, clamped outside."""
    t = np.asarray(t, np.float64)
    pos = pos.astype(np.float64)
    n = len(pos)
    j = np.clip(np.searchsorted(pos, t, side='right') - 1, 0, n - 1)
    k = np.minimum(j + 1, n - 1)
    den = pos[k] - pos[j]
    with np.errstate(all='ignore'):
        f = np.where(den > 0, (t - pos[j]) / den, 0.0)
    f = np.clip(f, 0, 1)[:, None]
    return col[j].astype(np.float64) * (1 - f) + col[k].astype(np.float64) * f


def table_rows(pos, col):
    """anchors at 0 and 1 (needed by the Sample Curve variant, harmless for the others)"""
    pos, col = list(pos), [tuple(c) for c in col]
    if pos[0] > 0:
        pos.insert(0, 0.0)
        col.insert(0, col[0])
    if pos[-1] < 1:
        pos.append(1.0)
        col.append(col[-1])
    return np.array(pos, np.float32), np.array(col, np.float32)


def write_table(me, pos, col):
    """(Re)write the stop table mesh: verts at (t,0,0), chained edges, point attrs t + color."""
    n = len(pos)
    if len(me.vertices) != n:
        me.clear_geometry()
        me.vertices.add(n)
        me.edges.add(n - 1)
        me.edges.foreach_set("vertices", np.stack([np.arange(n - 1), np.arange(1, n)], 1).ravel().astype(np.int32))
        me.attributes.new("t", 'FLOAT', 'POINT')
        me.attributes.new("color", 'FLOAT_COLOR', 'POINT')
    co = np.zeros((n, 3), np.float32)
    co[:, 0] = pos
    me.vertices.foreach_set("co", co.ravel())
    me.attributes["t"].data.foreach_set("value", pos)
    me.attributes["color"].data.foreach_set("color", col.ravel())
    me.update()


def bake(pos, col, N):
    t = np.linspace(0, 1, N)
    return ideal(t, pos, col).astype(np.float32)


# ============================================================ scene plumbing
def clear_scene():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)


def new_obj(name, me, link=True):
    ob = bpy.data.objects.new(name, me)
    if link:
        bpy.context.scene.collection.objects.link(ob)
    return ob


def add_mod(ob, g, **inputs):
    m = ob.modifiers.new("vx", 'NODES')
    m.node_group = g
    for k, v in inputs.items():
        set_in(m, g, k, v)
    return m


def set_in(m, g, name, v):
    """5.2: modifier inputs are no longer reachable as mod[identifier]; use mod.properties.inputs"""
    m.properties.inputs[ident(g, name)]['value'] = v


def evaluated_attr(ob, n, domain_size):
    bpy.context.view_layer.update()
    ev = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
    a = ev.data.attributes[OUT]
    out = np.empty(domain_size * 4, np.float32)
    a.data.foreach_get("color" if a.data_type == 'FLOAT_COLOR' else "color_srgb", out)
    return out.reshape(-1, 4)


def strip_mesh(T):
    me = bpy.data.meshes.new("strip")
    me.vertices.add(len(T))
    co = np.zeros((len(T), 3), np.float32)
    co[:, 0] = T
    me.vertices.foreach_set("co", co.ravel())
    me.update()
    return me


# ============================================================ accuracy
def test_ts(pos):
    dense = np.linspace(-0.05, 1.05, 3001, dtype=np.float32)
    near = []
    for p in np.unique(pos):
        p = np.float32(p)
        near += [p, np.nextafter(p, np.float32(2)), np.nextafter(p, np.float32(-2)), p + np.float32(1e-6), p - np.float32(1e-6)]
    near = np.array(near, np.float32)
    return dense, near


def check(res_col, T, pos, col, near_mask):
    ref = ideal(T, pos, col)
    err = np.abs(res_col.astype(np.float64) - ref).max(axis=1)
    gen = err[~near_mask]
    nr = err[near_mask]
    bad = np.nonzero((err > 1 / 255) & near_mask)[0][:3]
    why = [(float(T[i]), "first" if np.isclose(T[i], pos[0], atol=2e-6) else "last" if np.isclose(T[i], pos[-1], atol=2e-6) else
            "stop#%d" % int(np.abs(pos - T[i]).argmin())) for i in bad]
    return dict(bad_at=why, gen=float(gen.max()), near=float(nr.max()), near_bad=int((nr > 1 / 255).sum()), near_n=int(near_mask.sum()),
                gen_bad=int((gen > 1 / 255).sum()))


class Variants:
    """builds each variant once; stops-dependent ones (R, C) are rebuilt per stop set"""

    def __init__(s):
        s.tab_me = bpy.data.meshes.new("VX_Table")
        s.tab_ob = new_obj("VX_Table", s.tab_me, link=False)       # NOT in any collection: must still evaluate
        s.lut_me = {}
        s.lut_ob = {}
        s.img = {}
        s.groups = {}

    def lut(s, N, pos, col):
        c = bake(pos, col, N)
        me = s.lut_me.setdefault(N, bpy.data.meshes.new(f"VX_Lut{N}"))
        if len(me.vertices) != N:
            me.vertices.add(N)
            me.attributes.new("color", 'FLOAT_COLOR', 'POINT')
        me.attributes["color"].data.foreach_set("color", c.ravel())
        me.update()
        if N not in s.lut_ob:
            s.lut_ob[N] = new_obj(f"VX_Lut{N}", me, link=False)
        return s.lut_ob[N]

    def image(s, N, pos, col):
        c = bake(pos, col, N)
        im = s.img.get(N)
        if im is None:
            im = s.img[N] = bpy.data.images.new(f"VX_Lut{N}", N, 1, alpha=True, float_buffer=True)
            im.colorspace_settings.name = 'Non-Color'
        im.pixels.foreach_set(c.ravel())
        im.update()
        return im


SPECS = {  # name: (color fn, needs)
    "R": f_ramp, "C": f_chain, "A": f_search_gather, "L": f_search_list, "S": f_sample_curve,
    "B256": f_baked(256), "B1024": f_baked(1024), "B4096": f_baked(4096), "BI": f_image(1024), "T0": f_none,
}
BAKED = {"B256": 256, "B1024": 1024, "B4096": 4096}


def group_for(V, name, stops, byte=False, domain='POINT', tag=""):
    fn = SPECS[name]
    key = (name, byte, domain, tag)
    if name in ("R", "C"):
        g = V.groups.get(key)
        g = build_eval(f"vx_{name}_{tag}", fn, stops=stops, byte=byte, domain=domain, g=g)
        V.groups[key] = g
        return g
    if key not in V.groups:
        V.groups[key] = build_eval(f"vx_{name}_{tag}", fn, byte=byte, domain=domain)
    return V.groups[key]


def run_accuracy():
    results = []
    V = Variants()
    clear = lambda: None
    cases = [(2, 1), (5, 2), (32, 3), (33, 4), (100, 5), (300, 6), (300, 7)]
    if EXTRA:
        cases += [(1000, 8), (2000, 9)]
    for n, seed in cases:
        pos, col = make_stops(n, seed)
        if seed == 7:       # no ties, no gap: first stop at 0 and last at 1
            pos, col = make_stops(n, seed, ties=False, edge_gap=False)
            pos[0], pos[-1] = 0.0, 1.0
        dense, near = test_ts(pos)
        T = np.concatenate([dense, near])
        near_mask = np.zeros(len(T), bool)
        near_mask[len(dense):] = True
        tpos, tcol = table_rows(pos, col)
        write_table(V.tab_me, tpos, tcol)
        me = strip_mesh(T)
        ob = new_obj("strip", me)
        for name in SPECS:
            if name == "T0" or (name == "R" and n > 32) or (n >= 1000 and name in ("C", "BI") or n >= 1000 and name in BAKED):
                continue
            g = group_for(V, name, (pos, col), tag=f"acc{n}")
            kw = dict(Table=V.tab_ob, Scale=1.0, Offset=0.0)
            if name in BAKED:
                kw["Lut"] = V.lut(BAKED[name], pos, col)
            if name == "BI":
                kw["Image"] = V.image(1024, pos, col)
            ob.modifiers.clear()
            add_mod(ob, g, **kw)
            try:
                got = evaluated_attr(ob, n, len(T))
                r = check(got, T, pos, col, near_mask)
            except Exception as e:  # report, do not abort the spike
                r = dict(error=repr(e)[:200])
            r.update(variant=name, n=n, seed=seed, nodes=count_nodes(g))
            results.append(r)
        bpy.data.objects.remove(ob)
        bpy.data.meshes.remove(me)
    return results


# ============================================================ timing
def time_update(ob, mod, g, k):
    set_in(mod, g, "Offset", 0.5 + 1e-7 * k * ((k % 7) + 1))
    ob.update_tag()
    t0 = time.perf_counter()
    bpy.context.view_layer.update()
    wall = (time.perf_counter() - t0) * 1000
    return mod.execution_time * 1000 if USE_MOD_TIME else wall      # modifier-only time excludes mesh copy / depsgraph


def make_setup(V, me, name, n, pos, col):
    """one object with the variant's modifier, alone in the scene (objects sharing the mesh would all re-evaluate)"""
    tpos, tcol = table_rows(pos, col)
    write_table(V.tab_me, tpos, tcol)
    if name == "R32":
        stops = make_stops(32, 12, ties=False)
    else:
        stops = (pos, col)
    g = group_for(V, "R" if name == "R32" else name, stops, byte=True, domain='CORNER', tag=f"t{n}")
    ob = new_obj(f"m_{name}_{n}", me)
    kw = dict(Table=V.tab_ob, Scale=0.55, Offset=0.5)
    if name in BAKED:
        kw["Lut"] = V.lut(BAKED[name], pos, col)
    if name == "BI":
        kw["Image"] = V.image(1024, pos, col)
    m = add_mod(ob, g, **kw)
    bpy.context.view_layer.update()          # warm-up: builds the lazy-function graph, caches
    return ob, m, g


def drop(ob):
    bpy.data.objects.remove(ob)


def run_timing():
    # big mesh: grid with GRID x GRID quads = 4*GRID^2 corners
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=GRID, y_subdivisions=GRID, size=2)
    grid = bpy.context.active_object
    me = grid.data
    ncorners = len(me.loops)
    bpy.data.objects.remove(grid)
    V = Variants()
    samples, nodes = {}, {}
    names = ["T0", "R32", "C", "A", "L", "S", "B256", "B1024", "B4096", "BI"]
    for rnd in range(ROUNDS):
        for n in (5, 100, 300):
            pos, col = make_stops(n, 11)
            for name in names:
                ob, m, g = make_setup(V, me, name, n, pos, col)
                for r in range(REPS):
                    samples.setdefault((name, n), []).append(time_update(ob, m, g, rnd * 100 + r))
                nodes[(name, n)] = count_nodes(g)
                drop(ob)
    base = {n: min(samples[("T0", n)]) for n in (5, 100, 300)}
    rows = [dict(variant=nm, n=n, min=min(v), med=statistics.median(v), lookup_ms=min(v) - base[n], nodes=nodes[(nm, n)])
            for (nm, n), v in samples.items()]
    # colour / position / count changes
    extra = []
    for n in (100, 300):
        pos, col = make_stops(n, 11)
        for name in ("A", "S"):
            ob, m, g = make_setup(V, me, name, n, pos, col)
            tpos, tcol = table_rows(pos, col)
            py, ev = [], []
            for i in range(7):
                t0 = time.perf_counter()
                V.tab_me.attributes["color"].data[i + 3].color = (random.random(), random.random(), random.random(), 1.0)
                V.tab_me.update()
                py.append((time.perf_counter() - t0) * 1000)
                t0 = time.perf_counter()
                bpy.context.view_layer.update()      # the table object's change propagates by the object relation alone
                ev.append((time.perf_counter() - t0) * 1000)
            extra.append(dict(what=f"{name}: one stop colour change", n=n, python_ms=min(py), reeval_ms=min(ev)))
            t0 = time.perf_counter()
            V.tab_me.attributes["color"].data.foreach_set("color", np.random.rand(len(tcol) * 4).astype(np.float32))
            V.tab_me.update()
            extra.append(dict(what=f"{name}: all colours", n=n, python_ms=(time.perf_counter() - t0) * 1000))
            pos2 = tpos.copy()
            pos2[5] = (pos2[4] + pos2[6]) / 2
            t0 = time.perf_counter()
            write_table(V.tab_me, pos2, tcol)
            py_ms = (time.perf_counter() - t0) * 1000
            t0 = time.perf_counter()
            bpy.context.view_layer.update()
            extra.append(dict(what=f"{name}: one stop position change", n=n, python_ms=py_ms, reeval_ms=(time.perf_counter() - t0) * 1000))
            p3, c3 = np.append(tpos, np.float32(0.999)), np.vstack([tcol, tcol[-1]])
            t0 = time.perf_counter()
            write_table(V.tab_me, p3, c3)
            py_ms = (time.perf_counter() - t0) * 1000
            t0 = time.perf_counter()
            bpy.context.view_layer.update()
            extra.append(dict(what=f"{name}: count +1", n=n, python_ms=py_ms, reeval_ms=(time.perf_counter() - t0) * 1000))
            drop(ob)
        # chained ramps: colour change is a ramp element write; count change rebuilds the nodes
        ob, m, g = make_setup(V, me, "C", n, pos, col)
        ramp = next(x for x in g.nodes if x.type == 'VALTORGB')
        py, ev = [], []
        for i in range(7):
            t0 = time.perf_counter()
            ramp.color_ramp.elements[1].color = (random.random(), random.random(), random.random(), 1.0)
            py.append((time.perf_counter() - t0) * 1000)
            t0 = time.perf_counter()
            bpy.context.view_layer.update()
            ev.append((time.perf_counter() - t0) * 1000)
        extra.append(dict(what="C: one stop colour change", n=n, python_ms=min(py), reeval_ms=min(ev)))
        p2, c2 = make_stops(n + 1, 11)
        t0 = time.perf_counter()
        build_eval("x", f_chain, stops=(p2, c2), byte=True, domain='CORNER', g=g)
        py_ms = (time.perf_counter() - t0) * 1000
        t0 = time.perf_counter()
        bpy.context.view_layer.update()
        extra.append(dict(what="C: count +1 (rebuild all nodes)", n=n, python_ms=py_ms, reeval_ms=(time.perf_counter() - t0) * 1000))
        drop(ob)
    return ncorners, rows, extra


def run_persistence():
    """table object lives in no collection: does it survive save/reload, purge, and still evaluate?"""
    import tempfile
    clear_scene()
    for d in (bpy.data.meshes, bpy.data.node_groups):
        for x in list(d):
            d.remove(x)
    V = Variants()
    pos, col = make_stops(40, 21)
    tpos, tcol = table_rows(pos, col)
    write_table(V.tab_me, tpos, tcol)
    T = np.linspace(-0.05, 1.05, 500, dtype=np.float32)
    me = strip_mesh(T)
    ob = new_obj("strip", me)
    g = group_for(V, "S", None, tag="p")
    add_mod(ob, g, Table=V.tab_ob, Scale=1.0, Offset=0.0)
    print("table object users:", V.tab_ob.users, "scene objects:", [o.name for o in bpy.context.scene.objects])
    path = os.path.join(tempfile.mkdtemp(prefix="vxspike_"), "persist.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path, check_existing=False)
    bpy.ops.wm.open_mainfile(filepath=path)
    ob = bpy.data.objects["strip"]
    print("after reload, objects in file:", sorted(o.name for o in bpy.data.objects), "table users:", bpy.data.objects["VX_Table"].users)
    bpy.ops.outliner.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)
    print("after purge, objects in file:", sorted(o.name for o in bpy.data.objects), "meshes:", sorted(m.name for m in bpy.data.meshes))
    got = evaluated_attr(ob, 0, len(T))
    print("evaluates after reload+purge, max err:", float(np.abs(got - ideal(T, tpos, tcol)).max()))


# ============================================================ main
def main():
    print("Blender", bpy.app.version_string)
    clear_scene()
    print("(the stop-table object is created WITHOUT linking it to any collection)")
    print("== accuracy (err in colour units; 1/255 = %.5f)" % (1 / 255))
    acc = run_accuracy()
    worst = {}
    for r in acc:
        print(json.dumps(r))
    if EXTRA:
        run_persistence()
    if not SKIP_TIMING:
        print("== timing")
        nc, rows, extra = run_timing()
        print("corners", nc)
        for r in rows:
            print(json.dumps({k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.items()}))
        for r in extra:
            print(json.dumps({k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()}))


main()
