"""Colour palettes: file-wide on Palette datablocks (model.py), their files (formats.py) and operators (ops.py); the
panel block is ui/palettes.py."""
import bpy

from ..core import watch

from . import model, ops

classes = model.classes + ops.classes


def _keep(*_):
    """File > Append clears the fake user, and nothing uses a palette: without it the save would drop the palette."""
    for p in model.palettes():
        p.use_fake_user = True


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Palette.vertx = bpy.props.PointerProperty(type=model.VertXPalette)
    watch.subscribe("save_pre", _keep)


def unregister():
    watch.unsubscribe("save_pre", _keep)
    del bpy.types.Palette.vertx
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
