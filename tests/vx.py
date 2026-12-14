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
