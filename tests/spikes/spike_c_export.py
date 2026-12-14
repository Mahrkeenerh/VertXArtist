"""Spike C: what does a game artist get from glTF / FBX / OBJ / USD exports with default options?

Standalone. Builds a scene in memory (model collection with a cube carrying a `Main Color` BYTE_COLOR/CORNER
attribute + a geometry-nodes "stack" modifier that mixes 50% red over it, plus a gradient path object with a
display modifier that adds tubes), exports it in many option combinations, re-imports each file into a fresh
scene and prints what survived.

Rerun:
  /opt/games/steam_library/steamapps/common/Blender/blender -b --factory-startup \
      --python tests/spikes/spike_c_export.py [-- <scenario-name-substring>]
Output files + results.json go to OUT.
"""
import sys
sys.dont_write_bytecode = True
import json
import os
import traceback

import bpy
import bmesh

OUT = "/tmp/claude-1000/s/654663248050/scratchpad/spike-export"
os.makedirs(OUT, exist_ok=True)
ONLY = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else None

FORMATS = ("gltf", "fbx", "obj", "usd")
EXT = {"gltf": "glb", "fbx": "fbx", "obj": "obj", "usd": "usdc"}


# ----------------------------------------------------------------------------------- scene building
def base_color(i):
    """Known per-corner base colour (linear). Mean R = ~0.2, composite (50% red) mean R = ~0.6."""
    return (i / 24 * 0.4, 0.2, 0.3, 1.0)


def make_stack(probe=False, gate=False):
    ng = bpy.data.node_groups.new("Stack", 'GeometryNodeTree')
    ng.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    ng.interface.new_socket("View Alpha", in_out='INPUT', socket_type='NodeSocketBool')
    ng.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    N, L = ng.nodes, ng.links
    gi, go = N.new("NodeGroupInput"), N.new("NodeGroupOutput")

    na = N.new("GeometryNodeInputNamedAttribute")
    na.data_type = 'FLOAT_COLOR'
    na.inputs["Name"].default_value = "Main Color"
    mix = N.new("ShaderNodeMix")
    mix.data_type = 'RGBA'
    mix.inputs[0].default_value = 0.5
    rgba = [s for s in mix.inputs if s.type == 'RGBA']
    L.new(na.outputs["Attribute"], rgba[0])
    rgba[1].default_value = (1.0, 0.0, 0.0, 1.0)
    comp = [s for s in mix.outputs if s.type == 'RGBA'][0]

    # "view alpha as greyscale" stand-in: replace the colour with flat grey when the switch is on
    view = N.new("GeometryNodeSwitch")
    view.input_type = 'RGBA'
    view.inputs["True"].default_value = (0.25, 0.25, 0.25, 1.0)
    L.new(comp, view.inputs["False"])
    if gate:
        isv = N.new("GeometryNodeIsViewport")
        band = N.new("FunctionNodeBooleanMath")
        band.operation = 'AND'
        L.new(gi.outputs["View Alpha"], band.inputs[0])
        L.new(isv.outputs[0], band.inputs[1])
        L.new(band.outputs[0], view.inputs["Switch"])
    else:
        L.new(gi.outputs["View Alpha"], view.inputs["Switch"])
    final = view.outputs[0]

    if probe:  # pure blue when the evaluation counts as viewport, pure green when render
        isv2 = N.new("GeometryNodeIsViewport")
        sw = N.new("GeometryNodeSwitch")
        sw.input_type = 'RGBA'
        sw.inputs["True"].default_value = (0.0, 0.0, 1.0, 1.0)
        sw.inputs["False"].default_value = (0.0, 1.0, 0.0, 1.0)
        L.new(isv2.outputs[0], sw.inputs["Switch"])
        final = sw.outputs[0]

    st = N.new("GeometryNodeStoreNamedAttribute")
    st.data_type = 'BYTE_COLOR'
    st.domain = 'CORNER'
    st.inputs["Name"].default_value = "Main Color"
    L.new(gi.outputs["Geometry"], st.inputs["Geometry"])
    L.new(final, st.inputs["Value"])
    L.new(st.outputs["Geometry"], go.inputs["Geometry"])
    return ng


