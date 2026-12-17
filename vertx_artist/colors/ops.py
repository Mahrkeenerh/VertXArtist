"""Set Color, Select By Color and HSV Adjust (all meshes in scope, each on its own active layer, writing the channels
its tag and view toggle say: core/channels.py).

Set Color and HSV Adjust act on whatever is selected, whatever layers are switched off in the panel: in Edit Mode the
selected corners (Set Color: also the selected pinned stops of gradient paths being edited), in Object Mode every
corner of the selected meshes (written through attribute data). Select By Color
(Edit Mode only) belongs to the swatch list and only sees the listed layers (table.Table.listed)."""
import colorsys

import bmesh
import bpy
import numpy as np

from ..core import attrs, channels, table, undo
from ..gradients import ops as stops
from . import live


def selected_skipped():
    """Names of the objects with a selection but no usable layer: what a selection tool had to leave alone."""
    return [ob.name for ob in table.objects().values()
            if table.layer_of(ob) is None and (ob.data.total_vert_sel or not ob.data.is_editmode)]


def warn_skipped(op):
    names = selected_skipped()
    if names:
        op.report({'WARNING'}, "Skipped, no usable color layer: " + ", ".join(names))


def current(op, warn=True):
    """A fresh table, or None after reporting why not. `warn`: also report the objects skipped (the panel's skip line
    shows them already; worth repeating only where the selection on them is left alone)."""
    t = table.get()
    if not t.scans:
        op.report({'WARNING'}, "No usable color layer")
        return None
    if warn:
        warn_skipped(op)
    return t


def lookup(sorted_keys, packed):
    """Index into `sorted_keys` for each packed colour, -1 where absent."""
    i = np.minimum(np.searchsorted(sorted_keys, packed), len(sorted_keys) - 1)
    return np.where(sorted_keys[i] == packed, i, -1)


class Whole:
    """Tooltip: in Object Mode the operator acts on every corner of the selected objects (`object_description`)."""

    @classmethod
    def description(cls, context, props):
        return cls.object_description if context.mode == 'OBJECT' else cls.bl_description


def selected_loops(bm):
    """The corners Set Color acts on, straight from the edit mesh (as table.Scan.select): every corner of a selected
    vertex on a visible face in vertex / edge mode, the corners of selected faces in face-only mode. Walking the bmesh
    beats resolving table indices (2.49M model, 25% selected: 0.25 s against 0.6 s, and no rescan needed)."""
    if table.faces_mode():
        return [loop for f in bm.faces if f.select for loop in f.loops]
    return [loop for v in bm.verts if v.select for loop in v.link_loops if not loop.face.hide]


class VERTX_OT_set_color(Whole, bpy.types.Operator):
    bl_idname = "vertx_artist.set_color"
    bl_label = "Set Color"
    bl_description = ("Apply the color to the selection (the channels the layer's tag says; RGB on an RGBA layer; "
                      "a layer shown as grey takes the color's value into that channel). With colors selected in the "
                      "Color Space: give their colors this color, in the selection (none selected: everywhere)")
    object_description = ("Apply the color to the whole of every selected object (the channels the layer's tag says; "
                          "RGB on an RGBA layer; a layer shown as grey takes the color's value into that channel)")
    bl_options = {'REGISTER', 'UNDO'}

    color: bpy.props.FloatVectorProperty(name="Color", size=3, subtype='COLOR_GAMMA', min=0.0, max=1.0,
                                         default=(1, 1, 1))
    use_static: bpy.props.BoolProperty(
        default=False, options={'HIDDEN', 'SKIP_SAVE'},
        description="Take the color from the panel (what a shortcut needs)")

    @classmethod
    def poll(cls, context):
        return table.usable_in(context) or bool(stops.edited(context))

    @classmethod
    def description(cls, context, props):
        if stops.edited(context) and not table.usable_in(context):
            return "Apply the color to the pinned stops at the selected points of the gradient's path"
        return super().description(context, props)

    def execute(self, context):
        undo.flush()
        if self.use_static:  # copy the panel's colour in, so the redo panel shows what was used
            self.color = context.window_manager.vertx_settings.color
            self.use_static = False
        return apply_color(self, context, self.color)


