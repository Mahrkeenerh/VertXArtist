"""Upgrade v3.5 File: an opt-in button (never automatic), shown while the file holds v3.5.3 data.

v3.5.3 stored its settings as RNA properties `vrtxa_*` of Objects and Scenes; without that add-on registered they are
still readable as the IDs' system properties (`bl_system_properties_get()`), and `del` removes them for good (both
verified in 5.2.6, through save and reload). Enum values are stored as their index (CHANNELS order); values left at
their default are not stored at all.
- Object `vrtxa_layers` (name, channels) -> the mesh's channel tags (core/channels.py). Objects sharing a mesh may
  disagree (v3.5.3 kept them per object): a tag other than RGBA wins.
- Old 'A' layers held their value as a grey in RGB (its brightest channel counts, as v3.5.3 read them): converted once
  per mesh into real alpha, RGB white (as our own 'A' layers are made). A layer tagged in 4.0 already is left alone. Exception: `<name>_alpha` beside an RGBA `<name>` stays as it is, untagged, for Bake Alpha
  (layers/ops.py) to offer itself; beside a layer of any other tag it is converted.
- Scene `vrtxa_palettes` (every scene) -> native palettes (palettes/model.py); both store COLOR_GAMMA values, copied
  as they are. Unstored defaults: colour black, name "Color".
- Transformation stacks are discarded. Afterwards every `vrtxa_*` property of local objects and scenes is deleted, so
  the button goes away. Only local data; layers that no longer exist or are not byte colours per corner are ignored.
Whether the file holds old data is found on load, undo and redo (`_old`), not on every redraw.
"""
import bpy

from ..core import attrs, channels, table, undo, watch
from ..layers import views
from ..palettes import model as palettes
from ..stack import build, members

CHANNELS = ('RGBA', 'RGB', 'R', 'G', 'B', 'A', 'RG', 'RB', 'GB')  # v3.5.3's item order
PREFIX = "vrtxa_"
_old = [None]  # the file holds v3.5.3 data (None: not looked yet)


def _props(idb):
    """The ID's system properties if it is local and holds some v3.5.3 data, else None."""
    sp = idb.bl_system_properties_get() if idb.library is None else None
    return sp if sp is not None and any(k.startswith(PREFIX) for k in sp.keys()) else None


def _ids():
    return [*bpy.data.objects, *bpy.data.scenes]


def has_old():
    if _old[0] is None:
        _old[0] = any(_props(idb) is not None for idb in _ids())
    return _old[0]


def _look(*_):
    _old[0] = None


def _tags():
    """{(local) mesh: (one of its objects, {layer name: tag})} from the objects' old layer lists, a tag other than RGBA
    winning."""
    out = {}
    for ob in bpy.data.objects:
        sp = _props(ob)
        if sp is None or ob.type != 'MESH' or ob.data.library is not None:
            continue
        tags = out.setdefault(ob.data, (ob, {}))[1]
        for d in sp.get("vrtxa_layers", []):
            i, name = d.get("channels", 0), d.get("name", "")
            if tags.get(name, 'RGBA') == 'RGBA':
                tags[name] = CHANNELS[i] if 0 <= i < len(CHANNELS) else 'RGBA'
    return out


def _upgrade_mesh(ob, tags):
    """Tag the layers of one mesh (`ob`: one of its objects) and convert its 'A' layers. Returns how many layers got a
    tag."""
    me = ob.data

    def rgba(name):  # an existing byte colour layer whose resolved tag is RGBA
        a = me.color_attributes.get(name)
        return a is not None and attrs.usable(a) and tags.get(name, 'RGBA') == 'RGBA'
    n = 0
    for name, tag in tags.items():
        a = me.color_attributes.get(name)
        if a is None or not attrs.usable(a) or tag == 'RGBA' or channels.get(me, name) != 'RGBA':
            continue
        if tag == 'A':
            if name.endswith("_alpha") and rgba(name[:-6]):
                continue  # left as it is, for Bake Alpha
            old = attrs.read_all(ob, name)
            old[:, 3] = old[:, :3].max(axis=1)  # the grey into alpha, RGB white
            old[:, :3] = 255
            attrs.write_all(ob, name, old)
        channels.put(me, name, tag=tag)
        n += 1
    views.update(me)
    return n


def _palettes():
    n = 0
    for sc in bpy.data.scenes:
        sp = _props(sc)
        for d in sp.get("vrtxa_palettes", []) if sp is not None else ():
            p = palettes.new(d.get("name", "") or "Palette")
            colors = d.get("palette_colors", [])
            palettes.fill(p, [(c.get("name", "Color"), tuple(c.get("color", (0.0, 0.0, 0.0)))) for c in colors])
            p.vertx.index = min(max(d.get("index", 0), 0), max(len(colors) - 1, 0))
            n += 1
    return n


class VERTX_OT_upgrade(bpy.types.Operator):
    bl_idname = "vertx_artist.upgrade"
    bl_label = "Upgrade v3.5 File"
    bl_description = ("Bring this file's VertX Artist 3.5 data over: the layers' channel tags (old grey alpha layers "
                      "become real alpha, white in color: a material that used such a layer must read its alpha) and "
                      "the palettes. The old color transformation stacks are dropped, and "
                      "the old data is removed")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        if not has_old():
            cls.poll_message_set("This file holds no VertX Artist 3.5 data")
            return False
        return True

    def execute(self, context):
        undo.flush()
        n_tags = sum(_upgrade_mesh(ob, t) for ob, t in _tags().values())
        for ng in members.stacks():  # masks and sources are read by their layer's tag
            build.rebuild(ng)
        n_pals = _palettes()
        for idb in _ids():
            sp = _props(idb)
            for k in [k for k in sp.keys() if k.startswith(PREFIX)] if sp is not None else ():
                del sp[k]
        _old[0] = False
        self.report({'INFO'}, f"Upgraded: {n_tags} layer tags, {n_pals} palettes")
        table.mark_dirty(invalidate=True)
        undo.store_file()
        return {'FINISHED'}


def register():
    bpy.utils.register_class(VERTX_OT_upgrade)
    for e in ("undo_post", "redo_post", "load_post"):
        watch.subscribe(e, _look)


def unregister():
    _old[0] = None
    bpy.utils.unregister_class(VERTX_OT_upgrade)