def make_display():
    ng = bpy.data.node_groups.new("GradDisplay", 'GeometryNodeTree')
    ng.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    ng.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    N, L = ng.nodes, ng.links
    gi, go = N.new("NodeGroupInput"), N.new("NodeGroupOutput")
    m2c = N.new("GeometryNodeMeshToCurve")
    circ = N.new("GeometryNodeCurvePrimitiveCircle")
    circ.inputs["Resolution"].default_value = 8
    circ.inputs["Radius"].default_value = 0.05
    c2m = N.new("GeometryNodeCurveToMesh")
    c2m.inputs["Fill Caps"].default_value = True
    join = N.new("GeometryNodeJoinGeometry")
    L.new(gi.outputs[0], m2c.inputs["Mesh"])
    L.new(m2c.outputs["Curve"], c2m.inputs["Curve"])
    L.new(circ.outputs["Curve"], c2m.inputs["Profile Curve"])
    L.new(gi.outputs[0], join.inputs[0])        # keeps the raw wire like the real display modifier
    L.new(c2m.outputs["Mesh"], join.inputs[0])
    L.new(join.outputs[0], go.inputs[0])
    return ng


def build(cfg):
    """cfg keys: mat, extra, active, render_idx, stack=(show_viewport, show_render), probe, gate, view_alpha,
    grad (bool), grad_show_render, grad_hide_render, grad_hide_viewport, grad_hide_eye, grad_display,
    grad_child_coll, grad_excl_child, select (None|'cube')"""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    model = bpy.data.collections.new("Model")
    scene.collection.children.link(model)

    # cube
    me = bpy.data.meshes.new("Cube")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bm.to_mesh(me)
    bm.free()
    attr = me.color_attributes.new("Main Color", 'BYTE_COLOR', 'CORNER')
    for i, d in enumerate(attr.data):
        d.color = base_color(i)
    if cfg.get("extra"):
        mask = me.color_attributes.new("Mask", 'BYTE_COLOR', 'CORNER')
        dirt = me.color_attributes.new("Dirt", 'FLOAT_COLOR', 'CORNER')
        for d in mask.data:
            d.color = (0.0, 1.0, 0.0, 1.0)
        for d in dirt.data:
            d.color = (0.0, 0.0, 1.0, 1.0)
        names = [c.name for c in me.color_attributes]
        if cfg.get("active"):
            me.color_attributes.active_color_name = cfg["active"]
        if cfg.get("render_idx") is not None:
            me.color_attributes.render_color_index = names.index(cfg["render_idx"])
    if cfg.get("mat"):
        mat = bpy.data.materials.new("M")
        nt = mat.node_tree
        bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
        if cfg.get("mat") != "unused":
            vc = nt.nodes.new("ShaderNodeVertexColor")
            vc.layer_name = "Main Color"
            nt.links.new(vc.outputs["Color"], bsdf.inputs["Base Color"])
        me.materials.append(mat)
    cube = bpy.data.objects.new("Cube", me)
    model.objects.link(cube)

    # stack modifier
    ng = make_stack(cfg.get("probe", False), cfg.get("gate", False))
    mod = cube.modifiers.new("Stack", 'NODES')
    mod.node_group = ng
    # 5.2: modifier inputs live in mod.properties.inputs[<socket identifier>]["value"], created after a depsgraph sync
    bpy.context.view_layer.update()
    ident = ng.interface.items_tree["View Alpha"].identifier
    mod.properties.inputs[ident]["value"] = bool(cfg.get("view_alpha", False))
    sv, sr = cfg.get("stack", (True, True))
    mod.show_viewport, mod.show_render = sv, sr

    # gradient object
    if cfg.get("grad", True):
        gm = bpy.data.meshes.new("PathMesh")
        gm.from_pydata([(3, 0, 0), (3, 0, 1), (3, 0, 2)], [(0, 1), (1, 2)], [])
        gm.attributes.new("vx_stop", 'FLOAT', 'POINT')
        g = bpy.data.objects.new("Path", gm)
        coll = model
        if cfg.get("grad_child_coll"):
            coll = bpy.data.collections.new("Gradients")
            model.children.link(coll)
        coll.objects.link(g)
        if not cfg.get("grad_no_display"):
            dm = g.modifiers.new("Display", 'NODES')
            dm.node_group = make_display()
            dm.show_render = cfg.get("grad_show_render", True)
        g.hide_render = cfg.get("grad_hide_render", False)
        g.hide_viewport = cfg.get("grad_hide_viewport", False)
        if cfg.get("grad_display"):
            g.display_type = cfg["grad_display"]
        if cfg.get("grad_coll_hide_render"):
            coll.hide_render = True
        if cfg.get("grad_coll_hide_viewport"):
            coll.hide_viewport = True
        if cfg.get("grad_excl_child"):
            bpy.context.view_layer.layer_collection.children["Model"].children["Gradients"].exclude = True
        if cfg.get("grad_hide_eye"):
            g.hide_set(True)

    bpy.context.view_layer.update()
    if cfg.get("select") == 'cube':
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        cube.select_set(True)
        bpy.context.view_layer.objects.active = cube
    else:
        for o in bpy.context.view_layer.objects:
            if not o.hide_get():
                o.select_set(True)
    return model