def apply_color(op, context, color):
    """Set Color's work (also a palette colour's check mark): the selected corners (Object Mode: every corner of the
    selected meshes) and the selected pinned stops of gradient paths in Edit Mode get `color`; `op` reports. With
    points picked in the Color Space (Edit Mode), their colours get `color` instead (set_points)."""
    gradients = stops.edited(context)  # gradient paths in Edit Mode: their selected pinned stops
    pinned = sum(stops.color_selected(ob, color) for ob in gradients)
    if pinned:
        undo.store_file()  # (the stops live on the object: Edit Mode's undo steps store only meshes otherwise)
    from ..reduce import view  # (reduce imports this module)
    if view.joined() and view.mesh().total_vert_sel:
        return set_points(op, color)
    objs, _ = table.scope()  # no scan: Set Color needs no table
    if not objs:
        if not pinned:
            op.report({'WARNING'}, "No pinned stop selected" if gradients else "No usable color layer")
        return {'FINISHED'} if pinned else {'CANCELLED'}
    warn_skipped(op)
    rgb = attrs.to_u8(color)
    total = 0
    for ob, layer in objs:
        value, mask = channels.written(rgb, channels.mode(ob.data, layer))
        if not ob.data.is_editmode:  # Object Mode: every corner
            rgba = attrs.read_all(ob, layer)
            m = np.array(mask)
            rgba[:, m] = value[m]
            attrs.write_all(ob, layer, rgba)
            total += len(rgba)
            continue
        bm = bmesh.from_edit_mesh(ob.data)
        loops = selected_loops(bm)
        if loops:
            attrs.write_loops(loops, attrs.loop_layer(bm, layer), value, mask)
            bmesh.update_edit_mesh(ob.data, loop_triangles=False, destructive=False)
            total += len(loops)
    if total == 0 and not pinned:
        op.report({'WARNING'}, "Nothing selected")
        return {'CANCELLED'}
    table.mark_dirty(invalidate=True)
    return {'FINISHED'}


def set_points(op, color):
    """The colours of the points picked in the Color Space become `color` on the edited meshes: within their selection
    when there is one, otherwise everywhere (alpha and channel tags as Set Color); one undo step; the dots follow, the
    new colour picked."""
    from ..reduce import model, view
    t = current(op)
    if t is None:
        return {'CANCELLED'}
    view.whole()
    old = view.picked()
    rgb = attrs.to_u8(color)
    new = model.shows(t, old, rgb)
    n = model.assign(t, old, rgb)
    if n:
        table.mark_dirty(invalidate=True)
        view.assigned(old, new)
    undo.store_file()  # (the dots' stored colours with their mesh)
    op.report({'INFO'}, f"{len(old):,} color{'s' if len(old) != 1 else ''} -> 1 ({n:,} corners)")
    return {'FINISHED'}


def hsv_match(a, b, ignore, tol):
    """HSV distance test of the old add-on (hue is circular); channels flagged in `ignore` always match."""
    dh = abs(a[0] - b[0])
    d = (min(dh, 1.0 - dh), abs(a[1] - b[1]), abs(a[2] - b[2]))
    return all(ig or x <= tol for ig, x in zip(ignore, d))


