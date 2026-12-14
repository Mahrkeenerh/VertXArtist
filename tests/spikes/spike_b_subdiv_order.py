"""Spike B: stack modifier before vs after a Subdivision Surface modifier.

Run (read-only on the .blend, nothing is saved):
  blender -b --factory-startup docu/crocodile_demo.blend --python tests/spikes/spike_b_subdiv_order.py -- --reps 5 --out OUT.json

Assets: the 11k-corner demo mesh and a mid-size mesh made in memory by baking Subsurf level 2 into a copy
(about 180k corners). Stack groups are reused from spike_a_stack_cost.build_group (copied below to stay standalone).
"""
import sys
sys.dont_write_bytecode = True
import time, json, statistics, argparse
import bpy, bmesh
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
ap = argparse.ArgumentParser()
ap.add_argument("--reps", type=int, default=5)
ap.add_argument("--out", default="/tmp/claude-1000/s/654663248050/scratchpad/spike-perf/b.json")
ARGS = ap.parse_args(argv)

LAYER, MASK, OBJ = "Main Color", "window mask", "Crocodile Ce 6/8"
now = time.perf_counter
ms = lambda t: round(t * 1000, 2)
stats = lambda xs: {"min": ms(min(xs)), "med": ms(statistics.median(xs)), "n": len(xs)}


def build_group(name, kind, zmin=0.0, zmax=1.0):
    """kind 'single': Named -> encode -> Mix solid(0.5) -> decode -> Store.
    'full': + position gradient (Color Ramp on Z) with mask from MASK."""
    ng = bpy.data.node_groups.new(name, "GeometryNodeTree")
    ng.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    N, L = ng.nodes, ng.links
    gi, go = N.new("NodeGroupInput"), N.new("NodeGroupOutput")

    def named(attr):
        n = N.new("GeometryNodeInputNamedAttribute"); n.data_type = "FLOAT_COLOR"
        n.inputs["Name"].default_value = attr
        return [o for o in n.outputs if o.type == "RGBA"][0]

    def math(op, a, b):
        m = N.new("ShaderNodeMath"); m.operation = op
        L.new(a, m.inputs[0])
        if isinstance(b, (int, float)): m.inputs[1].default_value = b
        else: L.new(b, m.inputs[1])
        return m.outputs[0]

    def pw(col, e):
        sep, comb = N.new("FunctionNodeSeparateColor"), N.new("FunctionNodeCombineColor")
        L.new(col, sep.inputs[0])
        for ch in ("Red", "Green", "Blue"):
            L.new(math("POWER", sep.outputs[ch], e), comb.inputs[ch])
        L.new(sep.outputs["Alpha"], comb.inputs["Alpha"])
        return comb.outputs[0]

    def mix(a, b, fac):
        m = N.new("ShaderNodeMix"); m.data_type = "RGBA"; m.blend_type = "MIX"
        L.new(a, m.inputs[6])
        if isinstance(b, tuple): m.inputs[7].default_value = b
        else: L.new(b, m.inputs[7])
        if isinstance(fac, float): m.inputs[0].default_value = fac
        else: L.new(fac, m.inputs[0])
        return m.outputs[2]

    col = mix(pw(named(LAYER), 1 / 2.2), (0.8, 0.2, 0.1, 1.0), 0.5)
    if kind == "full":
        pos = N.new("GeometryNodeInputPosition"); sx = N.new("ShaderNodeSeparateXYZ")
        L.new(pos.outputs[0], sx.inputs[0])
        mr = N.new("ShaderNodeMapRange")
        mr.inputs["From Min"].default_value = zmin; mr.inputs["From Max"].default_value = zmax
        L.new(sx.outputs["Z"], mr.inputs["Value"])
        ramp = N.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].color = (0.1, 0.1, 0.8, 1); ramp.color_ramp.elements[1].color = (0.9, 0.9, 0.1, 1)
        L.new(mr.outputs["Result"], ramp.inputs["Fac"])
        sm = N.new("FunctionNodeSeparateColor"); L.new(pw(named(MASK), 1 / 2.2), sm.inputs[0])
        col = mix(col, ramp.outputs["Color"], math("MULTIPLY", sm.outputs["Red"], 0.8))
    col = pw(col, 2.2)
    st = N.new("GeometryNodeStoreNamedAttribute"); st.data_type = "BYTE_COLOR"; st.domain = "CORNER"
    st.inputs["Name"].default_value = LAYER
    L.new(gi.outputs[0], st.inputs["Geometry"]); L.new(col, st.inputs["Value"]); L.new(st.outputs[0], go.inputs[0])
    return ng


def force_eval(ob, materialize=False):
    """Evaluate the depsgraph. A Subsurf that is the LAST modifier is evaluated lazily (subdivision wrapper,
    realised on first data access / by GPU subdivision when drawing). materialize=True touches the evaluated
    mesh so the CPU subdivision really runs; the lazy time is reported separately."""
    dg = bpy.context.evaluated_depsgraph_get()
    oe = ob.evaluated_get(dg)
    if materialize:
        m = oe.data
        a = m.attributes.get(LAYER)
        if a is not None and len(a.data):
            a.data[0].color_srgb
    return oe


def colours(me):
    a = me.attributes[LAYER]
    buf = np.empty(len(a.data) * 4, np.float32)
    a.data.foreach_get("color_srgb", buf)
    return (buf.reshape(-1, 4) * 255).astype(np.float32), a


