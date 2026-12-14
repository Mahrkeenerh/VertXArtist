"""Colour tools: swatches (WindowManager properties refilled from the table), Set Color, Select By Color, HSV Adjust
and the first-run layer operators."""
import bpy

from ..core import table, watch
from . import live, ops, props, setup

classes = props.classes + ops.classes + setup.classes


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.WindowManager.vertx_swatches = bpy.props.CollectionProperty(type=props.VertXSwatch)
    bpy.types.WindowManager.vertx_settings = bpy.props.PointerProperty(type=props.VertXSettings)
    bpy.types.Scene.vertx_hidden_layers = bpy.props.CollectionProperty(type=props.VertXLayerName)
    table.rebuilt.append(live.refill)
    watch.subscribe("load_post", live.reset)  # after the table's own rescan on load
    table.mark_dirty(invalidate=True)  # first scan once the UI is up


def unregister():
    live.reset()
    del bpy.types.Scene.vertx_hidden_layers
    del bpy.types.WindowManager.vertx_settings
    del bpy.types.WindowManager.vertx_swatches
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
