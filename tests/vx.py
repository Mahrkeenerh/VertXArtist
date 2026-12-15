"""Helpers shared by tests."""
import importlib
import os
import sys
import tempfile

import addon_utils
import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_addon():
    """Enable the repo's add-on as the local extension bl_ext.vxdev.vertx_artist (see tests/run.py for why)."""
    sys.dont_write_bytecode = True
    root = tempfile.mkdtemp(prefix="vxdev_")
    os.symlink(os.path.join(ROOT, "vertx_artist"), os.path.join(root, "vertx_artist"))
    bpy.context.preferences.extensions.repos.new(name="vxdev", module="vxdev", custom_directory=root, remote_url="")
    addon_utils.modules_refresh()
    pkg = "bl_ext.vxdev.vertx_artist"
    if addon_utils.enable(pkg, default_set=True) is None:  # True: puts it in preferences.addons, which prefs.get() needs
        raise RuntimeError("add-on failed to enable")
    os.environ["VX_PKG"] = pkg
    return pkg


def read_u8(ob, layer):
    """(n_corners, 4) uint8 RGBA of a layer, in any mode (through the add-on's snapshot)."""
    attrs = mod("core.attrs")
    with attrs.snapshot(ob) as me:
        return attrs.colors_u8(me, layer)


def mod(name):
    """Import a submodule of the loaded add-on, e.g. mod("core.table")."""
    return importlib.import_module(os.environ["VX_PKG"] + "." + name)


def clear_scene():
    if bpy.context.mode != 'OBJECT':  # removing an object that is in Edit Mode leaks its edit mesh
        bpy.ops.object.mode_set(mode='OBJECT')
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob)
    for me in list(bpy.data.meshes):
        bpy.data.meshes.remove(me)


def shown_swatches():
    """The swatches the panel draws, in order (spare slots left out)."""
    sws = bpy.context.window_manager.vertx_swatches
    return [sws[i] for i in mod("colors.live").shown(sws)]


# --- effects ------------------------------------------------------------------------------------------------------
N_STRIP = 64  # quads in strip(): 256 corners, one per byte value


def strip(name="strip", layers=None, collection=None):
    """Quad strip along X (vertex x = 0..64, y = 0 / 1) with 256 corners. layers: {name: (256, 4) uint8}, the first
    made the active colour layer. Linked to `collection` (default: the scene collection)."""
    import numpy as np
    me = bpy.data.meshes.new(name)
    me.from_pydata([(x, y, 0) for x in range(N_STRIP + 1) for y in (0, 1)], [],
                   [(2 * i, 2 * i + 2, 2 * i + 3, 2 * i + 1) for i in range(N_STRIP)])
    for lname, rgba in (layers or {}).items():
        a = me.color_attributes.new(lname, 'BYTE_COLOR', 'CORNER')
        a.data.foreach_set("color_srgb", (np.asarray(rgba) / 255).astype(np.float32).ravel())
    if layers:
        me.color_attributes.active_color = me.color_attributes[next(iter(layers))]
    ob = bpy.data.objects.new(name, me)
    (collection or bpy.context.scene.collection).objects.link(ob)
    return ob


def evaluated(ob, layer):
    """(n_corners, 4) uint8 of a layer on the evaluated mesh (what the viewport shows)."""
    bpy.context.view_layer.update()
    ev = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    try:
        return mod("core.attrs").colors_u8(me, layer)
    finally:
        ev.to_mesh_clear()


def activate(ob):
    """Make `ob` the only selected object and the active one."""
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob


def reset_file():
    """An empty file (no factory scene), the add-on still enabled."""
    bpy.ops.wm.read_homefile(use_empty=True)
