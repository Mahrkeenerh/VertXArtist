"""Reduce Colors operators: the three one-click presets (Clean Up, Flatten, Auto), the Manual steps (Apply, Cluster),
their previews, the Color Space toggles, and in Edit Mode Enable Color Selection (the dots join the Edit Mode session;
Set Color gives the colours of the points picked there one colour: colors/ops.py). Each write is one undo step and
acts like HSV Adjust: the selection in Edit Mode, the whole of every selected mesh in Object Mode. Apply and Cluster
turn the preview off in their step (it would work on their result again)."""
import bpy
import numpy as np

from ..colors.ops import Whole, current
from ..core import table, undo
from . import model, preview, view


def usable(cls, context):
    """Poll: something to work on; the tooltip of a greyed button says so."""
    if table.usable_in(context):
        return True
    cls.poll_message_set("Select an object with a color layer first")
    return False


class Reduce(Whole):
    bl_options = {'REGISTER', 'UNDO'}
    ends_preview = False

    @classmethod
    def poll(cls, context):
        return usable(cls, context)

    def execute(self, context):
        undo.flush()
        t = current(self)
        if t is None:
            return {'CANCELLED'}
        keys, counts = model.source(t)
        if not len(keys):
            self.report({'WARNING'}, "Nothing selected")
            return {'CANCELLED'}
        new = self.plan(context, keys, counts)
        after = len(np.unique(model.pack(new)))
        if model.write(t, keys, new):
            table.mark_dirty(invalidate=True)
        if self.ends_preview and preview.shown():
            preview.hide()
            undo.store_file()  # (Edit Mode's undo steps store only meshes otherwise)
        self.report({'INFO'}, f"{len(keys):,} -> {after:,} color{'s' if after != 1 else ''}")
        return {'FINISHED'}


class Counted(Reduce):
    """A preset that groups into a number of colours: 0 finds it, and the redo panel then holds what it found."""
    count: bpy.props.IntProperty(name="Colors", min=0, soft_max=64, options={'SKIP_SAVE'},
                                 description="Number of colors (0: find it from the colors)")
    greys = False

    def plan(self, context, keys, counts):
        new, self.count = model.grouped(keys, counts, 'HSV', self.comp, self.count or None, self.greys)
        return new


class VERTX_OT_reduce_clean_up(Reduce, bpy.types.Operator):
    bl_idname = "vertx_artist.reduce_clean_up"
    bl_label = "Clean Up"
    bl_description = ("Merge near-duplicate colors of the selection: the most-used color takes over every color within "
                      "the distance, then the next")
    object_description = ("Merge near-duplicate colors of every selected object: the most-used color takes over every "
                          "color within the distance, then the next")

    distance: bpy.props.FloatProperty(name="Distance", default=0.02, min=0.0, soft_max=0.2, precision=3, step=0.1,
                                      options={'SKIP_SAVE'},
                                      description="Distance in RGB (0-1) within which colors merge")

    def plan(self, context, keys, counts):
        return model.clean_up(keys, counts, self.distance)


class VERTX_OT_reduce_flatten(Counted, bpy.types.Operator):
    bl_idname = "vertx_artist.reduce_flatten"
    bl_label = "Flatten"
    bl_description = ("Group the selection's colors by hue and saturation, shading ignored (black, grey and white parts "
                      "stay apart); each group takes its color nearest the group's average")
    object_description = ("Group the colors of every selected object by hue and saturation, shading ignored (black, "
                          "grey and white parts stay apart); each group takes its color nearest the group's average")
    comp = (0, 0, 1)
    greys = True  # black, grey and white parts stay apart


class VERTX_OT_reduce_auto(Counted, bpy.types.Operator):
    bl_idname = "vertx_artist.reduce_auto"
    bl_label = "Auto"
    bl_description = "Group the selection's colors; each group takes its color nearest the group's average"
    object_description = ("Group the colors of every selected object; each group takes its color nearest the "
                          "group's average")
    comp = (0, 0, 0)


