"""Effect stacks: one per collection, run on its meshes by their VertX modifier.

The handlers keep things in step at a cost that does not grow with the meshes: new meshes, copies and deleted gradients
are looked at only when collections changed or the number of objects, collections, node groups or scenes did (an add,
duplicate, paste, append, delete or move always does one of those); a gradient's stops are synced only when its own
mesh had a geometry update. Undo, redo and
load bring in step only what is derived and what copies need (see stack/copies.py for why nothing more).
"""
import time

import bpy

from ..core import undo, watch
from ..gradients import objects, sync
from ..gradients.sync import is_gradient
from . import bake, copies, members, model, ops

_counts = None  # (objects, collections, node groups, scenes) at the last look
_seen = set()  # session uids of the objects and collections (Scene Collections too) at the last look
_active = [0]  # the active object at the last look (pointer)
timing = [0.0]  # seconds spent in the last depsgraph handler call (the budget test reads it)


def _ids():
    return len(bpy.data.objects), len(bpy.data.collections), len(bpy.data.node_groups), len(bpy.data.scenes)


def _uids():
    return {x.session_uid for x in (*bpy.data.objects, *bpy.data.collections, *(s.collection for s in bpy.data.scenes))}


def _structure(scene):
    global _counts, _seen
    now = _uids()
    new = now - _seen
    copies.split()
    if members.follow(scene, new) | copies.adopt(new):
        undo.touch("Join Effects", file=True)
    copies.refresh()
    _tidy_soon()
    sync.refresh()
    _counts, _seen = _ids(), now


def _tidy_soon():
    """copies.tidy on the next pass of Blender's main loop, after the evaluation (see stack/copies.py)."""
    if not bpy.app.timers.is_registered(copies.tidy):
        bpy.app.timers.register(copies.tidy, first_interval=0)


def _follow_active():
    """With a gradient object made the active one, its row is the stack's active row (its stops are the ones
    shown)."""
    ob = bpy.context.view_layer.objects.active if bpy.context.view_layer else None
    key = ob.as_pointer() if ob else 0
    if key == _active[0]:
        return
    _active[0] = key
    ng = members.stack_of(ob) if is_gradient(ob) else None
    if ng is not None:
        st = ng.vertx_stack
        i = next(k for k, e in enumerate(st.effects) if e.gradient == ob)
        if st.active_index != i:
            st.active_index = i


def _on_depsgraph(scene, depsgraph):
    t0 = time.perf_counter()
    if _counts is None:  # first tick since the add-on was enabled: take the file as it is
        _on_restore()
    elif depsgraph.id_type_updated('COLLECTION') or _ids() != _counts:
        _structure(scene)
    if sync._by_mesh and depsgraph.id_type_updated('MESH'):
        for u in depsgraph.updates:
            if u.is_updated_geometry and isinstance(u.id, bpy.types.Mesh):
                for ob in sync.of_mesh(u.id.original.session_uid):
                    sync.sync(ob)
    _follow_active()
    timing[0] = time.perf_counter() - t0


def _on_restore(*_):
    """Undo, redo, load: the file is as the user left it; split copies, re-derive, join and adopt nothing. The tubes
    take the current Gradient Path / Stop Size (a preference, which no undo or file carries)."""
    global _counts, _seen
    _counts, _seen = _ids(), _uids()  # first: should a step below fail, the next tick must not land here again
    copies.split()
    copies.refresh()
    _tidy_soon()
    sync.refresh()
    sync.sync_all()
    objects.resize_all()


def _on_load(*_):
    sync.forget()
    _active[0] = 0
    _on_restore()


def register():
    model.register()
    for cls in ops.classes + bake.classes:
        bpy.utils.register_class(cls)
    watch.subscribe("depsgraph_update_post", _on_depsgraph)
    for e in ("undo_post", "redo_post"):
        watch.subscribe(e, _on_restore)
    watch.subscribe("load_post", _on_load)


def unregister():
    global _counts
    _counts = None
    if bpy.app.timers.is_registered(copies.tidy):
        bpy.app.timers.unregister(copies.tidy)
    for cls in reversed(ops.classes + bake.classes):
        bpy.utils.unregister_class(cls)
    model.unregister()
