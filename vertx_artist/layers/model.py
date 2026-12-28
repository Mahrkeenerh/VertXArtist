"""Color Layers: which meshes a layer change applies to, renaming a layer, the active layer's name field and the
tag-editing lock.

A tag or a view toggle set in the panel applies to the same-named layer of every mesh of the active object's stack
(stack/members.py), or of its own mesh when it is in no stack. A rename applies to the active object's mesh alone: its
tag, its view and the colour panel's switched-off name follow; other meshes and the stack's effects (base, Color Layer
sources, masks) keep the old name. A rename in Blender's own Color Attributes list is followed the same way: Blender
publishes it on the message bus (not a rename from Python), and `_check` then finds the mesh on which one name changed
in place since the last look (`_names`, kept up to date by the depsgraph handler for every updated mesh, which checks
too). Blender records its own undo step for that rename before the add-on sees it, so a follow-up that changes a tag or
a switched-off name is a second step (one Ctrl+Z takes it back, the next the rename itself; without it a redo would
lose the tag), in Object and in Edit Mode.
"""
import bpy

from ..core import channels, table, undo, watch
from ..gradients.sync import is_gradient
from ..stack import members
from . import views


def meshes(ob, name):
    """The meshes a tag or view change of the layer `name` on this object applies to: its own and those of its stack
    that have it (not library meshes: a change there is lost when the file is opened again)."""
    ng = members.stack_of(ob) if not is_gradient(ob) else None
    out = dict.fromkeys([ob.data, *(o.data for o in members.members(ng))] if ng else [ob.data])
    return [me for me in out if me.library is None and name in me.color_attributes]


def rename(me, old, new):
    """Rename the layer `old` of this mesh; returns the name given (made unique: Blender replaces an attribute whose
    name another one is given)."""
    out, k = new, 0
    while out in me.attributes:
        k += 1
        out = f"{new}.{k:03d}"
    me.color_attributes[old].name = out
    follow(me, old, out)
    return out


def follow(me, old, new):
    """After the mesh's layer `old` was renamed `new`: its tag and view and the colour panel's switched-off name
    follow. Returns whether anything outside the attributes changed."""
    changed = me.vertx_tags.get(old) is not None
    channels.rename(me, old, new)
    views.sync_mesh(me)
    remember(me)
    hidden = bpy.context.scene.vertx_hidden_layers  # switched off in the colour panel: stays off
    if old in hidden and new not in hidden:
        hidden.add().name = new
        changed = True
    table.mark_dirty(invalidate=True)
    return changed


# --- renames in Blender's own list --------------------------------------------------------------------------------

_names = {}  # mesh session_uid -> its colour layer names at the last look


def remember(me):
    _names[me.session_uid] = tuple(me.color_attributes.keys())


def _native_rename(me):
    """(old, new) if, since the last look, exactly one of the mesh's layer names changed in place, else None."""
    before = _names.get(me.session_uid)
    remember(me)
    now = _names[me.session_uid]
    if before is None or len(before) != len(now):
        return None
    diff = [i for i in range(len(now)) if before[i] != now[i]]
    if len(diff) != 1 or before[diff[0]] in now:
        return None
    return before[diff[0]], now[diff[0]]


def _check(me):
    """Follow a rename of one of the mesh's layers made since the last look (see the module docstring)."""
    pair = _native_rename(me)
    if pair is None or me.library is not None:
        return
    if follow(me, *pair):
        undo.touch("Rename Layer", file=True)


def _on_depsgraph(scene, depsgraph):
    if not _names:  # first look since the add-on was enabled
        _restore()
    if depsgraph.id_type_updated('MESH'):
        for u in depsgraph.updates:
            if isinstance(u.id, bpy.types.Mesh):
                _check(u.id.original)


def _on_name(*_):
    for me in bpy.data.meshes:
        _check(me)


def _subscribe(*_):
    """The message bus forgets its subscriptions with every file load."""
    for t in (bpy.types.ByteColorAttribute, bpy.types.FloatColorAttribute):
        bpy.msgbus.subscribe_rna(key=(t, "name"), owner=_names, args=(), notify=_on_name)


def _restore(*_):
    """Undo, redo, load (and the first look): the names are as the file holds them."""
    _names.clear()
    for me in bpy.data.meshes:
        remember(me)


def _get_name(self):
    attr = self.color_attributes.active_color
    return attr.name if attr is not None else ""


def _set_name(self, value):
    old = _get_name(self)
    if value and old and value != old:
        rename(self, old, value)


def _renamed(self, context):
    """Blender records the rename's undo step itself, also in Edit Mode (the field belongs to the mesh being edited);
    flagged here, that step stores the whole file (the switched-off names are the scene's)."""
    undo.store_file()


def register():
    watch.subscribe("depsgraph_update_post", _on_depsgraph)
    for e in ("undo_post", "redo_post", "load_post"):
        watch.subscribe(e, _restore)
    watch.subscribe("load_post", _subscribe)
    _subscribe()
    # The list's name field of the active layer (the other rows are labels: a click makes a row the active one).
    bpy.types.Mesh.vertx_layer_name = bpy.props.StringProperty(
        name="Name", description="Name of the layer on this mesh",
        get=_get_name, set=_set_name, update=_renamed)
    bpy.types.Scene.vertx_edit_tags = bpy.props.BoolProperty(
        name="Edit Channels", description="The channel tags of the layers can be changed in the list")


def unregister():
    bpy.msgbus.clear_by_owner(_names)
    del bpy.types.Scene.vertx_edit_tags
    del bpy.types.Mesh.vertx_layer_name