class VERTX_OT_reduce_apply(Reduce, bpy.types.Operator):
    bl_idname = "vertx_artist.reduce_apply"
    bl_label = "Apply"
    bl_description = "Write the selection's colors as the sliders moved them (separate greys stay as they are)"
    object_description = ("Write the colors of every selected object as the sliders moved them (separate greys stay as "
                          "they are)")
    ends_preview = True

    @classmethod
    def poll(cls, context):
        if not any(context.scene.vertx_reduce.comp()):
            cls.poll_message_set("Move a slider above first")
            return False
        return super().poll(context)

    def plan(self, context, keys, counts):
        return model.flattened(keys, counts, context.scene.vertx_reduce)


class VERTX_OT_reduce_cluster(Reduce, bpy.types.Operator):
    bl_idname = "vertx_artist.reduce_cluster"
    bl_label = "Cluster"
    bl_description = ("Give the selection's colors and greys the colors of their groups, as the rows above say (each "
                      "group's existing color nearest its average)")
    object_description = ("Give the colors and greys of every selected object the colors of their groups, as the rows "
                          "above say (each group's existing color nearest its average)")
    ends_preview = True

    def plan(self, context, keys, counts):
        return model.manual(keys, counts, context.scene.vertx_reduce).new


class VERTX_OT_reduce_preview(bpy.types.Operator):
    bl_idname = "vertx_artist.reduce_preview"
    bl_label = "Preview"
    bl_options = {'REGISTER', 'UNDO'}

    mode: bpy.props.EnumProperty(items=[('APPLY', "Apply", ""), ('CLUSTER', "Cluster", "")], default='CLUSTER',
                                 options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, props):
        return (f"Show on the selected objects what {props.mode.title()} would write, live while the settings change; "
                "the stored colors stay as they are (Object Mode); again: stop")

    @classmethod
    def poll(cls, context):
        if context.mode != 'OBJECT':
            cls.poll_message_set("Object Mode only: the preview cannot tell which faces are selected in Edit Mode")
            return False
        return preview.shown() or usable(cls, context)

    def execute(self, context):
        undo.flush()
        if preview.mode() == self.mode:
            preview.hide()
        elif preview.shown():
            preview.set_mode(self.mode)
        else:
            preview.show(self.mode)
        return {'FINISHED'}


class VERTX_OT_color_space(bpy.types.Operator):
    bl_idname = "vertx_artist.color_space"
    bl_label = "Show Color Space"
    bl_description = ("Show every color in scope in the RGB cube or HSV cylinder, in a hidden \"Color Space\" "
                      "collection (the button next to this one shows it in a viewport; in Edit Mode its points can be "
                      "selected there); again: remove it")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        undo.flush()
        if view.shown():
            view.hide()
        else:
            view.show()
            t = table.get()
            view.follow(t)
            if context.mode == 'EDIT_MESH':
                view.join()
            self.report({'INFO'}, "Color Space added, hidden: the button next to Show Color Space shows it in the "
                                  "viewport it is clicked in")
        undo.store_file()  # (Edit Mode's undo steps store only meshes otherwise)
        return {'FINISHED'}


class VERTX_OT_reduce_select_points(bpy.types.Operator):
    bl_idname = "vertx_artist.reduce_select_points"
    bl_label = "Enable Color Selection"
    bl_description = ("Let Blender's selection tools select the Color Space's points in the viewport that shows it "
                      "(they join this Edit Mode; the meshes' selection stays)")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH' and view.shown() and not view.joined()

    def execute(self, context):
        undo.flush()
        view.join()
        undo.store_file()
        return {'FINISHED'}


class VERTX_OT_color_space_view(bpy.types.Operator):
    bl_idname = "vertx_artist.color_space_view"
    bl_label = "Color Space in This Viewport"
    bl_description = "Let this viewport show the Color Space alone (through its Local Collections); again: show all"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        if not view.shown():
            cls.poll_message_set("Turn on Show Color Space first")
            return False
        return context.area is not None and context.area.type == 'VIEW_3D'

    def execute(self, context):
        view.isolate(context.window, context.area, not view.isolated(context.window, context.area))
        return {'FINISHED'}


classes = (VERTX_OT_reduce_clean_up, VERTX_OT_reduce_flatten, VERTX_OT_reduce_auto, VERTX_OT_reduce_apply,
           VERTX_OT_reduce_cluster, VERTX_OT_reduce_preview, VERTX_OT_color_space, VERTX_OT_color_space_view,
           VERTX_OT_reduce_select_points)
