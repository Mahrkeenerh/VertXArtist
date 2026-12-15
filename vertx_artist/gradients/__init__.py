"""Path gradients: a gradient object (a wire mesh you edit natively) with a list of colour stops; the stack runs its
core group (stack/build.py)."""
import bpy

from . import model, ops, sync


def register():
    model.register()
    for cls in ops.classes:
        bpy.utils.register_class(cls)


def unregister():
    sync.forget()
    for cls in reversed(ops.classes):
        bpy.utils.unregister_class(cls)
    model.unregister()
