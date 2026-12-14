"""Spike A: cost of the VertX stack modifier on 2.49M corners (headless and GUI).

Headless:
  blender -b --factory-startup docu/crocodile_shaded_big.blend --python tests/spikes/spike_a_stack_cost.py -- --reps 5 --out OUT.json
GUI (viewport redraw included; item 4):
  xvfb-run -a -s "-screen 0 1600x900x24" blender --factory-startup --enable-event-simulate \
     --gpu-backend opengl docu/crocodile_shaded_big.blend --python tests/spikes/spike_a_stack_cost.py -- --gui --reps 5 --out OUT.json

Never saves the .blend. Stimuli are applied in memory only.
"""
import sys
sys.dont_write_bytecode = True
import time, json, statistics, argparse
import bpy, bmesh
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
ap = argparse.ArgumentParser()
ap.add_argument("--reps", type=int, default=5)
ap.add_argument("--out", default="/tmp/claude-1000/s/654663248050/scratchpad/spike-perf/a.json")
ap.add_argument("--gui", action="store_true")
ap.add_argument("--configs", default="")
ap.add_argument("--on-cage", action="store_true")
ARGS = ap.parse_args(argv)

LAYER = "Main Color"
MASK = "window mask"
OBJ = "Crocodile Ce 6/8"
now = time.perf_counter


def ms(t):
    return round(t * 1000, 2)


def stats(xs):
    return {"min": ms(min(xs)), "med": ms(statistics.median(xs)), "n": len(xs)}


# ---------------------------------------------------------------- node groups
def build_group(name, kind, n_mix=1, zmin=0.0, zmax=1.0):
    """kind: 'identity' (Named -> Store), 'mix' (n_mix solid mixes), 'full' (solid + masked gradient),
    'bypass' (full, but Switch routes the original geometry)."""
    old = bpy.data.node_groups.get(name)
    if old:
        bpy.data.node_groups.remove(old)
    ng = bpy.data.node_groups.new(name, "GeometryNodeTree")
    ng.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    N, L = ng.nodes, ng.links
    gi, go = N.new("NodeGroupInput"), N.new("NodeGroupOutput")

    def named(attr):
        n = N.new("GeometryNodeInputNamedAttribute")
        n.data_type = "FLOAT_COLOR"
        n.inputs["Name"].default_value = attr
        return [o for o in n.outputs if o.type == "RGBA"][0]

    def math(op, a, b=None):
        m = N.new("ShaderNodeMath")
        m.operation = op
        for i, v in enumerate((a, b)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                m.inputs[i].default_value = v
            else:
                L.new(v, m.inputs[i])
        return m.outputs[0]

    def per_channel_pow(col, exp):
        sep, comb = N.new("FunctionNodeSeparateColor"), N.new("FunctionNodeCombineColor")
        L.new(col, sep.inputs[0])
        for i, ch in enumerate(("Red", "Green", "Blue")):
            L.new(math("POWER", sep.outputs[ch], exp), comb.inputs[ch])
        L.new(sep.outputs["Alpha"], comb.inputs["Alpha"])
        return comb.outputs[0]

    def mix(a, b, fac):
        m = N.new("ShaderNodeMix")
        m.data_type = "RGBA"
        m.blend_type = "MIX"
        L.new(a, m.inputs[6])
        if isinstance(b, tuple):
            m.inputs[7].default_value = b
        else:
            L.new(b, m.inputs[7])
        if isinstance(fac, (int, float)):
            m.inputs[0].default_value = fac
        else:
            L.new(fac, m.inputs[0])
        return m.outputs[2]

    col = per_channel_pow(named(LAYER), 1 / 2.2)           # encode (approx sRGB)
    if kind == "mix":
        for i in range(n_mix):
            col = mix(col, (0.8, 0.2 + 0.01 * i, 0.1, 1.0), 0.5 if n_mix == 1 else 0.2)
    elif kind in ("full", "bypass"):
        col = mix(col, (0.8, 0.2, 0.1, 1.0), 0.5)           # solid colour stage
        pos = N.new("GeometryNodeInputPosition")
        sepxyz = N.new("ShaderNodeSeparateXYZ")
        L.new(pos.outputs[0], sepxyz.inputs[0])
        mr = N.new("ShaderNodeMapRange")
        mr.inputs["From Min"].default_value = zmin
        mr.inputs["From Max"].default_value = zmax
        L.new(sepxyz.outputs["Z"], mr.inputs["Value"])
        ramp = N.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].color = (0.1, 0.1, 0.8, 1)
        ramp.color_ramp.elements[1].color = (0.9, 0.9, 0.1, 1)
        L.new(mr.outputs["Result"], ramp.inputs["Fac"])
        sepm = N.new("FunctionNodeSeparateColor")
        L.new(per_channel_pow(named(MASK), 1 / 2.2), sepm.inputs[0])   # masks are encoded too
        fac = math("MULTIPLY", sepm.outputs["Red"], 0.8)
        col = mix(col, ramp.outputs["Color"], fac)
    col = per_channel_pow(col, 2.2)                         # decode
    st = N.new("GeometryNodeStoreNamedAttribute")
    st.data_type = "BYTE_COLOR"
    st.domain = "CORNER"
    st.inputs["Name"].default_value = LAYER
    L.new(gi.outputs[0], st.inputs["Geometry"])
    L.new(col, st.inputs["Value"])
    if kind == "bypass":
        sw = N.new("GeometryNodeSwitch")
        sw.input_type = "GEOMETRY"
        sw.inputs["Switch"].default_value = False
        L.new(gi.outputs[0], sw.inputs["False"])
        L.new(st.outputs[0], sw.inputs["True"])
        L.new(sw.outputs[0], go.inputs[0])
    else:
        L.new(st.outputs[0], go.inputs[0])
    return ng


