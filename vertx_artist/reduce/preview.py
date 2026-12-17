"""Preview: what Apply or Cluster would write (one at a time), shown on the selected meshes while the settings change,
without touching the stored colours. Object Mode only.

A modifier "VertX Reduce Preview", first in the modifier stack (before "VertX Effects"), on every selected mesh in
scope runs the shared group "VertX Reduce Preview": it takes the colour each corner shows on the object's active layer
(in display bytes, with the channels its tag leaves out set to 0, as the tools list it: core/channels.py), finds that
colour in a lookup mesh and stores the lookup's new colour into the same layer of the evaluated mesh (alpha and the
channels left out as stored). The lookup mesh, "VertX Reduce Lookup", has one vertex per colour in scope, at its RGB
bytes, with the colour Apply or Cluster would give it in `vx_new`: a lookup of the nearest vertex is exact for byte
colours. Its object is in no collection (never drawn, never rendered; the group's Object Info node keeps it). A slider
tick rewrites `vx_new` alone; new colours in scope rewrite the vertices.

On = the group exists. The lookup mesh stores the colours it holds (`vx_keys`, `vx_counts`), which button it previews
(`vx_mode`) and the settings it was filled with (`vx_layout`), so undo, redo and a reload need nothing else. After
every rescan in Object Mode (scope, selection, colours) the modifiers follow the selection and the lookup the colours
in scope (none: it keeps the last ones). Edit Mode: the modifiers are not shown there (the selection inside a mesh is
unknown to them) and nothing follows. Layers shown as a grey (an A layer, a view toggle on) are not previewed. Cluster
and Apply turn the preview off in their own step (it would group their result again); off removes the modifiers, the
lookup and the groups. """
import bpy
import numpy as np

from ..core import channels, table
from ..core.nodes import MARKER, SRGB_ENCODE, new_tree, sk, srgb_group
from . import group, model

NAME = "VertX Reduce Preview"
GROUP = "reduce_preview"  # MARKER value of the shared group
NEW = "vx_new"


def tree():
    """The preview's node group, or None when the preview is off."""
    return next((g for g in bpy.data.node_groups if g.library is None and g.get(MARKER) == GROUP), None)


def shown():
    return tree() is not None


def lookup():
    """The lookup mesh, or None."""
    g = tree()
    if g is None:
        return None
    ob = next(n for n in g.nodes if n.bl_idname == "GeometryNodeObjectInfo").inputs["Object"].default_value
    return ob.data if ob is not None else None


def modifier(ob):
    return next((md for md in ob.modifiers if md.type == 'NODES' and md.node_group is not None
                 and md.node_group.get(MARKER) == GROUP), None)


def _build(ob):
    g, b, gi, go = new_tree(NAME, [("Geometry", "NodeSocketGeometry"), ("Layer", "NodeSocketString"),
                                   ("Keep", "NodeSocketVector")], [("Geometry", "NodeSocketGeometry")])
    info = b.new("GeometryNodeObjectInfo", transform_space='ORIGINAL')
    info.inputs["Object"].default_value = ob
    look = info.outputs["Geometry"]
    col, _ = b.named(gi.outputs["Layer"], 'FLOAT_COLOR')  # linear
    enc = b.group(srgb_group(SRGB_ENCODE))
    b.con(enc.inputs[0], col)
    sep = b.new("FunctionNodeSeparateColor", mode='RGB')
    b.con(sep.inputs[0], enc.outputs[0])
    xyz = b.new("ShaderNodeCombineXYZ")
    for i, ch in enumerate(("Red", "Green", "Blue")):
        b.con(xyz.inputs[i], sep.outputs[ch])
    at = b.new("ShaderNodeVectorMath", operation='MULTIPLY')  # the bytes shown: those of the kept channels, else 0
    b.con(at.inputs[0], xyz.outputs[0])
    keep255 = b.new("ShaderNodeVectorMath", operation='SCALE')
    b.con(keep255.inputs[0], gi.outputs["Keep"])
    b.con(keep255.inputs["Scale"], 255.0)
    b.con(at.inputs[1], keep255.outputs[0])
    near = b.new("GeometryNodeSampleNearest", domain='POINT')
    b.con(near.inputs["Geometry"], look)
    b.con(near.inputs["Sample Position"], at.outputs[0])
    new, _ = b.named(NEW, 'FLOAT_COLOR')
    new = b.sample(look, 'FLOAT_COLOR', new, near.outputs["Index"])
    mix = b.new("ShaderNodeMix", data_type='VECTOR', factor_mode='NON_UNIFORM')  # the kept channels new, others stored
    b.con(sk(mix.inputs, "Factor", 'VECTOR'), gi.outputs["Keep"])
    b.con(sk(mix.inputs, "A", 'VECTOR'), col)
    b.con(sk(mix.inputs, "B", 'VECTOR'), new)
    rgb = b.new("ShaderNodeSeparateXYZ")
    b.con(rgb.inputs[0], sk(mix.outputs, "Result", 'VECTOR'))
    a = b.new("FunctionNodeSeparateColor", mode='RGB')
    b.con(a.inputs[0], col)
    out = b.new("FunctionNodeCombineColor", mode='RGB')
    for i in range(3):
        b.con(out.inputs[i], rgb.outputs[i])
    b.con(out.inputs["Alpha"], a.outputs["Alpha"])
    b.con(go.inputs[0], b.store(gi.outputs["Geometry"], gi.outputs["Layer"], 'BYTE_COLOR', out.outputs[0], 'CORNER'))
    g[MARKER] = GROUP
    return g


