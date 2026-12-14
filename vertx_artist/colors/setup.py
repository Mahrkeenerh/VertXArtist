"""First run: one click from a mesh without a usable colour layer to visible colours (v3.5.3's Batch Color Init
folded in). The header shows the button for the active object's case, the skip line of Adjust Object Colors the
buttons for the other objects' cases; each fixes every mesh being edited that is in its case (no active colour layer:
Add; an active one of another type: Convert), without leaving Edit Mode. Meshes whose active layer is usable are never
touched."""
import bmesh
import bpy
import numpy as np

from ..core import attrs, table, undo

NAME = "Color"  # Blender's own default name, and v3.5.3's Batch Color Init's


def finish(me, name, render):
    """Make the layer `name` active and `render` the render colour, and update the edit mesh."""
    cas = me.color_attributes
    cas.active_color_name = name
    cas.render_color_index = cas.find(render)
    bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)


def show_attribute_colors(context):
    """Solid shading shows attribute colours (the user should see what they paint)."""
    for win in context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                shading = area.spaces.active.shading
                if shading.type == 'SOLID' and shading.color_type != 'VERTEX':
                    shading.color_type = 'VERTEX'


def case(ob):
    """Why the tools cannot use this mesh: 'ADD' (no active colour layer), 'CONVERT' (an active one of another type),
    or None (usable)."""
    attr = ob.data.color_attributes.active_color
    return 'ADD' if attr is None else None if attrs.usable(attr) else 'CONVERT'


def poll_case(context, which):
    """Edit Mode on a mesh, and some mesh being edited is in this case."""
    ob = context.active_object
    return (context.mode == 'EDIT_MESH' and ob is not None and ob.type == 'MESH'
            and any(case(o) == which for o in table.edit_objects().values()))


class VERTX_OT_add_color_layer(bpy.types.Operator):
    bl_idname = "vertx_artist.add_color_layer"
    bl_label = "Add Color Layer"
    bl_description = ("Add a white Byte Color layer on face corners to every mesh being edited that has no active "
                      "color layer, make it active, and show attribute colors in solid shading")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return poll_case(context, 'ADD')

    def execute(self, context):
        undo.flush()
        done = 0
        for ob in table.edit_objects().values():
            if case(ob) == 'ADD':
                name = ob.data.color_attributes.new(NAME, 'BYTE_COLOR', 'CORNER').name  # white; "Color" unless taken
                finish(ob.data, name, name)
                done += 1
        show_attribute_colors(context)
        table.mark_dirty(invalidate=True)
        self.report({'INFO'}, f"Added a color layer to {done} mesh(es)")
        return {'FINISHED'}


def corner_bytes(ob, name):
    """(n_corners, 4) uint8 display colours of any colour attribute (float or byte, point or corner)."""
    with attrs.snapshot(ob) as me:
        a = me.color_attributes[name]
        buf = np.empty(len(a.data) * 4, np.float32)
        a.data.foreach_get("color_srgb", buf)
        rgba = attrs.to_u8(buf.reshape(-1, 4))
        if a.domain == 'POINT':
            cv = np.empty(len(me.loops), np.int32)
            me.loops.foreach_get("vertex_index", cv)
            rgba = rgba[cv]
    return rgba


class VERTX_OT_convert_color_layer(bpy.types.Operator):
    bl_idname = "vertx_artist.convert_color_layer"
    bl_label = "Convert to Byte Color"
    bl_description = ("Convert the active color layer to Byte Color on face corners (same name and colors), on every "
                      "mesh being edited whose active color layer is of another type")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return poll_case(context, 'CONVERT')

    def execute(self, context):
        # Blender's geometry.color_attribute_convert refuses Edit Mode, so: read through a snapshot, rebuild in bmesh.
        undo.flush()
        done = 0
        for ob in table.edit_objects().values():
            if case(ob) != 'CONVERT':
                continue
            me = ob.data
            cas = me.color_attributes
            old = cas.active_color
            name = old.name
            render = cas[cas.render_color_index].name if cas.render_color_index >= 0 else name  # by name: indices shift
            rgba = corner_bytes(ob, name)
            cas.remove(old)
            cas.new(name, 'BYTE_COLOR', 'CORNER')
            bm = bmesh.from_edit_mesh(me)
            attrs.write_loops([loop for f in bm.faces for loop in f.loops], attrs.loop_layer(bm, name), rgba)
            finish(me, name, render)
            done += 1
        show_attribute_colors(context)
        table.mark_dirty(invalidate=True)
        self.report({'INFO'}, f"Converted the active color layer on {done} mesh(es)")
        return {'FINISHED'}


classes = (VERTX_OT_add_color_layer, VERTX_OT_convert_color_layer)