# ------------------------------------------------------------------ helpers
def eval_mesh(ob):
    dg = bpy.context.evaluated_depsgraph_get()
    return ob.evaluated_get(dg)


def read_eval_corner(ob, idx):
    """Force evaluation and read one evaluated corner colour (cheap, proves evaluation happened)."""
    oe = eval_mesh(ob)
    me = oe.data
    a = me.attributes.get(LAYER)
    if a is None:
        return None
    if len(a.data) == 0:       # edit-mode wrapper mesh without real data (modifiers off): cannot be read cheaply
        return None
    return tuple(a.data[idx].color_srgb)


def scan_object(me):
    a = me.attributes[LAYER]
    buf = np.empty(len(a.data) * 4, np.float32)
    a.data.foreach_get("color_srgb", buf)
    rgba = np.rint(buf.reshape(-1, 4) * 255).astype(np.uint8)
    key = rgba.copy(); key[:, 3] = 0
    uniq, inverse, counts = np.unique(key.view(np.uint32).ravel(), return_inverse=True, return_counts=True)
    return uniq, inverse, counts, rgba


def scan_edit(ob):
    me = ob.data
    bm = bmesh.from_edit_mesh(me)
    tmp = bpy.data.meshes.new("tmp")
    bm.to_mesh(tmp)
    a = tmp.attributes[LAYER]
    buf = np.empty(len(a.data) * 4, np.float32)
    a.data.foreach_get("color_srgb", buf)
    rgba = np.rint(buf.reshape(-1, 4) * 255).astype(np.uint8)
    key = rgba.copy(); key[:, 3] = 0
    uniq, inverse, counts = np.unique(key.view(np.uint32).ravel(), return_inverse=True, return_counts=True)
    loop_start = np.empty(len(tmp.polygons), np.int32)
    tmp.polygons.foreach_get("loop_start", loop_start)
    bpy.data.meshes.remove(tmp)
    return uniq, inverse, counts, loop_start


def timed(fn, reps):
    ts, last = [], None
    for _ in range(reps):
        t = now(); last = fn(); ts.append(now() - t)
    return ts, last


def set_mode(ob, mode):
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)
    if ob.mode != mode:
        bpy.ops.object.mode_set(mode=mode)


# ------------------------------------------------------------------- configs
def make_configs(zmin, zmax):
    return {
        "off": None,
        "bypass": build_group("S_bypass", "bypass", zmin=zmin, zmax=zmax),
        "identity": build_group("S_identity", "identity"),
        "single": build_group("S_single", "mix", 1),
        "full": build_group("S_full", "full", zmin=zmin, zmax=zmax),
        "mix4": build_group("S_mix4", "mix", 4),
        "mix8": build_group("S_mix8", "mix", 8),
        "mix16": build_group("S_mix16", "mix", 16),
    }


def apply_config(ob, mod, ng):
    if ng is None:
        mod.show_viewport = False
        mod.show_in_editmode = False
    else:
        mod.node_group = ng
        mod.show_viewport = True
        mod.show_in_editmode = True
        mod.show_on_cage = ARGS.on_cage