class VERTX_OT_select_by_color(bpy.types.Operator):
    bl_idname = "vertx_artist.select_by_color"
    bl_label = "Select By Color"
    bl_description = "Select the vertices / faces that have this color (Shift: add to the selection)"
    bl_options = {'REGISTER', 'UNDO'}

    key: bpy.props.IntProperty(default=-1, options={'HIDDEN', 'SKIP_SAVE'})  # set by every button; Shift+R repeats it
    tolerance: bpy.props.FloatProperty(
        name="Tolerance", default=0.0, min=0.0, max=1.0, precision=2,
        description="Face select mode: how much of a face can have other colors (it always needs a corner of the color)")
    additive: bpy.props.BoolProperty(name="Additive", description="Add to the current selection")
    # SKIP_SAVE: a change in the redo panel applies to that selection only; every click starts from the defaults below,
    # v3.5.3's (it carried them over to later clicks). HSV Tolerance 0.0001 matches the clicked colour alone, as 0
    # would, but with a channel ignored it also absorbs float rounding in the others (same hue and saturation).
    ignore_hue: bpy.props.BoolProperty(name="Ignore Hue", options={'SKIP_SAVE'})
    ignore_saturation: bpy.props.BoolProperty(name="Ignore Saturation", options={'SKIP_SAVE'})
    ignore_value: bpy.props.BoolProperty(name="Ignore Value", options={'SKIP_SAVE'})
    hsv_tolerance: bpy.props.FloatProperty(
        name="HSV Tolerance", default=0.0001, min=0.0, max=1.0, precision=4, step=1, options={'SKIP_SAVE'},
        description="Distance tolerance for HSV comparison (0 means exact match)")

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH' and table.usable_in(context)

    def invoke(self, context, event):
        self.additive = event.shift
        return self.execute(context)

    def execute(self, context):
        undo.flush()
        t = current(self, warn=False)
        if t is None:
            return {'CANCELLED'}
        ref = t.entry(self.key)
        if ref is None:
            self.report({'WARNING'}, "That color is not in the listed layers any more")
            return {'CANCELLED'}
        ignore = (self.ignore_hue, self.ignore_saturation, self.ignore_value)
        hits = sorted(e.key for e in t.entries if hsv_match(ref.hsv, e.hsv, ignore, self.hsv_tolerance))
        hits = np.array(hits, np.int64)
        if not self.additive:
            bpy.ops.mesh.select_all(action='DESELECT')
        mode = context.tool_settings.mesh_select_mode
        objs = table.edit_objects()
        for scan in t.listed.values():
            ok = lookup(hits, scan.packed) >= 0
            if not ok.any():
                continue
            me = objs[scan.key].data
            bm = bmesh.from_edit_mesh(me)
            if mode[0] or mode[1]:
                # every vertex with a corner of a matching color on a visible face (v3.5.3 counted hidden faces too,
                # and applied Tolerance here when HSV Tolerance was 0 and nothing ignored)
                bm.verts.ensure_lookup_table()
                select_visible(bm.verts, np.unique(scan.cverts[ok & scan.vis]))
            if mode[2]:
                # v3.5.3: matching / total >= 1 - tolerance (same float maths), plus (our departure: at tolerance 1
                # v3.5.3 selected every face) at least one matching corner
                size = scan.sizes()
                match = np.add.reduceat(ok.astype(np.int64), scan.starts)
                bm.faces.ensure_lookup_table()
                select_visible(bm.faces, np.flatnonzero((match > 0) & (match / size >= 1 - self.tolerance)))
            old = bm.select_mode
            bm.select_mode = {'VERT'} if (mode[0] or mode[1]) else old  # edges / faces follow their vertices
            bm.select_flush_mode()
            bm.select_mode = old
            bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)
            table.mark_own([me.session_uid], "select")  # its echo is a selection change, not a colour edit
        table.reselect(t)  # the counts as of this selection, for the Active row (the echo re-reads the same)
        live.pick(t, ref.key)
        return {'FINISHED'}


def select_visible(elems, indices):
    """Select these bmesh elements, skipping hidden ones (Blender never selects hidden elements)."""
    for i in indices.tolist():
        e = elems[i]
        if not e.hide:
            e.select_set(True)


def adjust(key, h, s, v):
    """Packed colour -> 0-255 RGB after shifting hue (fraction of a turn) and saturation / value (clamped).
    Byte-exact with v3.5.3, which did this on bmesh loop colours: a byte b reads as b * float32(1 / 255)."""
    rgb = np.array(table.unpack(key), np.float32) * np.float32(1 / 255)
    hh, ss, vv = colorsys.rgb_to_hsv(*rgb.tolist())
    rgb = colorsys.hsv_to_rgb((hh + h) % 1.0, max(0.0, min(1.0, ss + s)), max(0.0, min(1.0, vv + v)))
    return attrs.to_u8(rgb).tolist()


