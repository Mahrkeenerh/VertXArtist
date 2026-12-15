"""Gradient path reading and the stop list logic, ported from the path-gradient demo.

A path is a wire mesh: one continuous open line. Point attributes: `vx_stop` (FLOAT, >= 0.999 = pinned stop),
`vx_start` (FLOAT), `vx_color` (FLOAT_VECTOR: a pinned stop's colour, display space) and `vx_first` (FLOAT: on a
pinned point, how many percentage stops come before it in the stop list). Both ends are always pinned. The start is
the end with the larger `vx_start` (equal: the lower vertex index); a sync keeps it 1 on the start and 0 on the end.
All of these live on the points so that Blender carries them through every edit and its own undo (an extruded point
copies its source's, a subdivided one gets its neighbours' mean): when the start is deleted, the end nearer to it
becomes the start; a span's percentage stops stay after the pinned stop they follow, and a deleted one's span joins
the one before. Stops are an ordered list of (kind, colour, percent): PINNED to a point, or PERCENT between the
neighbouring pinned stops.
"""
import math

import bmesh

PINNED, PERCENT = 'PINNED', 'PERCENT'
STOP, START, COLOR, FIRST = "vx_stop", "vx_start", "vx_color", "vx_first"
MAX_STOPS = 32  # one Color Ramp holds 32 elements
WHITE = (1.0, 1.0, 1.0)


def read_path(me):
    """Positions, flags, colours, selection, edges and face count of a path mesh (edit mesh if in Edit Mode)."""
    if me.is_editmode:
        bm = bmesh.from_edit_mesh(me)
        ls, lm, lf = (bm.verts.layers.float.get(n) for n in (STOP, START, FIRST))
        lc = bm.verts.layers.float_vector.get(COLOR)
        ix = {v: i for i, v in enumerate(bm.verts)}
        return dict(co=[v.co.copy() for v in bm.verts], stop=[v[ls] if ls else 0.0 for v in bm.verts],
                    start=[v[lm] if lm else 0.0 for v in bm.verts], first=[v[lf] if lf else 0.0 for v in bm.verts],
                    color=[tuple(v[lc]) if lc else WHITE for v in bm.verts], sel=[v.select for v in bm.verts],
                    edges=[(ix[e.verts[0]], ix[e.verts[1]]) for e in bm.edges], faces=len(bm.faces))
    n = len(me.vertices)

    def attr(nm, key, default):
        a = me.attributes.get(nm)
        return [getattr(d, key) for d in a.data] if a and a.domain == 'POINT' and len(a.data) == n else [default] * n
    return dict(co=[v.co.copy() for v in me.vertices], stop=attr(STOP, "value", 0.0), start=attr(START, "value", 0.0),
                first=attr(FIRST, "value", 0.0), color=[tuple(c) for c in attr(COLOR, "vector", WHITE)],
                sel=[False] * n, edges=[tuple(e.vertices) for e in me.edges], faces=len(me.polygons))


def order_path(p):
    """Vertex indices from start to end, or an error text if this is not one continuous open line."""
    n = len(p["co"])
    if p["faces"]:
        return None, "The path contains faces."
    if n < 2 or not p["edges"]:
        return None, "The path needs two connected points."
    adj = [[] for _ in range(n)]
    for a, b in p["edges"]:
        adj[a].append(b)
        adj[b].append(a)
    if any(len(a) > 2 for a in adj):
        return None, "The path branches."
    if any(len(a) == 0 for a in adj):
        return None, "The path has a loose point."
    ends = [i for i in range(n) if len(adj[i]) == 1]
    if not ends:
        return None, "The path is a closed loop."
    if len(ends) > 2:
        return None, f"The path is in {len(ends) // 2} separate pieces."
    start = max(ends, key=lambda i: (p["start"][i], -i))  # the rule the core group follows (gradients/nodes.py)
    order, prev, cur = [start], None, start
    while True:
        nxt = [x for x in adj[cur] if x != prev]
        if not nxt:
            break
        prev, cur = cur, nxt[0]
        order.append(cur)
    if len(order) < n:
        return None, "The path has a separate closed loop."
    return order, ""


def pinned(p, order):
    """(vertex index, position, arc length) of every pinned stop, start to end."""
    out, arc = [], 0.0
    for k, i in enumerate(order):
        if k:
            arc += (p["co"][i] - p["co"][order[k - 1]]).length
        if k in (0, len(order) - 1) or p["stop"][i] >= 0.999:
            out.append((i, p["co"][i].copy(), arc))
    return out


def write_points(me, name, values):
    """values: {vertex index: value} of the point attribute `name` (a float, or a colour for COLOR)."""
    vec = name == COLOR
    if me.is_editmode:
        bm = bmesh.from_edit_mesh(me)
        layers = bm.verts.layers.float_vector if vec else bm.verts.layers.float
        lay = layers.get(name) or layers.new(name)
        bm.verts.ensure_lookup_table()
        for i, val in values.items():
            bm.verts[i][lay] = val
        bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)
    else:
        a = me.attributes.get(name) or me.attributes.new(name, 'FLOAT_VECTOR' if vec else 'FLOAT', 'POINT')
        for i, val in values.items():
            setattr(a.data[i], "vector" if vec else "value", val)
        me.update()