# --------------------------------------------------------------- measurements
def run_object_mode(ob, mod, cfgs, names, reps, res):
    me = ob.data
    set_mode(ob, "OBJECT")
    uniq, inverse, counts, rgba0 = scan_object(me)
    big, small = int(np.argmax(counts)), int(np.argmin(counts))
    res["buckets"] = {"n_colours": int(len(uniq)), "corners_total": int(len(inverse)),
                      "largest": int(counts[big]), "smallest": int(counts[small])}
    a = me.attributes[LAYER]
    base = np.empty(len(a.data) * 4, np.float32)
    a.data.foreach_get("color_srgb", base)
    base = base.reshape(-1, 4)
    out = {}
    for name in names:
        apply_config(ob, mod, cfgs[name])
        row = {}
        # warm-up evaluation so that the first-time costs are not in the numbers
        eval_mesh(ob)
        for label, k in (("small", small), ("large", big)):
            idx = np.flatnonzero(inverse == k)
            probe = int(idx[0])
            ts_w, ts_e, seen = [], [], []
            for r in range(reps):
                arr = base.copy()
                v = 0.15 + 0.12 * r
                arr[idx, 0] = v; arr[idx, 1] = 0.3; arr[idx, 2] = 1.0 - v
                t = now(); a.data.foreach_set("color_srgb", arr.ravel()); me.update_tag(); ts_w.append(now() - t)
                t = now(); c = read_eval_corner(ob, probe); ts_e.append(now() - t)
                seen.append(c)
            changed = len({tuple(round(x, 3) for x in s) for s in seen if s}) == reps
            row[label] = {"corners": int(len(idx)), "write_set": stats(ts_w), "eval": stats(ts_e),
                          "eval_colour_changed_each_rep": changed, "last_eval_probe": seen[-1],
                          "stored_probe": tuple(round(float(x), 3) for x in (v, 0.3, 1.0 - v))}
        # restore the stored values
        a.data.foreach_set("color_srgb", base.ravel()); me.update_tag()
        ts, _ = timed(lambda: scan_object(me), reps)
        row["table_scan_stored"] = stats(ts)
        out[name] = row
    res["object_mode"] = out


def run_edit_mode(ob, mod, cfgs, names, reps, res):
    me = ob.data
    set_mode(ob, "EDIT")
    uniq, inverse, counts, loop_start = scan_edit(ob)
    big, small = int(np.argmax(counts)), int(np.argmin(counts))
    bm = bmesh.from_edit_mesh(me)
    bm.faces.ensure_lookup_table()
    lay = bm.loops.layers.color.get(LAYER)
    prep = {}
    loops = {}
    for label, k in (("small", small), ("large", big)):
        t = now()
        li = np.flatnonzero(inverse == k)
        fi = np.searchsorted(loop_start, li, side="right") - 1
        off = li - loop_start[fi]
        loops[label] = ([bm.faces[f].loops[o] for f, o in zip(fi.tolist(), off.tolist())], int(li[0]))
        prep[label] = {"corners": int(len(li)), "loop_ref_prep_ms": ms(now() - t)}
    # synthetic "huge" bucket (first 1.4M corners, ~ the largest bucket of the plan's other 2.49M model)
    t = now()
    li = np.arange(1_400_000)
    fi = np.searchsorted(loop_start, li, side="right") - 1
    off = li - loop_start[fi]
    loops["huge"] = ([bm.faces[f].loops[o] for f, o in zip(fi.tolist(), off.tolist())], 0)
    prep["huge"] = {"corners": len(li), "loop_ref_prep_ms": ms(now() - t)}
    res["edit_prep"] = prep
    out = {}
    for name in names:
        apply_config(ob, mod, cfgs[name])
        row = {}
        t = now(); eval_mesh(ob); row["first_eval_after_switch"] = ms(now() - t)
        ts, _ = timed(lambda: eval_mesh(ob), reps)       # idle eval (no change): should be ~0
        row["eval_idle"] = stats(ts)
        for label in ("small", "large", "huge"):
            if label == "huge" and name not in ("off", "full"):
                continue
            ls, probe = loops[label]
            tw, tu, te, tt, seen = [], [], [], [], []
            for r in range(reps):
                v = 0.15 + 0.12 * r
                t0 = now()
                for l in ls:
                    c = l[lay]; c[0] = v; c[1] = 0.3; c[2] = 1.0 - v
                t1 = now()
                bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)
                t2 = now()
                eval_mesh(ob)
                t3 = now()
                tw.append(t1 - t0); tu.append(t2 - t1); te.append(t3 - t2); tt.append(t3 - t0)
            # untimed verification: evaluated colours of the probe corner must follow the written value
            seen = []
            for v in (0.2, 0.7):
                for l in ls:
                    c = l[lay]; c[0] = v; c[1] = 0.3; c[2] = 1.0 - v
                bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)
                oe = eval_mesh(ob)
                em = oe.to_mesh()
                ea = em.attributes.get(LAYER)
                seen.append(tuple(round(x, 3) for x in ea.data[probe].color_srgb) if ea is not None and len(ea.data) else None)
                oe.to_mesh_clear()
            changed = seen[0] is not None and seen[0] != seen[1]
            row[label] = {"corners": len(ls), "bmesh_write": stats(tw), "update_edit_mesh": stats(tu),
                          "eval": stats(te), "tick_total": stats(tt),
                          "eval_colour_changed_each_rep": changed, "last_eval_probe": seen[-1]}
        ts, _ = timed(lambda: scan_edit(ob), reps)
        row["table_scan_stored"] = stats(ts)
        out[name] = row
    res["edit_mode"] = out
    # do not leave edits behind in memory beyond this process: we never save, nothing to restore


