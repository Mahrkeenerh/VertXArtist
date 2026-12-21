"""Gradients: the ported path / stop logic against the demo's own functions, the ported core nodes against the demo's
core group on the same geometry; on real gradient objects: colours following the path, stop list behaviour, renames,
the 32-stop limit, removal, and the copies rule.

The demo (sessions/gradient_demo/vx_paths.py) is imported as the reference and never registered or modified.
"""
import importlib.util
import os
import random
import tempfile
from types import SimpleNamespace

import bmesh
import bpy
import numpy as np
from mathutils import Vector
import vx

path = vx.mod("gradients.path")
gnodes = vx.mod("gradients.nodes")
gmodel = vx.mod("gradients.model")
gsync = vx.mod("gradients.sync")
gobjects = vx.mod("gradients.objects")
members = vx.mod("stack.members")
nodes = vx.mod("core.nodes")

_spec = importlib.util.spec_from_file_location("vx_paths_demo", vx.ROOT + "/sessions/gradient_demo/vx_paths.py")
demo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(demo)
KIND = {'POINT': path.PINNED, 'PERCENT': path.PERCENT}
DEMO_KIND = {v: k for k, v in KIND.items()}


class _Stops(list):
    def add(self):
        e = SimpleNamespace(kind='POINT', color=(1.0, 1.0, 1.0), percent=50.0)
        self.append(e)
        return e


def demo_gob(stops):
    """A stand-in gradient object for the demo's functions: only `vx_grad.stops` is read and written."""
    lst = _Stops()
    for kind, col, pc in stops:
        lst.append(SimpleNamespace(kind=DEMO_KIND[kind], color=tuple(col), percent=pc))
    return SimpleNamespace(vx_grad=SimpleNamespace(stops=lst, core="", error=""), name="demo")


def from_demo(gob):
    return [(KIND[e.kind], tuple(e.color), e.percent) for e in gob.vx_grad.stops]


def same_stops(a, b):
    assert len(a) == len(b), (a, b)
    for x, y in zip(a, b):
        assert x[0] == y[0] and abs(x[2] - y[2]) < 1e-9 and np.allclose(x[1], y[1], atol=1e-12), (x, y)


# --- pure functions against the demo ------------------------------------------------------------------------------
def rand_path(rng, n):
    co = [Vector((rng.uniform(-3, 3), rng.uniform(-3, 3), rng.uniform(-3, 3))) for _ in range(n)]
    perm = list(range(n))
    rng.shuffle(perm)
    edges = [(perm[i], perm[i + 1]) for i in range(n - 1)]
    stop = [1.0 if rng.random() < 0.3 else rng.choice((0.0, 0.5)) for _ in range(n)]
    start = [0.0] * n
    if rng.random() < 0.5:
        start[rng.choice((perm[0], perm[-1]))] = 1.0
    return dict(co=co, stop=stop, start=start, sel=[False] * n, edges=edges, faces=0)