def hard_vertices(me, rgba, tol=3.0):
    """Number of vertices whose corners carry different colours (spread > tol/255 in any channel)
    = the per-face discontinuity ('hard edges') of the colour attribute."""
    v = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get("vertex_index", v)
    order = np.argsort(v, kind="stable")
    vs = v[order]
    starts = np.flatnonzero(np.r_[True, vs[1:] != vs[:-1]])
    c = rgba[order][:, :3]
    spread = np.maximum.reduceat(c, starts) - np.minimum.reduceat(c, starts)
    return int((spread.max(axis=1) > tol).sum()), int(len(starts))


def set_mode(ob, mode):
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)
    if ob.mode != mode:
        bpy.ops.object.mode_set(mode=mode)


def configure(ob, order, level, group):
    for m in list(ob.modifiers):
        ob.modifiers.remove(m)
    stack = subd = None
    def add_stack():
        m = ob.modifiers.new("VertX Stack", "NODES"); m.node_group = group; m.show_in_editmode = True
        return m
    def add_subd():
        m = ob.modifiers.new("Sub", "SUBSURF"); m.levels = level; m.render_levels = level; m.show_in_editmode = True
        return m
    if order == "stack_first":
        stack = add_stack(); subd = add_subd()
    elif order == "stack_after":
        subd = add_subd(); stack = add_stack()
    elif order == "subd_only":
        subd = add_subd()
    elif order == "stack_only":
        stack = add_stack()


def make_mid(src_ob):
    """Bake Subsurf level 2 of src into a new object (in memory): ~180k corners, colour layers interpolated."""
    ob = src_ob.copy(); ob.data = src_ob.data.copy(); bpy.context.collection.objects.link(ob)
    m = ob.modifiers.new("b", "SUBSURF"); m.levels = 2
    ev = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
    new_me = bpy.data.meshes.new_from_object(ev)
    ob.modifiers.remove(m)
    ob.data = new_me
    ob.name = "mid"
    return ob


def time_eval_object(ob, reps):
    me = ob.data
    out = {}
    force_eval(ob, True)                    # warm-up
    for label, mat in (("lazy", False), ("realised", True)):
        ts = []
        for _ in range(reps):
            me.update_tag()
            t = now(); force_eval(ob, mat); ts.append(now() - t)
        out[label] = stats(ts)
    return out


def time_eval_edit(ob, reps):
    set_mode(ob, "EDIT")
    me = ob.data
    bm = bmesh.from_edit_mesh(me)
    bm.faces.ensure_lookup_table()
    lay = bm.loops.layers.color.get(LAYER)
    l = bm.faces[0].loops[0]
    force_eval(ob, True)
    out = {}
    for label, mat in (("lazy", False), ("realised", True)):
        ts = []
        for r in range(reps):
            c = l[lay]; c[0] = 0.1 + 0.1 * r
            bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)
            t = now(); force_eval(ob, mat); ts.append(now() - t)
        out[label] = stats(ts)
    set_mode(ob, "OBJECT")
    return out


def run_asset(label, ob, zmin, zmax, res):
    out = {}
    ob.select_set(True)
    set_mode(ob, "OBJECT")
    n_base = len(ob.data.loops)
    ref = {}
    for level in (1, 2):
        row = {}
        configure(ob, "subd_only", level, None)
        e = force_eval(ob); em = e.data
        sub_rgba, _ = colours(em)
        info = {"out_corners": len(em.loops), "hard_vertices": hard_vertices(em, sub_rgba)}
        row["subd_only"] = {"eval_object": time_eval_object(ob, ARGS.reps), **info}
        for gname, kind in (("single", "single"), ("full", "full")):
            g = bpy.data.node_groups.get("B_" + gname) or build_group("B_" + gname, kind, zmin, zmax)
            per = {}
            results = {}
            for order in ("stack_first", "stack_after"):
                configure(ob, order, level, g)
                e = force_eval(ob); em = e.data
                rgba, a = colours(em)
                results[order] = rgba
                info = {"out_corners": len(em.loops), "attr_type": a.data_type, "attr_domain": a.domain,
                        "hard_vertices": hard_vertices(em, rgba)}
                per[order] = {"eval_object": time_eval_object(ob, ARGS.reps),
                              "eval_edit": time_eval_edit(ob, ARGS.reps), **info}
            d = np.abs(results["stack_first"] - results["stack_after"])
            per["diff_first_vs_after_8bit"] = {"mean": round(float(d.mean()), 3), "p99": round(float(np.percentile(d, 99)), 3),
                                               "max": round(float(d.max()), 3),
                                               "frac_gt2": round(float((d.max(axis=1) > 2).mean()), 4)}
            if kind == "single":
                # reference for "after": apply the same mix to the subdivided original colours (numpy) = ground truth
                per["note"] = "single mix is position independent"
            row[gname] = per
        # stack only (no subsurf) for reference
        configure(ob, "stack_only", 1, bpy.data.node_groups["B_full"])
        row["stack_only_full"] = {"eval_object": time_eval_object(ob, ARGS.reps), "eval_edit": time_eval_edit(ob, ARGS.reps)}
        out[f"level{level}"] = row
    out["base_corners"] = n_base
    res[label] = out


def main():
    ob = bpy.data.objects[OBJ]
    bpy.context.view_layer.objects.active = ob
    if ob.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    zs = [v.co.z for v in ob.data.vertices]
    zmin, zmax = min(zs), max(zs)
    res = {"blender": bpy.app.version_string, "reps": ARGS.reps}
    mid = make_mid(ob)
    run_asset("demo_11k", ob, zmin, zmax, res)
    run_asset("mid_180k", mid, zmin, zmax, res)
    with open(ARGS.out, "w") as f:
        json.dump(res, f, indent=1, default=str)
    print("DONE", ARGS.out)


main()