def spans(stops):
    """[(entry index, kind, span index, fraction in span)] for a list of (kind, colour, percent)."""
    out, k = [], -1
    for i, (kind, _, pc) in enumerate(stops):
        if kind == PINNED:
            k += 1
            out.append((i, PINNED, k, 0.0))
        else:
            out.append((i, PERCENT, max(k, 0), min(max(pc / 100, 0.0), 1.0)))
    return out


def ramp_items(stops):
    """[(ramp position 0-1, colour)] of a stop list, and the positions of its percentage stops."""
    k1 = max(sum(s[0] == PINNED for s in stops) - 1, 1)
    items, marks = [], []
    for i, kind, k, f in spans(stops):
        pos = min((k + f) / k1, 1.0)
        items.append((pos, stops[i][1]))
        if kind == PERCENT:
            marks.append(pos)
    return items, marks


def with_pins(stops, colors, firsts):
    """The stop list for the path's pinned stops, of these colours (start to end): the percentage stops keep their
    order; before each pinned stop come those its point's `vx_first` counts (`firsts`; rounded up: a point subdivided
    between two pinned ones leaves their span's stops before it), before the end all of them."""
    pcs = [s for s in stops if s[0] == PERCENT]
    out, a = [(PINNED, tuple(colors[0]), 0.0)], 0
    for k, c in enumerate(colors[1:], 1):
        b = len(pcs) if k == len(colors) - 1 else min(max(math.ceil(firsts[k] - 1e-3), a), len(pcs))
        out += [*pcs[a:b], (PINNED, tuple(c), 0.0)]
        a = b
    return out


def write_pins(me, stops):
    """Each pinned point of the path takes the colour of its stop in `stops` and its `vx_first` (nothing on a broken
    path)."""
    p = read_path(me)
    order, err = order_path(p)
    at = [] if err else [i for i, _, _ in pinned(p, order)]
    pins = [(c, sum(s[0] == PERCENT for s in stops[:j])) for j, (kind, c, _) in enumerate(stops) if kind == PINNED]
    write_points(me, COLOR, {i: tuple(c) for i, (c, _) in zip(at, pins)})
    write_points(me, FIRST, {i: float(n) for i, (_, n) in zip(at, pins)})


def _colour_at(placed, a):
    """Colour at arc length `a` of stops placed as [(arc, _, kind, colour)], sorted by arc."""
    if a <= placed[0][0]:
        return placed[0][3]
    for (a0, _, _, c0), (a1, _, _, c1) in zip(placed, placed[1:]):
        if a <= a1:
            f = (a - a0) / (a1 - a0) if a1 > a0 else 0.0
            return tuple(x + (y - x) * f for x, y in zip(c0, c1))
    return placed[-1][3]


def pin_at(stops, arcs, new):
    """The stop list with new pinned stops at arc lengths `new`, each of the colour the gradient shows there, on a path
    whose pinned stops lie at arc lengths `arcs`; every other stop keeps its place along the path."""
    placed, k = [], -1
    for kind, col, pc in stops:
        if kind == PINNED:
            k += 1
            placed.append((arcs[k], 0, kind, tuple(col)))
        else:
            a0, a1 = arcs[max(k, 0)], arcs[min(max(k, 0) + 1, len(arcs) - 1)]
            placed.append((a0 + (a1 - a0) * pc / 100, 1, kind, tuple(col)))
    placed.sort(key=lambda q: q[:2])
    placed = sorted(placed + [(a, 0, PINNED, _colour_at(placed, a)) for a in new], key=lambda q: q[:2])
    pins = [a for a, _, kind, _ in placed if kind == PINNED]
    out, k = [], -1
    for a, _, kind, col in placed:
        if kind == PINNED:
            k += 1
            out.append((PINNED, col, 0.0))
        else:
            a0, a1 = pins[k], pins[min(k + 1, len(pins) - 1)]
            out.append((PERCENT, col, 100 * (a - a0) / (a1 - a0) if a1 > a0 else 0.0))
    return out


def reverse(stops):
    """The stop list with the colours in reverse order along the path; percentage stops mirrored in their spans."""
    pts = [c for k, c, _ in stops if k == PINNED][::-1]
    n = len(pts)
    groups, cur = [[] for _ in range(max(n - 1, 1))], -1
    for kind, col, pc in stops:
        if kind == PINNED:
            cur += 1
        elif 0 <= cur < len(groups):
            groups[cur].append((col, pc))
    out = []
    for j in range(n):
        out.append((PINNED, pts[j], 0.0))
        if j < n - 1:
            for col, pc in sorted(groups[n - 2 - j], key=lambda q: -q[1]):
                out.append((PERCENT, col, 100 - pc))
    return out