def broken(rng, p):
    """Variants that are not one open line: branch, loop, two pieces, loose point, faces."""
    n = len(p["co"])
    out = []
    q = dict(p, edges=p["edges"] + [(p["edges"][0][0], p["edges"][-1][1])])
    out.append(q)  # closed loop
    q = dict(p, edges=p["edges"][:n // 2 - 1] + p["edges"][n // 2:])
    out.append(q)  # two pieces
    q = dict(p, co=p["co"] + [Vector((9, 9, 9))], stop=p["stop"] + [0.0], start=p["start"] + [0.0],
             edges=p["edges"] + [(p["edges"][n // 2][0], n)])
    out.append(q)  # branch
    q = dict(p, co=p["co"] + [Vector((9, 9, 9))], stop=p["stop"] + [0.0], start=p["start"] + [0.0])
    out.append(q)  # loose point
    out.append(dict(p, faces=1))
    out.append(dict(p, edges=[]))
    return out


def test_order_path_and_pinned_match_demo():
    rng = random.Random(7)
    seen_err = set()
    for _ in range(150):
        p = rand_path(rng, rng.randint(2, 12))
        for q in [p] + (broken(rng, p) if len(p["co"]) >= 6 else []):
            mine, theirs = path.order_path(q), demo.order_path(q)
            assert mine == theirs, (mine, theirs)
            seen_err.add(mine[1])
            if not mine[1]:
                a, b = path.pinned(q, mine[0]), demo.pinned(q, theirs[0])
                assert [(i, tuple(c), x) for i, c, x in a] == [(i, tuple(c), x) for i, c, x in b]
    assert len(seen_err) >= 6, seen_err  # the cases exercised every error text and the valid one


def test_spans_match_demo():
    rng = random.Random(3)
    for _ in range(100):
        stops = random_stops(rng, rng.randint(2, 6))
        mine = path.spans(stops)
        theirs = demo.spans(demo_gob(stops).vx_grad)
        assert [(i, k, s, f) for i, k, s, f in mine] == [(i, KIND[k], s, f) for i, k, s, f in theirs]


def random_stops(rng, n_pins):
    out = []
    for j in range(n_pins):
        out.append((path.PINNED, (rng.random(), rng.random(), rng.random()), 0.0))
        if j < n_pins - 1:
            for _ in range(rng.randint(0, 2)):
                out.append((path.PERCENT, (rng.random(), rng.random(), rng.random()), rng.uniform(0, 100)))
    return out


def test_reverse_matches_demo():
    rng = random.Random(5)
    for _ in range(60):
        stops = random_stops(rng, rng.randint(2, 6))
        g = demo_gob(stops)
        demo._grad = lambda ctx, name: g  # the demo operator looks its object up by name; hand it ours
        demo.VXP_OT_reverse.execute(SimpleNamespace(name="demo"), None)
        same_stops(path.reverse(stops), from_demo(g))


def test_hand_cases():
    """Behaviour the owner decided, written out (not taken from the demo)."""
    red, green, blue, grey = (1.0, 0, 0), (0, 1.0, 0), (0, 0, 1.0), (0.5, 0.5, 0.5)
    old = [(path.PINNED, red, 0.0), (path.PERCENT, green, 50.0), (path.PINNED, blue, 0.0)]
    # the path's pinned stops and colours win; the percentage stops keep their place in the list
    assert path.with_pins(old, [grey, red], [0, 1]) == [(path.PINNED, grey, 0.0), old[1], (path.PINNED, red, 0.0)]
    # more pinned stops (an extruded end copies its source's vx_first): the percentage stop stays where it was
    assert path.with_pins(old, [red, blue, blue], [0, 1, 1]) == [*old, (path.PINNED, blue, 0.0)]
    # a point subdivided between the two (vx_first 0.5): it stays in the first span
    assert path.with_pins(old, [red, blue, blue], [0, 0.5, 1]) == [*old, (path.PINNED, blue, 0.0)]
    # fewer (the middle one dissolved): its span joins the one before
    three = [(path.PINNED, red, 0.0), (path.PINNED, grey, 0.0), (path.PERCENT, green, 50.0), (path.PINNED, blue, 0.0)]
    assert path.with_pins(three, [red, blue], [0, 1]) == [three[0], three[2], (path.PINNED, blue, 0.0)]
    # Ctrl+Z of that (the points back, the list as it is now): the percentage stop is after the middle one again
    assert path.with_pins(path.with_pins(three, [red, blue], [0, 1]), [red, grey, blue], [0, 0, 1]) == three
    # pin the middle point, where the 50 % stop sits: the new stop takes the colour the gradient had there; the
    # percent stop is kept at 0 % of the next span (the demo's behaviour, kept)
    assert path.pin_at(old, [0.0, 2.0], [1.0]) == [(path.PINNED, red, 0.0), (path.PINNED, green, 0.0),
                                                   (path.PERCENT, green, 0.0), (path.PINNED, blue, 0.0)]
    # pin at a quarter: half way between red and green; the percent stop keeps its place (now 1/3 into its span)
    new = path.pin_at(old, [0.0, 2.0], [0.5])
    assert [k for k, _, _ in new] == [path.PINNED, path.PINNED, path.PERCENT, path.PINNED]
    assert np.allclose(new[1][1], (0.5, 0.5, 0)) and abs(new[2][2] - 100 / 3) < 1e-9
    # ramp positions: pinned stops at k / (pins - 1), percent stops inside their span
    items, marks = path.ramp_items([(path.PINNED, red, 0), (path.PERCENT, green, 25.0), (path.PINNED, blue, 0),
                                    (path.PERCENT, red, 50.0), (path.PINNED, green, 0)])
    assert [round(p, 6) for p, _ in items] == [0.0, 0.125, 0.5, 0.75, 1.0] and marks == [0.125, 0.75]


# --- core nodes against the demo's core group --------------------------------------------------------------------
def wire_object(points, pins, name="path"):
    me = bpy.data.meshes.new(name)
    me.from_pydata(points, [(i, i + 1) for i in range(len(points) - 1)], [])
    st = me.attributes.new("vx_stop", 'FLOAT', 'POINT')
    me.attributes.new("vx_start", 'FLOAT', 'POINT').data[0].value = 1.0
    st.data.foreach_set("value", [1.0 if p else 0.0 for p in pins])
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def probe(core, wire, grid):
    """Evaluate `core` on the grid's vertices (world positions), the path taken from `wire`. Returns (n, 4)."""
    ng, b, gi, go = nodes.new_tree("probe", [("Geometry", "NodeSocketGeometry")], [("Geometry", "NodeSocketGeometry")])
    oi = b.new("GeometryNodeObjectInfo", transform_space='ORIGINAL')
    oi.inputs[0].default_value = wire
    c = b.group(core)
    b.con(c.inputs["Path"], b.set_pos(oi.outputs["Geometry"], oi.outputs["Transform"]))
    b.con(c.inputs["Position"], b.new("GeometryNodeInputPosition").outputs[0])
    b.con(go.inputs[0], b.store(gi.outputs[0], "out", 'FLOAT_COLOR', c.outputs["Color"], 'POINT'))
    md = grid.modifiers.new("probe", 'NODES')
    md.node_group = ng
    bpy.context.view_layer.update()
    ev = grid.evaluated_get(bpy.context.evaluated_depsgraph_get())
    a = ev.data.attributes["out"]
    out = np.empty(len(a.data) * 4, np.float32)
    a.data.foreach_get("color", out)
    grid.modifiers.remove(md)
    bpy.data.node_groups.remove(ng)
    return out.reshape(-1, 4)


def test_core_matches_demo_core_all_paths_and_soften():
    vx.reset_file()
    rng = random.Random(2)
    pts = [(0, 0, 0), (1, 0.6, 0.2), (2, -0.3, 0.5), (3, 0.4, -0.2), (4.2, 0.1, 0.3)]
    wire = wire_object(pts, [True, False, True, False, True])
    gme = bpy.data.meshes.new("grid")
    gme.from_pydata([(rng.uniform(-1, 5), rng.uniform(-1.5, 1.5), rng.uniform(-1, 1)) for _ in range(3000)], [], [])
    grid = bpy.data.objects.new("grid", gme)
    bpy.context.scene.collection.objects.link(grid)
    stops = [(path.PINNED, (0.9, 0.1, 0.1), 0.0), (path.PERCENT, (0.1, 0.8, 0.2), 30.0),
             (path.PINNED, (0.2, 0.3, 0.9), 0.0), (path.PERCENT, (1.0, 1.0, 0.0), 70.0),
             (path.PINNED, (0.95, 0.95, 0.95), 0.0)]
    items, _ = path.ramp_items(stops)
    items = [(p, (*c, 1.0)) for p, c in items]
    mine = gnodes.build_core("mine")
    theirs = demo.build_core("theirs")
    for core in (mine, theirs):  # the same display-space colours in both ramps
        for name in ("ramp", "ramp.path"):
            gnodes.fill_ramp(core.nodes[name].color_ramp, items)
    worst, plain = {}, None
    for (_, label, *_), theirs_label in zip(gnodes.PATHS, demo.SMOOTH):  # (the demo's names: same order)
        for soften in (0.0, 0.3):
            for core, name in ((mine, label), (theirs, theirs_label)):
                core.nodes["smooth"].inputs[0].default_value = name
                core.nodes["soften"].outputs[0].default_value = soften
            a, b = probe(mine, wire, grid), probe(theirs, wire, grid)
            assert np.ptp(a[:, :3], axis=0).max() > 0.5, "the probe saw no gradient"
            if soften == 0.0:
                plain = a
            else:  # Soften must really be on in this comparison
                assert np.abs(a - plain).max() > 0.05, "Soften changed nothing"
            err = float(np.abs(a - b).max())
            worst[(label, soften)] = err
            assert err < 1e-4, (label, soften, err)
    print("  max difference to the demo core:", {k: f"{v:.1e}" for k, v in worst.items()})


def test_rounded_and_smooth_bend_any_path_of_three_points():
    """A bent 3-point path: Rounded and Smooth colour the plane differently from Straight (Rounded used to stay
    straight below 4 points); a 2-point path is the same line in every shape."""
    vx.reset_file()
    rng = random.Random(5)
    gme = bpy.data.meshes.new("grid")
    gme.from_pydata([(rng.uniform(-0.5, 2.5), rng.uniform(-0.5, 2.5), 0) for _ in range(2000)], [], [])
    grid = bpy.data.objects.new("grid", gme)
    bpy.context.scene.collection.objects.link(grid)
    core = gnodes.build_core("core")
    gnodes.fill_ramp(core.nodes["ramp"].color_ramp, [(0.0, (0, 0, 0, 1)), (1.0, (1, 1, 1, 1))])
    labels = {p[0]: p[1] for p in gnodes.PATHS}
    for pts, bends in (([(0, 0, 0), (2, 0, 0), (2, 2, 0)], True), ([(0, 0, 0), (2, 2, 0)], False)):
        wire = wire_object(pts, [True] + [False] * (len(pts) - 2) + [True])
        out = {}
        for key, label in labels.items():
            core.nodes["smooth"].inputs[0].default_value = label
            out[key] = probe(core, wire, grid)
        for key in ("THROUGH", "ROUNDED"):
            diff = float(np.abs(out[key] - out["STRAIGHT"]).max())
            assert (diff > 0.05) == bends, (len(pts), key, diff)


# --- real gradient objects ----------------------------------------------------------------------------------------
GREY = np.tile(np.array([200, 150, 100, 255], np.uint8), (256, 1))


def gradient_scene(collection=None):
    """A flat strip (Base: one grey) in a stack with one new gradient (default: black to white, multiply)."""
    vx.reset_file()
    ob = vx.strip(layers={"Base": GREY}, collection=collection)
    vx.activate(ob)
    assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}
    assert bpy.ops.vertx_artist.effect_add(kind='GRADIENT') == {'FINISHED'}
    ng = members.stack_of(ob)
    return ob, ng, ng.vertx_stack.effects[-1].gradient


def expected(ob, gob, c0=(0.0, 0.0, 0.0), c1=(1.0, 1.0, 1.0)):
    """Independent reference for a straight two-stop gradient multiplied over GREY at full strength: each corner's
    vertex projected onto the path segment (world space) gives t; colour = c0 .. c1 at t, in display space."""
    gm = np.array(gob.matrix_world)
    gco = np.array([v.co[:] for v in gob.data.vertices]) @ gm[:3, :3].T + gm[:3, 3]
    start = int(np.argmax([d.value for d in gob.data.attributes["vx_start"].data]))
    a, b = gco[start], gco[1 - start]
    m = np.array(ob.matrix_world)
    co = np.array([v.co[:] for v in ob.data.vertices]) @ m[:3, :3].T + m[:3, 3]
    cv = np.array([lp.vertex_index for lp in ob.data.loops])
    t = np.clip((co - a) @ (b - a) / ((b - a) @ (b - a)), 0, 1)[cv][:, None]
    grad = np.array(c0) * (1 - t) + np.array(c1) * t
    return np.rint(GREY[:, :3] / 255 * grad * 255).astype(int)


def close(out, want, label):
    d = np.abs(out[:, :3].astype(int) - want)
    assert d.max() <= 1, f"{label}: max byte difference {d.max()}"


def stop_op(name, gob, **props):
    with bpy.context.temp_override(vx_gradient=gob):
        return getattr(bpy.ops.vertx_artist, name)(**props)


def test_colours_follow_the_path():
    ob, ng, gob = gradient_scene()
    assert [s.kind for s in gob.vertx_gradient.stops] == [path.PINNED, path.PINNED]
    assert ng.vertx_stack.effects[0].blend == 'MULTIPLY'
    close(vx.evaluated(ob, "Base"), expected(ob, gob), "as created")
    gob.data.vertices[1].co.x -= 20  # shorter path: the far end of the strip saturates at white
    gob.data.update()
    close(vx.evaluated(ob, "Base"), expected(ob, gob), "end point moved")
    gob.location.y += 3  # moving the object moves the path too
    gob.rotation_euler.z = 0.3
    close(vx.evaluated(ob, "Base"), expected(ob, gob), "object moved")
    ob.location.x += 5  # and moving the model
    close(vx.evaluated(ob, "Base"), expected(ob, gob), "model moved")
    vx.activate(gob)
    bpy.ops.object.mode_set(mode='EDIT')  # in Edit Mode, through the edit mesh
    bm = bmesh.from_edit_mesh(gob.data)
    bm.verts.ensure_lookup_table()
    bm.verts[0].co.x += 10
    bmesh.update_edit_mesh(gob.data)
    bpy.ops.object.mode_set(mode='OBJECT')
    close(vx.evaluated(ob, "Base"), expected(ob, gob), "moved in Edit Mode")
    g = gob.vertx_gradient
    g.stops[0].color, g.stops[1].color = (0.2, 0.4, 0.6), (1.0, 0.5, 0.0)
    close(vx.evaluated(ob, "Base"), expected(ob, gob, (0.2, 0.4, 0.6), (1.0, 0.5, 0.0)), "stop colours")
    assert stop_op("stop_reverse", gob) == {'FINISHED'}
    close(vx.evaluated(ob, "Base"), expected(ob, gob, (1.0, 0.5, 0.0), (0.2, 0.4, 0.6)), "reversed")


def test_rename_keeps_effect():
    ob, ng, gob = gradient_scene()
    before = vx.evaluated(ob, "Base")
    gob.name = "Renamed Path"
    gob.data.name = "whatever"
    st = ng.vertx_stack
    assert len(st.effects) == 1 and st.effects[0].gradient == gob and gob.name == "Renamed Path"
    assert (vx.evaluated(ob, "Base") == before).all()
    assert (before[:, :3] != GREY[:, :3]).any()  # control: the gradient does show


def test_33rd_stop_is_refused():
    ob, ng, gob = gradient_scene()
    g = gob.vertx_gradient
    while len(g.stops) < path.MAX_STOPS:
        assert stop_op("stop_add", gob, index=0) == {'FINISHED'}
    ramp = g.core.nodes["ramp"].color_ramp
    assert len(ramp.elements) == path.MAX_STOPS
    assert stop_op("stop_add", gob, index=0) == {'CANCELLED'}
    assert len(g.stops) == path.MAX_STOPS and len(ramp.elements) == path.MAX_STOPS
    # a 33rd made by editing the path (extruding the end) switches the gradient off with a message, no crash
    me = gob.data
    me.vertices.add(1)
    me.vertices[-1].co = me.vertices[1].co + Vector((0, 0, 0.5))
    me.edges.add(1)
    me.edges[-1].vertices = (1, 2)
    me.attributes["vx_stop"].data[2].value = 1.0
    me.update()
    assert (vx.evaluated(ob, "Base") == GREY).all()  # switched off: shows the base
    assert len(g.stops) == 33 and "at most 32" in g.error and not g.core.nodes["valid"].boolean
    stop_op("stop_remove", gob, index=1)  # a percent stop: back to 32, back on
    assert len(g.stops) == 32 and not g.error and g.core.nodes["valid"].boolean


def test_deleting_the_start_after_a_subdivide_keeps_the_direction():
    """Subdivide a two-point path, delete its start: the subdivided point (nearer the old start) becomes the start,
    in the stop list and in the nodes alike; one point carries the start mark, the other end 0."""
    ob, ng, gob = gradient_scene()
    g = gob.vertx_gradient
    g.stops[0].color, g.stops[1].color = (1, 0, 0), (0, 0, 1)
    vx.activate(gob)
    bpy.ops.object.mode_set(mode='EDIT')
    bm = bmesh.from_edit_mesh(gob.data)
    bm.edges.ensure_lookup_table()
    bmesh.ops.subdivide_edges(bm, edges=[bm.edges[0]], cuts=1)
    bmesh.update_edit_mesh(gob.data)
    bpy.context.view_layer.update()
    assert [s.kind for s in g.stops] == [path.PINNED] * 3  # (subdivide interpolated the pinned flag)
    bm.verts.ensure_lookup_table()
    bm.verts.remove(bm.verts[0])  # the start
    bmesh.update_edit_mesh(gob.data)
    bpy.context.view_layer.update()
    bpy.ops.object.mode_set(mode='OBJECT')
    stops = [tuple(round(c, 3) for c in s.color) for s in g.stops]
    assert stops == [(0.5, 0, 0.5), (0, 0, 1)], stops  # the middle (purple) starts: not flipped to blue first
    marks = [d.value for d in gob.data.attributes["vx_start"].data]
    p = path.read_path(gob.data)
    order, _ = path.order_path(p)
    assert marks[order[0]] == 1.0 and marks[order[-1]] == 0.0, marks
    close(vx.evaluated(ob, "Base"), expected(ob, gob, (0.5, 0, 0.5), (0, 0, 1)), "after deleting the start")


def test_extrude_and_delete_in_edit_mode_keep_colours():
    ob, ng, gob = gradient_scene()
    g = gob.vertx_gradient
    g.stops[0].color, g.stops[1].color = (1, 0, 0), (0, 0, 1)
    stop_op("stop_add", gob, index=0)
    vx.activate(gob)
    bpy.ops.object.mode_set(mode='EDIT')
    bm = bmesh.from_edit_mesh(gob.data)
    bm.verts.ensure_lookup_table()
    end = bm.verts[1]
    for v in bm.verts:
        v.select_set(v == end)
    bpy.ops.mesh.extrude_region_move(TRANSFORM_OT_translate={"value": (0, 0, 0.5)})
    bpy.context.view_layer.update()
    kinds = [(s.kind, tuple(round(c, 3) for c in s.color)) for s in g.stops]
    assert kinds == [(path.PINNED, (1, 0, 0)), (path.PERCENT, (0.5, 0, 0.5)), (path.PINNED, (0, 0, 1)),
                     (path.PINNED, (0, 0, 1))], kinds
    bpy.ops.mesh.delete(type='VERT')  # delete the new end again
    bpy.context.view_layer.update()
    kinds = [(s.kind, tuple(round(c, 3) for c in s.color)) for s in g.stops]
    assert kinds == [(path.PINNED, (1, 0, 0)), (path.PERCENT, (0.5, 0, 0.5)), (path.PINNED, (0, 0, 1))], kinds
    bm = bmesh.from_edit_mesh(gob.data)
    loose = bm.verts.new((5, 5, 5))  # not one open line: error line, gradient off, list kept
    bmesh.update_edit_mesh(gob.data)
    bpy.context.view_layer.update()
    assert "loose point" in g.error and not g.core.nodes["valid"].boolean and len(g.stops) == 3, g.error
    bm.verts.remove(loose)
    bmesh.update_edit_mesh(gob.data)
    bpy.context.view_layer.update()
    assert not g.error and g.core.nodes["valid"].boolean and len(g.stops) == 3
    for v in bm.verts:  # pin the middle of the path: a new pinned stop where the colour was
        v.select_set(False)
    bm.edges.ensure_lookup_table()
    new = bmesh.ops.subdivide_edges(bm, edges=[bm.edges[0]], cuts=1)["geom_split"]
    bmesh.update_edit_mesh(gob.data)
    bpy.context.view_layer.update()
    vert = next(v for v in new if isinstance(v, bmesh.types.BMVert))
    vert[bm.verts.layers.float["vx_stop"]] = 0.0  # (subdivide interpolated the pinned flag of its ends)
    bmesh.update_edit_mesh(gob.data)
    bpy.context.view_layer.update()
    assert len(g.stops) == 3
    vert.select_set(True)
    assert stop_op("stop_pin", gob) == {'FINISHED'} and len(g.stops) == 4, [s.kind for s in g.stops]
    assert [s.kind for s in g.stops].count(path.PINNED) == 3
    bpy.ops.object.mode_set(mode='OBJECT')


def test_percent_stop_stays_with_its_pinned_stop_across_undo():
    """Start, Point 2, 50 %, End; Point 2 dissolved: Start, 50 %, End. An Edit Mode undo then restores the mesh only
    (the object keeps its stop list): the 50 % stop is back after Point 2, where it was."""
    ob, ng, gob = gradient_scene()
    g = gob.vertx_gradient
    vx.activate(gob)
    bpy.ops.object.mode_set(mode='EDIT')
    bm = bmesh.from_edit_mesh(gob.data)
    bm.verts.ensure_lookup_table()
    for v in bm.verts:
        v.select_set(v.index == 1)
    bpy.ops.mesh.extrude_region_move(TRANSFORM_OT_translate={"value": (0, 0, 0.5)})  # Start, Point 2, End
    bpy.context.view_layer.update()
    assert stop_op("stop_add", gob, index=1) == {'FINISHED'}  # a 50 % stop on Point 2's row
    kinds = [s.kind for s in g.stops]
    assert kinds == [path.PINNED, path.PINNED, path.PERCENT, path.PINNED], kinds
    before = bmesh.from_edit_mesh(gob.data).copy()  # what Blender's Edit Mode undo step holds
    bm = bmesh.from_edit_mesh(gob.data)
    bm.verts.ensure_lookup_table()
    bmesh.ops.dissolve_verts(bm, verts=[bm.verts[1]])  # Point 2 (Ctrl+X)
    bmesh.update_edit_mesh(gob.data)
    bpy.context.view_layer.update()
    assert [s.kind for s in g.stops] == [path.PINNED, path.PERCENT, path.PINNED]
    bpy.ops.object.mode_set(mode='OBJECT')  # "Ctrl+Z": the mesh as it was, the object as it is
    before.to_mesh(gob.data)
    gob.data.update()
    bpy.context.view_layer.update()
    assert [s.kind for s in g.stops] == kinds, [s.kind for s in g.stops]


def test_path_settings_write_one_value():
    ob, ng, gob = gradient_scene()
    g = gob.vertx_gradient
    core = g.core
    ptrs = {n.name: n.as_pointer() for n in core.nodes}
    before = vx.evaluated(ob, "Base")
    g.path = 'ROUNDED'
    g.soften = 0.25
    assert core.nodes["smooth"].inputs[0].default_value == "Rounded"
    assert abs(core.nodes["soften"].outputs[0].default_value - 0.25) < 1e-6
    assert {n.name: n.as_pointer() for n in core.nodes} == ptrs
    assert (vx.evaluated(ob, "Base") != before).any()  # Soften reaches the stack


# --- removal and copies ---------------------------------------------------------------------------------------------
def test_remove_deletes_the_object():
    ob, ng, gob = gradient_scene()
    core, display = gob.vertx_gradient.core, gobjects.display_modifier(gob).node_group
    names = (gob.name, gob.data.name, core.name, display.name)
    vx.activate(ob)
    assert bpy.ops.vertx_artist.effect_remove('INVOKE_DEFAULT') == {'FINISHED'}  # no dialog
    assert names[0] not in bpy.data.objects and names[1] not in bpy.data.meshes
    assert names[2] not in bpy.data.node_groups and names[3] not in bpy.data.node_groups
    assert not len(ng.vertx_stack.effects) and (vx.evaluated(ob, "Base") == GREY).all()


def test_deleted_in_the_viewport():
    """X / Delete in the viewport only unlinks an object something still points at: the effect keeps pointing at it,
    shows it as deleted and leaves it out of the colours; back in a collection (what Ctrl+Z does), it shows again."""
    ob, ng, gob = gradient_scene()
    shown = vx.evaluated(ob, "Base")
    names = {g.name for g in bpy.data.node_groups}
    vx.activate(gob)
    assert bpy.ops.object.delete() == {'FINISHED'}
    bpy.context.view_layer.update()
    e = ng.vertx_stack.effects[0]
    assert e.gradient == gob and not gob.users_collection and e.gone()
    assert "fx0.object" not in ng.nodes and (vx.evaluated(ob, "Base") == GREY).all()
    vx.mod("stack.copies").tidy()
    assert {g.name for g in bpy.data.node_groups} == names  # its groups are still its own, used
    bpy.context.scene.collection.objects.link(gob)
    bpy.context.view_layer.update()
    assert not e.gone() and "fx0.object" in ng.nodes and (vx.evaluated(ob, "Base") == shown).all()


def test_deleted_gradient_object_leaves_an_inert_effect():
    """Deleted for real (the Outliner's Delete): the effect stays, its groups go (from the timer)."""
    ob, ng, gob = gradient_scene()
    md = members.modifier(ob)
    assert md.show_in_editmode and "fx0.object" in ng.nodes
    core = gob.vertx_gradient.core.name
    bpy.data.objects.remove(gob)
    bpy.context.view_layer.update()
    e = ng.vertx_stack.effects[0]
    assert e.gradient is None and e.gone()
    assert "fx0.object" not in ng.nodes and not md.show_in_editmode  # rebuilt: nothing shown
    assert (vx.evaluated(ob, "Base") == GREY).all()
    vx.mod("stack.copies").tidy()
    assert core not in bpy.data.node_groups
    assert {g.get("vertx_group") for g in bpy.data.node_groups if g != ng} == {"srgb_encode", "srgb_decode"}  # stay


def test_duplicated_gradient_becomes_a_new_effect_after_its_original():
    ob, ng, gob = gradient_scene()
    st = ng.vertx_stack
    bpy.ops.vertx_artist.effect_add(kind='SOLID')
    st.effects[0].strength, st.effects[0].blend = 0.4, 'SCREEN'
    vx.activate(gob)
    assert bpy.ops.object.duplicate() == {'FINISHED'}  # Shift+D
    copy = bpy.context.active_object
    assert copy != gob
    bpy.context.view_layer.update()
    assert [(e.kind, e.gradient) for e in st.effects] == [('GRADIENT', gob), ('GRADIENT', copy), ('SOLID', None)]
    assert (st.effects[1].strength, st.effects[1].blend) == (np.float32(0.4), 'SCREEN')
    assert st.active_index == 1 and members.stack_of(copy) == ng  # the copy is the active object: its row too
    assert copy.vertx_gradient.core != gob.vertx_gradient.core  # its stops are its own
    assert gobjects.display_modifier(copy).node_group != gobjects.display_modifier(gob).node_group
    assert gobjects.display_modifier(copy).node_group.nodes["core"].node_tree == copy.vertx_gradient.core
    assert ng.nodes["fx1.core"].node_tree == copy.vertx_gradient.core and ng.nodes["fx1.object"].inputs[0].default_value == copy
    copy.vertx_gradient.stops[0].color = (1, 0, 0)
    assert tuple(gob.vertx_gradient.core.nodes["ramp"].color_ramp.elements[0].color) == (0, 0, 0, 1)
    bpy.context.view_layer.update()  # idempotent: nothing more happens
    assert len(st.effects) == 3
    vx.activate(gob)
    assert bpy.ops.object.duplicate(linked=True) == {'FINISHED'}  # Alt+D: the same, the mesh shared
    linked = bpy.context.active_object
    bpy.context.view_layer.update()
    assert [e.gradient for e in st.effects][:3] == [gob, linked, copy] and linked.data == gob.data
    assert linked.vertx_gradient.core not in (gob.vertx_gradient.core, copy.vertx_gradient.core)


def test_duplicated_collection_gets_its_own_stack():
    """What Duplicate Collection leaves (checked in a GUI in spike e): a new collection pointing at the same stack,
    holding copies of the meshes (modifiers on the old stack) and of the gradient (same uid, same stack)."""
    vx.reset_file()
    coll = bpy.data.collections.new("Part")
    bpy.context.scene.collection.children.link(coll)
    ob = vx.strip(layers={"Base": GREY}, collection=coll)
    vx.activate(ob)
    bpy.ops.vertx_artist.stack_create()
    bpy.ops.vertx_artist.effect_add(kind='GRADIENT')
    bpy.ops.vertx_artist.effect_add(kind='SOLID')
    ng = coll.vertx_stack
    gob = ng.vertx_stack.effects[0].gradient
    ng.vertx_stack.effects[1].strength = 0.0  # (kept in the list, out of the colours)
    dup = coll.copy()  # same objects, same stack pointer: swap the objects for copies, as the operator does
    bpy.context.scene.collection.children.link(dup)
    for o in list(dup.objects):
        c = o.copy()
        c.data = o.data.copy()
        dup.objects.unlink(o)
        dup.objects.link(c)
    assert dup.vertx_stack == ng
    bpy.context.view_layer.update()
    new = dup.vertx_stack
    assert members.is_stack(new) and new != ng and coll.vertx_stack == ng
    ob2 = next(o for o in dup.objects if not gsync.is_gradient(o))
    gob2 = next(o for o in dup.objects if gsync.is_gradient(o))
    assert members.stack_of(ob2) == new and members.stack_of(ob) == ng
    assert [e.gradient for e in new.vertx_stack.effects] == [gob2, None] and members.stack_of(gob2) == new
    assert [e.gradient for e in ng.vertx_stack.effects] == [gob, None] and members.stack_of(gob) == ng
    assert gob2.vertx_gradient.core != gob.vertx_gradient.core
    gob2.location.z += 5  # the copy's gradient drives the copy's mesh only
    close(vx.evaluated(ob, "Base"), expected(ob, gob), "original")
    close(vx.evaluated(ob2, "Base"), expected(ob2, gob2), "copy")
    bpy.context.view_layer.update()
    assert len([c for c in bpy.data.collections if c.vertx_stack]) == 2  # idempotent


def test_duplicate_named_before_its_original_sharing_its_meshes():
    """The original of a duplicated stacked collection is the older one whatever the names (a copy of "Part.005" is
    "Part.001"); a copy sharing its meshes' data (Duplicate Linked) leaves the original's masks alone, also of a
    gradient that is not in the copy (its effect is dropped from the copy's stack)."""
    vx.reset_file()
    coll = bpy.data.collections.new("Part.005")
    bpy.context.scene.collection.children.link(coll)
    ob = vx.strip(layers={"Base": GREY}, collection=coll)
    vx.activate(ob)
    bpy.ops.vertx_artist.stack_create()
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.vertx_artist.effect_add(kind='GRADIENT')  # (Selection Only: a mask)
    bpy.ops.object.mode_set(mode='OBJECT')
    ng = coll.vertx_stack
    e = ng.vertx_stack.effects[0]
    gob, mask = e.gradient, e.mask
    assert mask in ob.data.attributes
    bpy.context.scene.collection.objects.link(gob)  # the gradient moved out of the collection
    coll.objects.unlink(gob)
    dup = coll.copy()  # what Duplicate Linked leaves: copies of the objects, their meshes shared
    bpy.context.scene.collection.children.link(dup)
    for o in list(dup.objects):
        dup.objects.unlink(o)
        dup.objects.link(o.copy())
    assert dup.name < coll.name and dup.vertx_stack == ng
    bpy.context.view_layer.update()
    assert coll.vertx_stack == ng and members.stack_of(ob) == ng, "the original was taken for the copy"
    new = dup.vertx_stack
    assert members.is_stack(new) and new != ng and members.stack_of(dup.objects[0]) == new
    assert len(new.vertx_stack.effects) == 0 and [x.gradient for x in ng.vertx_stack.effects] == [gob]
    assert mask in ob.data.attributes and ng.vertx_stack.effects[0].mask == mask, "the original's mask was removed"


def test_linked_stacks_are_not_ours():
    """A collection linked from another file with its stack and gradient: no stack here (the panel offers no edits),
    and what load and undo run leaves it alone."""
    vx.reset_file()
    coll = bpy.data.collections.new("Lib")
    bpy.context.scene.collection.children.link(coll)
    vx.activate(vx.strip(layers={"Base": GREY}, collection=coll))
    bpy.ops.vertx_artist.stack_create()
    bpy.ops.vertx_artist.effect_add(kind='GRADIENT')
    path = os.path.join(tempfile.mkdtemp(), "lib.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    vx.reset_file()
    with bpy.data.libraries.load(path, link=True) as (src, dst):
        dst.collections = ["Lib"]
    bpy.context.scene.collection.children.link(dst.collections[0])
    vx.mod("stack")._on_restore()
    bpy.context.view_layer.update()
    ob = next(o for o in bpy.data.objects if not gsync.is_gradient(o))
    assert ob.library and members.modifier(ob) is None and members.stack_of(ob) is None and not members.stacks()
    assert not gsync._by_mesh


class Layout:
    """Stands in for a UI layout: records the operators drawn."""

    def __init__(self, log):
        self.log = log

    def __getattr__(self, name):
        def call(*args, **kw):
            if name == "operator":
                self.log.append(args[0])
            return Layout(self.log)
        return call


def drawn_operators(draw):
    log = []
    draw(Layout(log), bpy.context)
    return log


def test_colour_tools_leave_gradient_objects_alone():
    """The table scan, the swatches, Select By Color and the first-run buttons skip a gradient in Edit Mode with the
    model; moving its points does not dirty the table."""
    table = vx.mod("core.table")
    ob, ng, gob = gradient_scene()
    for o in (ob, gob):
        o.select_set(True)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode='EDIT')
    assert gob.data.is_editmode and gob.data.color_attributes.active_color.name == "vx_display"  # a float layer
    t = table.get()
    assert list(t.scans) == [ob.data.session_uid] and not t.skipped, (list(t.scans), t.skipped)
    assert [e.rgb for e in t.entries] == [(200, 150, 100)]
    assert not bpy.ops.vertx_artist.convert_color_layer.poll()
    bpy.context.view_layer.objects.active = gob  # the gradient active: no first-run button for its float layer
    assert "vertx_artist.convert_color_layer" not in drawn_operators(vx.mod("ui").draw_header)
    bpy.context.view_layer.objects.active = ob
    gen = table.generation()
    bm = bmesh.from_edit_mesh(gob.data)
    bm.verts.ensure_lookup_table()
    bm.verts[0].co.x += 1
    bmesh.update_edit_mesh(gob.data)
    bpy.context.view_layer.update()
    assert not table.is_dirty() and table.generation() == gen
    bpy.ops.object.mode_set(mode='OBJECT')


def test_selecting_a_gradient_makes_its_row_active():
    ob, ng, gob = gradient_scene()
    st = ng.vertx_stack
    bpy.ops.vertx_artist.effect_add(kind='SOLID')
    assert st.active_index == 1
    vx.activate(gob)
    bpy.context.view_layer.update()
    assert st.active_index == 0
    st.active_index = 1  # a click on another row still works
    bpy.context.view_layer.update()
    assert st.active_index == 1


def paste(gob, into):
    """What Ctrl+C / Ctrl+V of a gradient object leaves: a copy of the object, of its mesh and of its node groups
    (with a copy of the shared sRGB group they use), linked into `into`."""
    copy = gob.copy()
    copy.data = gob.data.copy()
    into.objects.link(copy)
    gobjects.own_groups(copy)
    display = gobjects.display_modifier(copy).node_group
    dec = next(n for n in display.nodes if n.type == 'GROUP' and n.node_tree.get("vertx_group") == "srgb_decode")
    dec.node_tree = dec.node_tree.copy()
    bpy.context.view_layer.update()
    return copy


def test_pasted_gradient_is_in_no_stack_until_added():
    ob, ng, gob = gradient_scene()  # (the stack is the Scene Collection's)
    st = ng.vertx_stack
    groups = len(bpy.data.node_groups)
    copy = paste(gob, bpy.context.scene.collection)
    assert members.stack_of(copy) is None and [e.gradient for e in st.effects] == [gob]
    vx.mod("stack.copies").tidy()  # (the timer)
    assert len(bpy.data.node_groups) == groups + 3  # its core, display and sRGB copies, all used: they stay
    vx.activate(copy)
    assert bpy.ops.vertx_artist.gradient_join() == {'FINISHED'}
    assert [(e.gradient, e.blend, e.strength) for e in st.effects] == [(gob, 'MULTIPLY', 1.0), (copy, 'MULTIPLY', 1.0)]
    assert st.active_index == 1 and "fx1.object" in ng.nodes
    nowhere = bpy.data.collections.new("Nowhere")  # (the Scene Collection's stack serves only what is directly in it)
    bpy.context.scene.collection.children.link(nowhere)
    copy2 = paste(gob, nowhere)
    vx.activate(copy2)
    assert members.stack_of(copy2) is None and not bpy.ops.vertx_artist.gradient_join.poll()


def test_nothing_of_ours_is_left_unused():
    """What a paste of a mesh into a collection with a stack leaves (the mesh joins that stack): a copy of its old
    stack that nothing uses, with copies of the stack's gradients in no collection. They go, with their groups."""
    ob, ng, gob = gradient_scene()
    names = {g.name for g in bpy.data.node_groups}
    stray = ng.copy()
    lost = gob.copy()
    gobjects.own_groups(lost)
    stray.vertx_stack.effects[0].gradient = lost
    lost = lost.name
    bpy.context.view_layer.update()
    assert stray.name in bpy.data.node_groups  # removed from a timer, not from the depsgraph handler
    vx.mod("stack.copies").tidy()
    assert {g.name for g in bpy.data.node_groups} == names and lost not in bpy.data.objects
    assert all(g.users for g in bpy.data.node_groups)


def test_gradient_on_a_stack_no_collection_claims():
    """The stack's collection was deleted (its meshes kept their modifiers, moved to the parent): adding a gradient
    works and puts the object next to the active mesh."""
    vx.reset_file()
    coll = bpy.data.collections.new("Part")
    bpy.context.scene.collection.children.link(coll)
    ob = vx.strip(layers={"Base": GREY}, collection=coll)
    vx.activate(ob)
    bpy.ops.vertx_artist.stack_create()
    ng = members.stack_of(ob)
    bpy.context.scene.collection.objects.link(ob)  # what the Outliner's Delete does with the objects
    bpy.data.collections.remove(coll)
    bpy.context.view_layer.update()
    assert members.stack_of(ob) == ng and members.collections_of(ng) == []
    vx.activate(ob)
    assert bpy.ops.vertx_artist.effect_add(kind='GRADIENT') == {'FINISHED'}
    gob = ng.vertx_stack.effects[0].gradient
    assert gsync.is_gradient(gob) and gob.users_collection == (bpy.context.scene.collection,)
    bpy.context.view_layer.update()
    assert ng.name in bpy.data.node_groups and members.stack_of(gob) == ng  # used by the mesh: not a stray


def test_pinned_colours_live_on_the_points():
    """A pinned stop's colour is stored on its point (so Blender's own Edit Mode undo carries it): editing it writes
    the point; restoring the point's data (what an undo does) restores the list and the nodes."""
    ob, ng, gob = gradient_scene()
    g = gob.vertx_gradient
    colour = lambda i: tuple(gob.data.attributes[path.COLOR].data[i].vector)
    assert colour(0) == (0, 0, 0) and colour(1) == (1, 1, 1)
    g.stops[1].color = (1.0, 0.5, 0.0)
    assert colour(1) == (1.0, 0.5, 0.0)
    close(vx.evaluated(ob, "Base"), expected(ob, gob, (0, 0, 0), (1.0, 0.5, 0.0)), "edited")
    gob.data.attributes[path.COLOR].data[1].vector = (0.0, 0.0, 1.0)  # the point's data put back by an undo
    gob.data.update()
    bpy.context.view_layer.update()
    assert tuple(g.stops[1].color) == (0.0, 0.0, 1.0)
    close(vx.evaluated(ob, "Base"), expected(ob, gob, (0, 0, 0), (0, 0, 1.0)), "restored")
    g.core.nodes["ramp"].color_ramp.elements[1].color = (0.3, 0.3, 0.3, 1)  # nodes out of step (a partial reload)
    gsync.sync_all()  # (what undo and redo run)
    assert tuple(g.core.nodes["ramp"].color_ramp.elements[1].color) == (0, 0, 1, 1)


def test_path_and_stop_size_preferences_scale_every_gradient():
    """Gradient Path Size and Gradient Stop Size: factors on the tube radius (0.034 times the square root of the
    path's length) and the stop markers' (2.4 tube radii), live, display only."""
    ob, ng, gob = gradient_scene()
    assert bpy.ops.vertx_artist.effect_add(kind='GRADIENT') == {'FINISHED'}
    gobs = [e.gradient for e in ng.vertx_stack.effects]

    def sizes(g):
        n = gobjects.display_modifier(g).node_group.nodes
        return n["radius"].outputs[0].default_value, n["stop"].outputs[0].default_value

    def want(g, path=1.0, stop=1.0):  # (the group multiplies them by the square root of the path's current length)
        return 0.034 * path, 0.034 * 2.4 * stop

    for g in gobs:
        assert np.allclose(sizes(g), want(g), atol=1e-6)
    before = vx.evaluated(ob, "Base")
    prefs = vx.mod("prefs").get()
    prefs.gradient_path_size, prefs.gradient_stop_size = 2.5, 0.5
    for g in gobs:
        assert np.allclose(sizes(g), want(g, 2.5, 0.5), atol=1e-6)
    assert (vx.evaluated(ob, "Base") == before).all()  # the colours do not depend on them
    assert bpy.ops.vertx_artist.effect_add(kind='GRADIENT') == {'FINISHED'}
    g = ng.vertx_stack.effects[-1].gradient
    assert np.allclose(sizes(g), want(g, 2.5, 0.5), atol=1e-6)  # a new one follows the preferences
    prefs.gradient_path_size, prefs.gradient_stop_size = 1.0, 1.0


def test_an_error_on_restore_does_not_stop_the_handlers():
    """Load / undo / redo take stock first: when something they bring in step then raises (here a display group
    without its size value), the next depsgraph update does not run the restore again, and the handlers keep
    working: a new mesh in the stacked collection joins."""
    ob, ng, gob = gradient_scene()
    c = bpy.data.collections.new("C")
    bpy.context.scene.collection.children.link(c)
    c.vertx_stack, bpy.context.scene.collection.vertx_stack = ng, None
    display = gobjects.display_modifier(gob).node_group
    display.nodes.remove(display.nodes["stop"])
    stack = vx.mod("stack")
    stack._counts = None
    try:
        stack._on_load()  # (what load_post runs; also undo / redo: _on_restore)
    except KeyError:
        pass
    else:
        raise AssertionError("the broken group raised nothing: this test proves nothing")
    assert stack._counts is not None
    new = vx.strip("new", {"Base": GREY}, c)
    bpy.context.view_layer.update()
    assert members.stack_of(new) == ng


def _thickness(gob):
    """How far the gradient object's drawn geometry reaches off its (straight) path, in world space."""
    dg = bpy.context.evaluated_depsgraph_get()
    ev = gob.evaluated_get(dg)
    me = ev.to_mesh()
    try:
        m = np.array(gob.matrix_world)
        co = np.array([v.co[:] for v in me.vertices]) @ m[:3, :3].T + m[:3, 3]
    finally:
        ev.to_mesh_clear()
    a, b = (np.array((gob.matrix_world @ v.co)[:]) for v in gob.data.vertices[:2])
    d = (b - a) / np.linalg.norm(b - a)
    off = (co - a) - np.outer((co - a) @ d, d)
    return np.linalg.norm(off, axis=1).max()


def test_tube_follows_the_paths_current_length():
    """The tube and the stop markers scale with the square root of the path's current length (not its length at
    creation): moving an end out to four times the length doubles them; scaling the object scales them with it."""
    ob, ng, gob = gradient_scene()
    bpy.context.view_layer.update()
    t1 = _thickness(gob)
    assert t1 > 0
    v0, v1 = gob.data.vertices[0].co.copy(), gob.data.vertices[1].co.copy()
    gob.data.vertices[1].co = v0 + 4 * (v1 - v0)
    gob.data.update()
    bpy.context.view_layer.update()
    assert np.isclose(_thickness(gob), 2 * t1, rtol=0.02), (_thickness(gob), t1)
    gob.data.vertices[1].co = v1
    gob.data.update()
    gob.scale = (3, 3, 3)
    bpy.context.view_layer.update()
    assert np.isclose(_thickness(gob), 3 * t1, rtol=0.02), (_thickness(gob), t1)


def test_an_older_display_group_follows_the_paths_length_after_load():
    """A display group of an older file (absolute radii in "radius" and "stop", the radius at creation in "vx_radius",
    no length node) follows the square root of the path's length after load / undo / redo; so does one of the build
    that scaled by the length itself (no square root node)."""
    ob, ng, gob = gradient_scene()
    bpy.context.view_layer.update()
    t1 = _thickness(gob)
    display = gobjects.display_modifier(gob).node_group
    n = display.nodes
    length = (gob.data.vertices[0].co - gob.data.vertices[1].co).length
    for value, target in (("radius", "GeometryNodeCurvePrimitiveCircle"), ("stop", "GeometryNodeMeshIcoSphere")):
        mul = next(x for x in n if x.bl_idname == target).inputs["Radius"].links[0].from_node
        display.links.new(n[value].outputs[0], next(x for x in n if x.bl_idname == target).inputs["Radius"])
        n.remove(mul)
    n.remove(n["length"])
    n.remove(n["sqrt"])
    for value in ("radius", "stop"):  # the old absolute radii: 1.5% of the path's length at creation
        n[value].outputs[0].default_value *= 0.015 / 0.034 * length
    display["vx_radius"] = 0.015 * length
    bpy.context.view_layer.update()
    old = _thickness(gob)
    assert np.isclose(old, t1 * 0.015 * length ** 0.5 / 0.034, rtol=0.02), (old, t1, length)
    vx.mod("stack")._on_load()
    assert "sqrt" in display.nodes and "vx_radius" not in display
    assert np.isclose(display.nodes["radius"].outputs[0].default_value, 0.034)
    bpy.context.view_layer.update()
    assert np.isclose(_thickness(gob), t1, rtol=0.02)
    # a group scaled by the length itself: its square root node missing
    sq = n["sqrt"]
    for link in list(sq.outputs[0].links):
        display.links.new(n["length"].outputs[0], link.to_socket)
    n.remove(sq)
    gobjects.resize_all()
    assert "sqrt" in display.nodes
    bpy.context.view_layer.update()
    assert np.isclose(_thickness(gob), t1, rtol=0.02)


def test_restore_rewrites_no_size_that_is_already_right():
    """Undo, redo and load re-apply the size preferences: an unchanged value is not written (a write tags the group
    and every stacked mesh with the gradient for evaluation)."""
    ob, ng, gob = gradient_scene()
    display = gobjects.display_modifier(gob).node_group
    bpy.context.view_layer.update()
    updated = []

    def seen(scene, depsgraph):
        updated.extend(u.id.original for u in depsgraph.updates)
    bpy.app.handlers.depsgraph_update_post.append(seen)
    try:
        gobjects.resize_all()
        bpy.context.view_layer.update()
    finally:
        bpy.app.handlers.depsgraph_update_post.remove(seen)
    assert display not in updated and ob not in updated, updated


def _middle_point(gob):
    """Edit Mode on the gradient: its one segment subdivided, the new middle point no stop; nothing selected."""
    vx.activate(gob)
    bpy.ops.object.mode_set(mode='EDIT')
    bm = bmesh.from_edit_mesh(gob.data)
    bm.edges.ensure_lookup_table()
    new = bmesh.ops.subdivide_edges(bm, edges=[bm.edges[0]], cuts=1)["geom_split"]
    vert = next(v for v in new if isinstance(v, bmesh.types.BMVert))
    vert[bm.verts.layers.float["vx_stop"]] = 0.0
    for v in bm.verts:
        v.select_set(False)
    bm.select_flush(False)
    bmesh.update_edit_mesh(gob.data)
    bpy.context.view_layer.update()
    return vert.index


def _select(gob, indices):
    bm = bmesh.from_edit_mesh(gob.data)
    bm.verts.ensure_lookup_table()
    for v in bm.verts:
        v.select_set(v.index in indices)
    bmesh.update_edit_mesh(gob.data)


def test_set_color_on_selected_pinned_stops():
    """Edit Mode on a gradient's path: Set Color colours the pinned stops at the selected points, through the stop
    list: the points' colours and the core group's ramp follow, the stack shows it; other stops keep theirs. The
    header shows Set Color enabled and none of the other colour tools."""
    ob, ng, gob = gradient_scene()
    g = gob.vertx_gradient
    mid = _middle_point(gob)
    _select(gob, {mid})
    assert stop_op("stop_pin", gob) == {'FINISHED'}
    assert stop_op("stop_add", gob, index=0) == {'FINISHED'}  # a percentage stop between Start and Point 2
    before = [(s.kind, tuple(s.color), s.percent) for s in g.stops]
    assert [k for k, _, _ in before] == [path.PINNED, path.PERCENT, path.PINNED, path.PINNED]
    starts = path.read_path(gob.data)["start"]
    start = starts.index(max(starts))
    _select(gob, {start, mid})
    log = []
    vx.mod("ui").draw_tools(type("Panel", (), {"layout": Layout(log)})(), bpy.context)
    assert "vertx_artist.set_color" in log and "vertx_artist.adjust_hsv" not in log, log
    assert bpy.ops.vertx_artist.set_color.poll() and not bpy.ops.vertx_artist.adjust_hsv.poll()
    shown = vx.evaluated(ob, "Base")
    col = (0.2, 0.4, 0.6)
    assert bpy.ops.vertx_artist.set_color('EXEC_DEFAULT', color=col) == {'FINISHED'}
    after = [(s.kind, tuple(s.color), s.percent) for s in g.stops]
    assert np.allclose(after[0][1], col) and np.allclose(after[2][1], col)
    assert after[1] == before[1] and after[3] == before[3], "a stop that was not selected changed"
    assert [(k, p) for k, _, p in after] == [(k, p) for k, _, p in before]
    p = path.read_path(gob.data)
    assert np.allclose(p["color"][start], col) and np.allclose(p["color"][mid], col)
    ramp = [tuple(e.color)[:3] for e in g.core.nodes["ramp"].color_ramp.elements]
    assert np.allclose(ramp[0], col) and np.allclose(ramp[2], col), ramp
    assert (vx.evaluated(ob, "Base") != shown).any(), "the stack did not follow"
    bpy.ops.object.mode_set(mode='OBJECT')
    assert [(s.kind, tuple(s.color), s.percent) for s in g.stops] == after  # a sync on leaving keeps them


def test_set_color_with_no_pinned_stop_selected():
    ob, ng, gob = gradient_scene()
    g = gob.vertx_gradient
    mid = _middle_point(gob)
    before = [(s.kind, tuple(s.color), s.percent) for s in g.stops]
    for sel in (set(), {mid}):  # nothing; a point that is no stop
        _select(gob, sel)
        assert bpy.ops.vertx_artist.set_color('EXEC_DEFAULT', color=(1, 0, 0)) == {'CANCELLED'}
        assert [(s.kind, tuple(s.color), s.percent) for s in g.stops] == before
    bpy.ops.object.mode_set(mode='OBJECT')
    assert not bpy.ops.vertx_artist.set_color.poll()  # Object Mode, the gradient selected: no colour layer to set


def test_set_color_with_a_mesh_and_a_gradient_in_edit_mode():
    """Both in Edit Mode: Set Color colours the selected corners of the mesh and the selected pinned stops."""
    ob, ng, gob = gradient_scene()
    bpy.ops.object.mode_set(mode='OBJECT')
    ob.select_set(True)
    gob.select_set(True)
    bpy.context.view_layer.objects.active = gob
    bpy.ops.object.mode_set(mode='EDIT')
    assert ob.data.is_editmode and gob.data.is_editmode
    starts = path.read_path(gob.data)["start"]
    _select(gob, {starts.index(max(starts))})
    _select(ob, set(range(len(ob.data.vertices))))
    bpy.context.view_layer.update()
    assert bpy.ops.vertx_artist.set_color('EXEC_DEFAULT', color=(0.2, 0.4, 0.6)) == {'FINISHED'}
    assert np.allclose(tuple(gob.vertx_gradient.stops[0].color), (0.2, 0.4, 0.6))
    bpy.ops.object.mode_set(mode='OBJECT')
    assert (vx.read_u8(ob, "Base")[:, :3] == (51, 102, 153)).all()