class VERTX_OT_adjust_hsv(Whole, bpy.types.Operator):
    bl_idname = "vertx_artist.adjust_hsv"
    bl_label = "Adjust HSV"
    bl_description = "Shift hue, saturation and value of the selection"
    object_description = "Shift hue, saturation and value of the whole of every selected object"
    bl_options = {'REGISTER', 'UNDO'}

    hue_change: bpy.props.IntProperty(name="Hue", description="Degrees")
    saturation_change: bpy.props.IntProperty(name="Saturation", description="Percent")
    value_change: bpy.props.IntProperty(name="Value", description="Percent")

    @classmethod
    def poll(cls, context):
        return table.usable_in(context)

    def execute(self, context):
        undo.flush()
        t = current(self)
        if t is None:
            return {'CANCELLED'}
        h, s, v = self.hue_change / 360, self.saturation_change / 100, self.value_change / 100
        objs = table.objects()
        done = False
        for scan in t.scans.values():  # every scan, listed or not
            if scan.sel is None:  # Object Mode: every corner, one value per colour
                keys, which = np.unique(scan.packed, return_inverse=True)
                new = np.array([channels.written(adjust(k, h, s, v), scan.mode)[0] for k in keys.tolist()],
                               np.uint8).reshape(-1, 4)
                m = np.array(channels.written((0, 0, 0), scan.mode)[1])
                rgba = scan.rgba.copy()
                rgba[:, m] = new[which.ravel()][:, m]
                attrs.write_all(objs[scan.key], scan.layer, rgba)
                done = True
                continue
            corners = np.flatnonzero(scan.sel)
            if not corners.size:
                continue
            # Corners grouped by colour, one loop resolution per mesh, then one single-value write per colour (fast)
            keys, which, counts = np.unique(scan.packed[corners], return_inverse=True, return_counts=True)
            me = objs[scan.key].data
            bm = bmesh.from_edit_mesh(me)
            lay = attrs.loop_layer(bm, scan.layer)
            loops = attrs.resolve_loops(bm, scan.starts, corners[np.argsort(which, kind="stable")])
            at = 0
            for k, n in zip(keys.tolist(), counts.tolist()):
                attrs.write_loops(loops[at:at + n], lay, *channels.written(adjust(k, h, s, v), scan.mode))
                at += n
            bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)
            done = True
        if not done:
            self.report({'WARNING'}, "Nothing selected")
            return {'CANCELLED'}
        table.mark_dirty(invalidate=True)
        return {'FINISHED'}


class VERTX_OT_toggle_layer(bpy.types.Operator):
    bl_idname = "vertx_artist.toggle_layer"
    bl_label = "Toggle Layer"
    bl_description = ("List this layer's colors in Adjust Object Colors (Set Color and HSV Adjust act on the "
                      "selection either way)")
    # An undo step of its own: it marks the file modified, and Ctrl+Z of another step never flips the toggle back
    # (without one, undoing past the start of Edit Mode restored the scene as it was then).
    bl_options = {'INTERNAL', 'UNDO'}

    name: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        undo.flush()
        undo.store_file()  # (a scene setting: Edit Mode's undo steps store only meshes otherwise)
        hidden = context.scene.vertx_hidden_layers
        i = hidden.find(self.name)
        if i >= 0:
            hidden.remove(i)
        else:
            hidden.add().name = self.name
        names = {a.name for me in bpy.data.meshes for a in me.color_attributes}
        for i in reversed(range(len(hidden))):  # forget names no mesh of the file has any more
            if hidden[i].name not in names:
                hidden.remove(i)
        table.rescan()  # a toggle changes no mesh: no depsgraph update would rescan
        return {'FINISHED'}


classes = (VERTX_OT_set_color, VERTX_OT_select_by_color, VERTX_OT_adjust_hsv, VERTX_OT_toggle_layer)
