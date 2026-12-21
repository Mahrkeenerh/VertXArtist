"""Channel views: one channel of the active colour layer shown as grey, without touching the stored colours.

A modifier "VertX Channel View", pinned last in the object's modifier stack (after "VertX Effects"), runs the shared
group "VertX Channel View": it reads the layer named by its Layer input and stores the channel given by its Channel
input (0-3: R, G, B, A) as a grey into the same layer of the evaluated mesh. Shown (`wanted`) while the layer is the
active one and shown as a grey (core/channels.py `mode`): an 'A' layer; an R, G, B or RGBA layer with its view toggle on
(RGBA: its alpha). Every other layer is shown as stored (an R layer with the toggle off too: what the other channels
hold stays visible).

The Color Layers operators add and remove it (`update`, inside their undo step) on the objects of a mesh that has an 'A'
layer or a view toggle on. What it shows is derived from the mesh alone, so the depsgraph handler brings it in step
(`sync`: its inputs, and its viewport display off while nothing is shown, so it costs nothing): the active object's (and
its linked duplicates') after every update (the active layer is picked there), every one after undo, redo and load.
`sync` also adds it when the active layer is shown as a grey and the object has none (a tagged mesh given to an object
by Link Object Data, a script or an append; the modifier deleted by hand): derived state, so an undo step without it
just gets it again. It is never rendered; an export that applies modifiers in
viewport mode does see it (the layer's RGB is exported as the grey).
"""
import bpy

from ..core import attrs, channels, watch
from ..core.nodes import MARKER, SRGB_DECODE, new_tree, sk, srgb_group

NAME = "VertX Channel View"
GROUP = "view"  # MARKER value of the shared group


def modifier(ob):
    return next((md for md in ob.modifiers if md.type == 'NODES' and md.node_group is not None
                 and md.node_group.get(MARKER) == GROUP), None)


def wanted(ob):
    """(layer name, channel) the object's view shows now, or None."""
    me = ob.data
    attr = me.color_attributes.active_color
    if attr is None or not attrs.usable(attr):
        return None
    mode = channels.mode(me, attr.name)
    return (attr.name, channels.INDEX[mode[1]]) if mode[0] == '=' else None


def needed(me):
    """Some layer of the mesh is shown as a grey: an 'A' layer, or a view toggle on."""
    return any(channels.mode(me, t.name)[0] == '=' for t in me.vertx_tags)


def _build():
    g, b, gi, go = new_tree(NAME, [("Geometry", "NodeSocketGeometry"), ("Layer", "NodeSocketString"),
                                   ("Channel", "NodeSocketInt")], [("Geometry", "NodeSocketGeometry")])
    col, _ = b.named(gi.outputs["Layer"], 'FLOAT_COLOR')
    sep = b.new("FunctionNodeSeparateColor", mode='RGB')
    b.con(sep.inputs[0], col)
    # Named Attribute gives R, G, B linear and alpha as stored: alpha as a grey is decoded first (exact on bytes)
    grey = b.new("FunctionNodeCombineColor", mode='RGB')
    for i in range(3):
        b.con(grey.inputs[i], sep.outputs["Alpha"])
    dec = b.group(srgb_group(SRGB_DECODE))
    b.con(dec.inputs[0], grey.outputs[0])
    alpha = b.new("FunctionNodeSeparateColor", mode='RGB')
    b.con(alpha.inputs[0], dec.outputs[0])
    pick = b.new("GeometryNodeIndexSwitch", data_type='FLOAT')
    pick.index_switch_items.new()
    pick.index_switch_items.new()
    b.con(pick.inputs["Index"], gi.outputs["Channel"])
    for i, src in enumerate((sep.outputs["Red"], sep.outputs["Green"], sep.outputs["Blue"], alpha.outputs["Red"])):
        b.con(pick.inputs[i + 1], src)
    out = b.new("FunctionNodeCombineColor", mode='RGB')
    for i in range(3):
        b.con(out.inputs[i], sk(pick.outputs, "Output"))
    b.con(out.inputs["Alpha"], sep.outputs["Alpha"])
    b.con(go.inputs[0], b.store(gi.outputs["Geometry"], gi.outputs["Layer"], 'BYTE_COLOR', out.outputs[0], 'CORNER'))
    g[MARKER] = GROUP
    return g


def group():
    """The shared view group of this file, created on first use."""
    return next((g for g in bpy.data.node_groups if g.library is None and g.get(MARKER) == GROUP), None) or _build()


def _inputs(md):
    """The modifier's Layer and Channel input values (each has a `value`)."""
    items, values = md.node_group.interface.items_tree, md.properties.inputs
    return getattr(values, items["Layer"].identifier), getattr(values, items["Channel"].identifier)


def _add(ob):
    md = ob.modifiers.new(NAME, 'NODES')
    md.node_group = group()
    md.show_render = False
    md.show_in_editmode = True
    md.use_pin_to_last = True
    return md


def sync(ob):
    """Bring the object's view modifier in step with its active layer (adding it if missing and needed); writes only
    what differs."""
    md = modifier(ob)
    want = wanted(ob)
    if md is None:
        if want is None or ob.library is not None:
            return
        md = _add(ob)
    if md.show_viewport != (want is not None):
        md.show_viewport = want is not None
    if want is None:
        return
    layer, ch = _inputs(md)
    if (layer.value, ch.value) != want:
        layer.value, ch.value = want
        ob.update_tag()  # (a value set from Python is not evaluated by itself)


def objects_of(me):
    return [ob for ob in bpy.data.objects if ob.data == me and ob.library is None]


def sync_mesh(me):
    """`sync` every object of the mesh (the active layer belongs to the mesh)."""
    for ob in objects_of(me):
        sync(ob)


def update(me):
    """After a change of the mesh's tags (in an operator): its objects get the view modifier if it can show something,
    lose it if not, and show what they should."""
    for ob in objects_of(me):
        md = modifier(ob)
        if needed(me) and md is None:
            _add(ob)
        elif md is not None and not needed(me):
            ob.modifiers.remove(md)
            continue
        sync(ob)


def _on_depsgraph(scene, depsgraph):
    ob = bpy.context.view_layer.objects.active if bpy.context.view_layer else None
    if ob is not None and ob.type == 'MESH':
        if ob.data.users > 1:  # linked duplicates show the same active layer
            sync_mesh(ob.data)
        else:
            sync(ob)


def _on_restore(*_):
    for ob in bpy.data.objects:
        if ob.type == 'MESH' and ob.library is None:
            sync(ob)


def register():
    watch.subscribe("depsgraph_update_post", _on_depsgraph)
    for e in ("undo_post", "redo_post", "load_post"):
        watch.subscribe(e, _on_restore)