# ----------------------------------------------------------------------------------- export / import
def op_of(path):
    p = bpy.ops
    for part in path.split("."):
        p = getattr(p, part)
    return p


OPS = {"gltf": ("export_scene.gltf", "import_scene.gltf"), "fbx": ("export_scene.fbx", "import_scene.fbx"),
       "obj": ("wm.obj_export", "wm.obj_import"), "usd": ("wm.usd_export", "wm.usd_import")}


def valid(opname, kw):
    props = op_of(opname).get_rna_type().properties
    ok = {k: v for k, v in kw.items() if k in props}
    return ok, sorted(set(kw) - set(ok))


def do_export(fmt, path, kw):
    opn, _ = OPS[fmt]
    kw = dict(kw)
    if fmt == "gltf":
        kw.setdefault("export_format", "GLB")
    ok, skipped = valid(opn, kw)
    res = op_of(opn)(filepath=path, **ok)
    return res, skipped


def do_import(fmt, path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    _, opn = OPS[fmt]
    op_of(opn)(filepath=path)
    out = []
    for o in bpy.context.scene.objects:
        if o.type != 'MESH':
            out.append({"name": o.name, "type": o.type})
            continue
        me = o.data
        xs = [v.co.x for v in me.vertices]
        mx = sum(xs) / len(xs) if xs else 0
        cols = {}
        for ca in me.color_attributes:
            n = len(ca.data)
            m = [sum(d.color[c] for d in ca.data) / n for c in range(3)] if n else None
            cols[ca.name] = ([round(x, 3) for x in m] if m else None, ca.domain, ca.data_type)
        out.append({"name": o.name, "V": len(me.vertices), "E": len(me.edges), "F": len(me.polygons),
                    "meanx": round(o.matrix_world.translation.x + mx, 2), "cols": cols,
                    "active": me.color_attributes.active_color_name if len(me.color_attributes) else None})
    return out


def collection_export(fmt, path, model, ex):
    """Blender's collection exporters (File > Export per collection)."""
    ids = {"gltf": "IO_FH_gltf2", "fbx": "IO_FH_fbx", "obj": "IO_FH_obj", "usd": "IO_FH_usd"}
    with bpy.context.temp_override(collection=model):
        bpy.ops.collection.exporter_add(name=ids[fmt])
    ce = model.exporters[0]
    ce.export_properties.filepath = path
    for k, v in ex.items():
        if hasattr(ce.export_properties, k):
            setattr(ce.export_properties, k, v)
    with bpy.context.temp_override(collection=model):
        r = bpy.ops.collection.exporter_export(index=0)
    return r


# ----------------------------------------------------------------------------------- scenarios
FORCE = {"gltf": {"export_vertex_color": 'ACTIVE'}, "fbx": {}, "obj": {"export_colors": True}, "usd": {}}
APPLY = {"gltf": {"export_apply": True}, "fbx": {"use_mesh_modifiers": True}, "obj": {"apply_modifiers": True}, "usd": {}}
NOAPPLY = {"gltf": {"export_apply": False}, "fbx": {"use_mesh_modifiers": False}, "obj": {"apply_modifiers": False}, "usd": {}}
SEL = {"gltf": {"use_selection": True}, "fbx": {"use_selection": True}, "obj": {"export_selected_objects": True},
       "usd": {"selected_objects_only": True}}
RENDERABLE = {"gltf": {"use_renderable": True}, "fbx": {}, "obj": {}, "usd": {}}
VISIBLE = {"gltf": {"use_visible": True}, "fbx": {"use_visible": True}, "obj": {}, "usd": {}}
EDGES = {"gltf": {"use_mesh_edges": True}, "fbx": {"use_mesh_edges": True}, "obj": {}, "usd": {}}
# evaluation mode knobs (value = RENDER)
EVAL_RENDER = {"gltf": {}, "fbx": {"use_mesh_modifiers_render": True}, "obj": {"export_eval_mode": 'DAG_EVAL_RENDER'},
               "usd": {"evaluation_mode": 'RENDER'}}
EVAL_VIEW = {"gltf": {}, "fbx": {"use_mesh_modifiers_render": False}, "obj": {"export_eval_mode": 'DAG_EVAL_VIEWPORT'},
             "usd": {"evaluation_mode": 'VIEWPORT'}}


def merge(*dicts):
    out = {fmt: {} for fmt in FORMATS}
    for d in dicts:
        for fmt in FORMATS:
            out[fmt].update(d.get(fmt, {}))
    return out


S = []  # (name, cfg, per-format export kwargs, mode)


def add(name, cfg=None, *ex, mode="op"):
    S.append((name, cfg or {}, merge(*ex), mode))


# 1/2 colour exported? composite or base?
add("1_default_nomat", {})
add("1_default_withmat", {"mat": True})
add("1_default_mat_attr_unused", {"mat": "unused"})
add("2_ref_base", {"mat": True, "stack": (False, False)}, FORCE)
add("2_ref_composite", {"mat": True}, FORCE, APPLY)
add("2_forced_default_apply", {"mat": True}, FORCE)                 # colour forced on, apply option untouched
add("2_forced_apply_off", {"mat": True}, FORCE, NOAPPLY)
# 3/4 gradient object
add("3_gradient_default", {"mat": True}, FORCE)
add("4a_display_viewport_only", {"mat": True, "grad_show_render": False}, FORCE, APPLY)
add("4a_display_viewport_only_edges", {"mat": True, "grad_show_render": False}, FORCE, APPLY, EDGES)
add("4b_hide_render", {"mat": True, "grad_hide_render": True}, FORCE)
add("4b_hide_render_renderable", {"mat": True, "grad_hide_render": True}, FORCE, RENDERABLE)
add("4c_hide_viewport", {"mat": True, "grad_hide_viewport": True}, FORCE)
add("4c_hide_eye", {"mat": True, "grad_hide_eye": True}, FORCE)
add("4c_hide_eye_visible_only", {"mat": True, "grad_hide_eye": True}, FORCE, VISIBLE)
add("4d_display_wire", {"mat": True, "grad_display": 'WIRE'}, FORCE)
add("4d_display_bounds", {"mat": True, "grad_display": 'BOUNDS'}, FORCE)
add("4e_selected_only_cube", {"mat": True, "select": 'cube'}, FORCE, SEL)
add("4f_child_coll_excluded", {"mat": True, "grad_child_coll": True, "grad_excl_child": True}, FORCE)
add("4g_child_coll_hide_render", {"mat": True, "grad_child_coll": True, "grad_coll_hide_render": True}, FORCE)
add("4g_child_coll_hide_viewport", {"mat": True, "grad_child_coll": True, "grad_coll_hide_viewport": True}, FORCE)
add("4h_collexport_same_coll", {"mat": True}, FORCE, mode="coll")
add("4h_collexport_child_coll", {"mat": True, "grad_child_coll": True}, FORCE, mode="coll")
add("4h_collexport_hide_render", {"mat": True, "grad_hide_render": True}, FORCE, mode="coll")
add("4h_collexport_child_excluded", {"mat": True, "grad_child_coll": True, "grad_excl_child": True}, FORCE, mode="coll")
# 4 again, but with apply-modifiers ON (the only way to get the composite out of glTF), so tubes would be exported
add("4A_apply_baseline", {"mat": True}, FORCE, APPLY)
add("4A_hide_render", {"mat": True, "grad_hide_render": True}, FORCE, APPLY)
add("4A_hide_render_renderable", {"mat": True, "grad_hide_render": True}, FORCE, APPLY, RENDERABLE)
add("4A_hide_viewport", {"mat": True, "grad_hide_viewport": True}, FORCE, APPLY)
add("4A_hide_eye", {"mat": True, "grad_hide_eye": True}, FORCE, APPLY)
add("4A_hide_eye_visible_only", {"mat": True, "grad_hide_eye": True}, FORCE, APPLY, VISIBLE)
add("4A_child_coll_excluded", {"mat": True, "grad_child_coll": True, "grad_excl_child": True}, FORCE, APPLY)
add("4A_selected_only_cube", {"mat": True, "select": 'cube'}, FORCE, APPLY, SEL)
add("4A_collexport_same_coll", {"mat": True}, FORCE, APPLY, mode="coll")
add("4A_collexport_hide_render", {"mat": True, "grad_hide_render": True}, FORCE, APPLY, mode="coll")
add("4A_collexport_hide_render_renderable", {"mat": True, "grad_hide_render": True}, FORCE, APPLY, RENDERABLE, mode="coll")
add("4A_collexport_child_excluded", {"mat": True, "grad_child_coll": True, "grad_excl_child": True}, FORCE, APPLY, mode="coll")
# 5 colour attribute selection
add("5_multi_default", {"mat": True, "extra": True, "grad": False}, mode="op")
add("5_multi_default_forced", {"mat": True, "extra": True, "grad": False}, FORCE, APPLY)
add("5_multi_nomat_default", {"extra": True, "grad": False})
add("5_multi_active_mask", {"extra": True, "active": "Mask", "grad": False}, FORCE, APPLY)
add("5_multi_render_dirt", {"extra": True, "render_idx": "Dirt", "grad": False}, FORCE, APPLY)
add("5_multi_nomat_active_mask_default", {"extra": True, "active": "Mask", "grad": False})
add("5_multi_nomat_gltf_materialmode_activeopt", {"extra": True, "active": "Mask", "grad": False},
    {"gltf": {"export_vertex_color": 'ACTIVE', "export_all_vertex_colors": False}})
# 6 viewport-only stage + view switch + evaluation mode
add("6_stack_viewport_only", {"mat": True, "stack": (True, False)}, FORCE, APPLY)
add("6_stack_render_only", {"mat": True, "stack": (False, True)}, FORCE, APPLY)
add("6_view_alpha_ungated", {"mat": True, "view_alpha": True}, FORCE, APPLY)
add("6_view_alpha_gated", {"mat": True, "view_alpha": True, "gate": True}, FORCE, APPLY)
add("6_probe_default_eval", {"mat": True, "probe": True}, FORCE, APPLY)
add("6_probe_eval_render", {"mat": True, "probe": True}, FORCE, APPLY, EVAL_RENDER)
add("6_probe_eval_view", {"mat": True, "probe": True}, FORCE, APPLY, EVAL_VIEW)


def run():
    results = []
    for name, cfg, ex, mode in S:
        if ONLY and ONLY not in name:
            continue
        for fmt in FORMATS:
            rec = {"scenario": name, "fmt": fmt, "kw": ex[fmt]}
            path = os.path.join(OUT, f"{name}.{fmt}.{EXT[fmt]}")
            if os.path.exists(path):
                os.remove(path)
            try:
                model = build(cfg)
                if mode == "coll":
                    rec["res"] = str(collection_export(fmt, path, model, ex[fmt]))
                else:
                    r, skipped = do_export(fmt, path, ex[fmt])
                    rec["res"] = str(r)
                    rec["skipped_opts"] = skipped
                rec["exists"] = os.path.exists(path)
                rec["objs"] = do_import(fmt, path) if rec["exists"] else None
            except Exception as e:
                rec["error"] = f"{type(e).__name__}: {str(e)[:200]}"
                traceback.print_exc()
            results.append(rec)
            print("RESULT", json.dumps(rec, default=str))
            sys.stdout.flush()
    with open(os.path.join(OUT, "results.json"), "w") as f:
        json.dump(results, f, indent=1, default=str)


run()