def mode():
    """'APPLY' or 'CLUSTER': what the preview shows; None when it is off."""
    me = lookup()
    return me.get("vx_mode") if me is not None else None


def set_mode(m):
    lookup()["vx_mode"] = m
    refresh()


def show(m='CLUSTER'):
    """Turn the preview on (of Apply or Cluster): the lookup and the group, then the modifiers and the colours
    (`follow`)."""
    me = bpy.data.meshes.new("VertX Reduce Lookup")
    me["vx_mode"] = m
    _store(me, np.zeros(0, np.uint32), np.zeros(0, np.int64))
    _build(bpy.data.objects.new(me.name, me))
    follow(table.get())


def hide():
    """Turn the preview off: every modifier, the lookup and the groups no longer used go."""
    g = tree()
    for ob in bpy.data.objects:
        md = modifier(ob) if ob.type == 'MESH' else None
        if md is not None:
            ob.modifiers.remove(md)
    me = lookup()
    inner = [n.node_tree for n in g.nodes if n.bl_idname == "GeometryNodeGroup"]
    bpy.data.node_groups.remove(g)
    if me is not None:
        for ob in [o for o in bpy.data.objects if o.data == me]:
            bpy.data.objects.remove(ob)
        bpy.data.meshes.remove(me)
    for ng in inner:  # the sRGB group, unless effects use it too
        if ng.users == 0:
            bpy.data.node_groups.remove(ng)


def _keep(me, layer):
    """The Keep input of a layer: 1 for the channels its colour is listed and written by, or None (shown as a grey:
    not previewed)."""
    mode = channels.mode(me, layer)
    return None if mode[0] == '=' else tuple(float(m) for m in channels.written((0, 0, 0), mode)[1][:3])


def follow(t):
    """After a rescan in Object Mode: modifiers on the selected meshes in scope (none elsewhere), the lookup on the
    colours in scope (none: the last ones), its new colours for the current settings."""
    me = lookup()
    if me is None or bpy.context.mode != 'OBJECT':
        return
    keys, counts = model.source(t)
    if len(keys) and not (np.array_equal(keys, _keys(me)) and np.array_equal(counts, _counts(me))):
        _store(me, keys, counts)
    want = {}
    with table.no_view():
        for ob in bpy.context.view_layer.objects:
            if ob.type == 'MESH' and ob.data.session_uid in t.scans and table.selected(ob):
                scan = t.scans[ob.data.session_uid]
                keep = _keep(ob.data, scan.layer)
                if keep is not None:
                    want[ob] = (scan.layer, keep)
    g = tree()
    for ob in bpy.data.objects:
        md = modifier(ob) if ob.type == 'MESH' else None
        if md is not None and ob not in want:
            ob.modifiers.remove(md)
    for ob, (layer, keep) in want.items():
        md = modifier(ob)
        if md is None:
            md = ob.modifiers.new(NAME, 'NODES')
            md.node_group = g
            md.show_render = md.show_in_editmode = False
        if ob.modifiers[0] != md:
            ob.modifiers.move(ob.modifiers.find(md.name), 0)
        items, values = g.interface.items_tree, md.properties.inputs
        lay, kp = getattr(values, items["Layer"].identifier), getattr(values, items["Keep"].identifier)
        if lay.value != layer or tuple(kp.value) != keep:
            lay.value, kp.value = layer, keep
            ob.update_tag()
    if me.get("vx_layout") != _layout_tag():
        refresh()


def refresh():
    """New colours for the current Manual settings: what Apply or Cluster would give every colour of the lookup."""
    me = lookup()
    if me is None or bpy.context.mode != 'OBJECT':  # (Edit Mode: nothing shown; `follow` catches up after it)
        return
    s = bpy.context.scene.vertx_reduce
    keys, counts = _keys(me), _counts(me)
    me["vx_layout"] = _layout_tag()
    if not len(keys):
        return
    new = model.flattened(keys, counts, s) if me["vx_mode"] == 'APPLY' else model.manual(keys, counts, s).new
    col = np.ones((len(keys), 4), np.float32)
    col[:, :3] = new / 255.0
    me.attributes[NEW].data.foreach_set("color_srgb", col.ravel())
    me.update()


def _layout_tag():
    return repr((mode(), bpy.context.scene.vertx_reduce.key()))


def _keys(me):
    return np.array(me.get("vx_keys", ()), np.uint32)


def _counts(me):
    return np.array(me.get("vx_counts", ()), np.int64)


def _store(me, keys, counts):
    """The lookup holds these colours: one vertex each at its RGB bytes."""
    me.clear_geometry()
    me.vertices.add(len(keys))
    me.vertices.foreach_set("co", group.unpack(keys).astype(np.float32).ravel())
    if NEW not in me.attributes:  # (clear_geometry removes it)
        me.attributes.new(NEW, 'FLOAT_COLOR', 'POINT')
    me["vx_keys"] = keys.tolist()
    me["vx_counts"] = counts.tolist()
    me["vx_layout"] = ""
    me.update()