def main():
    ob = bpy.data.objects[OBJ]
    me = ob.data
    zs = [v.co.z for v in me.vertices]
    zmin, zmax = min(zs), max(zs)
    for m in list(ob.modifiers):
        ob.modifiers.remove(m)
    mod = ob.modifiers.new("VertX Stack", "NODES")
    cfgs = make_configs(zmin, zmax)
    names = [n for n in cfgs if (not ARGS.configs or n in ARGS.configs.split(","))]
    res = {"blender": bpy.app.version_string, "reps": ARGS.reps, "on_cage": ARGS.on_cage}
    run_object_mode(ob, mod, cfgs, names, ARGS.reps, res)
    run_edit_mode(ob, mod, cfgs, names, ARGS.reps, res)
    with open(ARGS.out, "w") as f:
        json.dump(res, f, indent=1, default=str)
    print("DONE", ARGS.out)


# ------------------------------------------------------------------ GUI (item 4)
def gui_run():
    """Edit Mode swatch ticks with a real viewport redraw (xvfb + software/GL backend). Timer callback."""
    wm = bpy.context.window_manager
    win = wm.windows[0]
    area = next(a for a in win.screen.areas if a.type == "VIEW_3D")
    region = next(r for r in area.regions if r.type == "WINDOW")
    sp = area.spaces.active
    sp.shading.type = "SOLID"
    for ct in ("ATTRIBUTE", "VERTEX"):
        try:
            sp.shading.color_type = ct
            break
        except TypeError:
            pass
    sp.shading.light = "FLAT"
    ob = bpy.data.objects[OBJ]
    me = ob.data
    zs = [v.co.z for v in me.vertices]
    for m in list(ob.modifiers):
        ob.modifiers.remove(m)
    mod = ob.modifiers.new("VertX Stack", "NODES")
    cfgs = make_configs(min(zs), max(zs))
    res = {"blender": bpy.app.version_string, "gui": True, "shading_color_type": sp.shading.color_type,
           "region": (region.width, region.height), "reps": ARGS.reps}
    for k in range(3):                       # make the object active and visible in the viewport
        pass
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)
    with bpy.context.temp_override(window=win, area=area, region=region):
        bpy.ops.view3d.view_selected()
        bpy.ops.object.mode_set(mode="EDIT")
        uniq, inverse, counts, loop_start = scan_edit(ob)
        bm = bmesh.from_edit_mesh(me)
        bm.faces.ensure_lookup_table()
        lay = bm.loops.layers.color.get(LAYER)
        loops = {}
        for label, k in (("small", int(np.argmin(counts))), ("large", int(np.argmax(counts)))):
            li = np.flatnonzero(inverse == k)
            fi = np.searchsorted(loop_start, li, side="right") - 1
            off = li - loop_start[fi]
            loops[label] = [bm.faces[f].loops[o] for f, o in zip(fi.tolist(), off.tolist())]
        def redraw():
            t = now()
            bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=1)
            return now() - t
        out = {}
        for name in ("off", "bypass", "identity", "full"):
            apply_config(ob, mod, cfgs[name])
            eval_mesh(ob); redraw()
            row = {}
            row["redraw_idle"] = stats([redraw() for _ in range(ARGS.reps)])
            for label in ("small", "large"):
                ls = loops[label]
                tw, te, td, tt = [], [], [], []
                for r in range(ARGS.reps):
                    v = 0.15 + 0.12 * r
                    t0 = now()
                    for l in ls:
                        c = l[lay]; c[0] = v; c[1] = 0.3; c[2] = 1.0 - v
                    t1 = now()
                    bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)
                    eval_mesh(ob)
                    t2 = now()
                    d = redraw()
                    t3 = now()
                    tw.append(t1 - t0); te.append(t2 - t1); td.append(d); tt.append(t3 - t0)
                row[label] = {"corners": len(ls), "bmesh_write": stats(tw), "update+eval": stats(te),
                              "redraw": stats(td), "tick_total": stats(tt)}
            out[name] = row
    res["edit_mode"] = out
    with open(ARGS.out, "w") as f:
        json.dump(res, f, indent=1, default=str)
    print("DONE", ARGS.out)
    bpy.ops.wm.quit_blender()
    return None


def gui_esc():
    win = bpy.context.window_manager.windows[0]
    win.event_simulate(type="ESC", value="PRESS")
    win.event_simulate(type="ESC", value="RELEASE")
    bpy.app.timers.register(gui_run, first_interval=1.5)
    return None


if ARGS.gui:
    bpy.app.timers.register(gui_esc, first_interval=1.5)
else:
    main()
