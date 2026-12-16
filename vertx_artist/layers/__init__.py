"""Color layers: channel tags (core/channels.py), views (one channel as grey), rename,
and the Color Layers operators. The panel is ui/layers.py."""
import bpy

from ..core import channels
from . import model, ops, views


def register():
    channels.register()
    model.register()
    for cls in ops.classes:
        bpy.utils.register_class(cls)
    views.register()


def unregister():
    for cls in reversed(ops.classes):
        bpy.utils.unregister_class(cls)
    model.unregister()
    channels.unregister()
