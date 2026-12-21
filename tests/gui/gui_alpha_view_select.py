"""Selecting an A layer shows its alpha as grey at once, also on an object that got the tagged mesh without the view
modifier (Link Object Data, a script, an append) or lost it (deleted by hand): the depsgraph handler adds it. Run in
Edit Mode (argument EDIT, the default) or OBJECT."""
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *
import numpy as np

MODE = sys.argv[-1] if sys.argv[-1] in ('EDIT', 'OBJECT') else 'EDIT'


def croc():
    return bpy.data.objects["Crocodile Ce 6/8"]


def shown_now(ob, layer):
    """Colours of the layer as the viewport last drew them (no depsgraph update forced)."""
    ev = ob.evaluated_get(bpy.context.view_layer.depsgraph)
    me = ev.to_mesh()
    try:
        a = me.color_attributes[layer]
        f = np.empty(len(a.data) * 4, np.float32)
        a.data.foreach_get("color_srgb", f)
        return np.round(f.reshape(-1, 4) * 255).astype(np.uint8)
    finally:
        ev.to_mesh_clear()


def grey_shown(ob, layer):
    st, sh = vx.read_u8(ob, layer), shown_now(ob, layer)
    return (sh[:, :3] == st[:, 3:4]).all()


def select(ob, layer):
    cas = ob.data.color_attributes
    cas.active_color_index = cas.find(layer)
    yield from wait_settled()
    yield from drawn("viewport")


def scenario():
    yield from setup_panel('NPANEL')
    views = vx.mod("layers.views")
    vx.activate(croc())
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.ops.vertx_artist.layer_add_channels(layer_name="Al", channels='A', a_channel_value=0.3)
    first = croc().data.color_attributes.keys()[0]
    yield from select(croc(), first)

    # a second object given the tagged mesh, without the modifier (as Ctrl+L Link Object Data does)
    twin = bpy.data.objects.new("twin", croc().data)
    bpy.context.scene.collection.objects.link(twin)
    twin.location.x = 5
    # and the crocodile's own modifier deleted by hand
    croc().modifiers.remove(views.modifier(croc()))
    for ob in (croc(), twin):
        assert views.modifier(ob) is None
    vx.activate(croc())
    bpy.ops.object.mode_set(mode=MODE)
    yield from wait_settled()
    yield from drawn("viewport")

    yield from select(croc(), "Al")
    yield from wait_until(lambda: all(views.modifier(o) is not None for o in (croc(), twin)), "the modifiers added")
    yield from drawn("viewport")
    yield 0.2
    for ob in (croc(), twin):
        assert grey_shown(ob, "Al"), ob.name
    yield from select(croc(), first)
    yield 0.2
    st = vx.read_u8(croc(), first)
    assert (shown_now(croc(), first) == st).all() and not views.modifier(croc()).show_viewport
    print(f"A layer selected shows grey on objects without the view modifier ({MODE}): ok", flush=True)


start(scenario)
