"""Reduce Colors: few colours from many (baked shading removed, near-duplicates absorbed). Grouping in numpy alone
(group.py), the colours in scope and the writes (model.py), the settings (props.py), the operators (ops.py), the
Color Space view with its points picked in Edit Mode (view.py) and the Preview on the meshes (preview.py)."""
import bpy

from ..colors import live
from ..core import table, watch
from . import model, ops, preview, props, view

classes = props.classes + ops.classes


def _on_table(t):
    view.follow(t)
    preview.follow(t)


def _on_reselect(t):
    model.on_reselect(t)
    view.follow(t)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.vertx_reduce = bpy.props.PointerProperty(type=props.VertXReduce)
    bpy.types.WindowManager.vertx_reduce_manual = bpy.props.BoolProperty(
        name="Manual", description="Compress the axes by hand and group in the color space")
    table.rebuilt.append(_on_table)
    table.reselected.append(_on_reselect)
    live.renamed.append(view.renamed)
    watch.subscribe("depsgraph_update_post", view.on_depsgraph, first=True)  # (before the table looks at the scope)
    for e in ("undo_post", "redo_post"):
        watch.subscribe(e, view.keep_active, first=True)
        watch.subscribe(e, view.picks_changed)
    for e in ("undo_pre", "redo_pre"):
        watch.subscribe(e, view.restoring)
    watch.subscribe("load_post", view.reset, first=True)


def unregister():
    watch.unsubscribe("depsgraph_update_post", view.on_depsgraph)
    for e in ("undo_post", "redo_post"):
        watch.unsubscribe(e, view.keep_active)
        watch.unsubscribe(e, view.picks_changed)
    for e in ("undo_pre", "redo_pre"):
        watch.unsubscribe(e, view.restoring)
    watch.unsubscribe("load_post", view.reset)
    if bpy.app.timers.is_registered(view._join_now):
        bpy.app.timers.unregister(view._join_now)
    live.renamed.remove(view.renamed)
    if preview.shown():
        preview.hide()  # (nothing could turn it off any more)
    view.reset()
    model.forget()
    del bpy.types.WindowManager.vertx_reduce_manual
    del bpy.types.Scene.vertx_reduce
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
