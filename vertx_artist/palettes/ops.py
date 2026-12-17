"""Palette operators, labels and tooltips as v3.5.3. A palette is addressed by its name (local palettes only). The
UNDO operators store the whole file with their step (core/undo.py: in Edit Mode a step stores only the meshes
otherwise)."""
import os
import time

import bpy
from bpy_extras.io_utils import ExportHelper, ImportHelper

from ..colors.ops import VERTX_OT_set_color, apply_color
from ..core import undo
from . import formats, model

FORMATS = (('CCB', ".ccb", ""), ('GPL', ".gpl", ""))
EXT = {f: e for f, e, _ in FORMATS}


class PaletteOp:
    palette: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def target(self):
        """The palette, or None after reporting that it is gone."""
        p = model.get(self.palette)
        if p is None:
            self.report({'WARNING'}, f'No palette "{self.palette}"')
        return p


class VERTX_OT_palette_create(bpy.types.Operator):
    bl_idname = "vertx_artist.create_palette"
    bl_label = "Create Palette"
    bl_description = "Create empty palette"
    bl_options = {'REGISTER', 'UNDO'}

    name: bpy.props.StringProperty(name="Name", description="Name of the added palette", default="New Palette",
                                   options={'SKIP_SAVE'})

    def execute(self, context):
        undo.flush()
        model.new(self.name)
        undo.store_file()
        return {'FINISHED'}


class VERTX_OT_palette_import(PaletteOp, bpy.types.Operator, ImportHelper):
    bl_idname = "vertx_artist.import_palette"
    bl_label = "Import Palette"
    bl_description = "Import a new palette and add it to the bottom"
    bl_options = {'REGISTER', 'UNDO'}

    filter_glob: bpy.props.StringProperty(default="*.ccb;*.colors;*.gpl", options={'HIDDEN'})

    @classmethod
    def description(cls, context, props):
        return "Replace this palette by one from a file" if props.palette else cls.bl_description

    def execute(self, context):
        """`palette` set (a palette's Import button): its colours and name are replaced by the file's, its place
        kept."""
        undo.flush()
        try:
            colors = formats.read(self.filepath)
        except (OSError, UnicodeError, ValueError) as e:
            self.report({'ERROR'}, f"Cannot read {os.path.basename(self.filepath)}: {e}")
            return {'CANCELLED'}
        name = formats.palette_name(self.filepath)
        if self.palette:
            p = self.target()
            if p is None:
                return {'CANCELLED'}
            p.name = name
        else:
            p = model.new(name)
        model.fill(p, colors)
        undo.store_file()
        return {'FINISHED'}


class VERTX_OT_palette_export_menu(PaletteOp, bpy.types.Operator):
    """The Export button's popup with a button per format (no undo step: it changes nothing)."""
    bl_idname = "vertx_artist.export_palettes"
    bl_label = "Export Palette"
    bl_description = "Export this palette to a file"
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        return context.window_manager.invoke_popup(self)

    def execute(self, context):
        return {'FINISHED'}

    def draw(self, context):
        for fmt, ext, _ in FORMATS:
            op = self.layout.operator("vertx_artist.export_palette", text=f"Export as {ext}", icon='EXPORT')
            op.palette, op.format = self.palette, fmt


class VERTX_OT_palette_export(PaletteOp, bpy.types.Operator, ExportHelper):
    bl_idname = "vertx_artist.export_palette"
    bl_label = "Export a Palette"
    bl_description = "Export selected Palette"

    filename_ext = ".ccb"
    filter_glob: bpy.props.StringProperty(default="*.ccb;*.gpl", options={'HIDDEN'})
    format: bpy.props.EnumProperty(name="Format", items=FORMATS, options={'HIDDEN'})

    def invoke(self, context, event):
        """The file browser opens on the palette's name (beside the .blend file); a typed name is kept."""
        p = self.target()
        if p is None:
            return {'CANCELLED'}
        ext = EXT[self.format]
        self.filter_glob = "*" + ext
        self.filepath = os.path.join(os.path.dirname(bpy.data.filepath), formats.file_name(p.name) + ext)
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def check(self, context):
        self.filename_ext = EXT[self.format]  # (ExportHelper.check puts it on the typed name)
        return ExportHelper.check(self, context)

    def execute(self, context):
        p = self.target()
        if p is None:
            return {'CANCELLED'}
        write = formats.write_ccb if self.format == 'CCB' else formats.write_gpl
        try:
            write(self.filepath, p.name, p.vertx.colors)
        except OSError as e:
            self.report({'ERROR'}, f"Cannot write {self.filepath}: {e}")
            return {'CANCELLED'}
        return {'FINISHED'}


class VERTX_OT_palette_remove(PaletteOp, bpy.types.Operator):
    bl_idname = "vertx_artist.remove_palette"
    bl_label = "Remove Palette"
    bl_description = "Remove this palette"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        undo.flush()
        p = self.target()
        if p is None:
            return {'CANCELLED'}
        bpy.data.palettes.remove(p)
        undo.store_file()
        return {'FINISHED'}


class VERTX_OT_palette_rename(PaletteOp, bpy.types.Operator):
    """The palette's name in the panel: text without a box. (Blender opens such text on a double-click only inside a
    list, so the name is a button that counts its clicks; the field is the one F2 shows.)"""
    bl_idname = "vertx_artist.rename_palette"
    bl_label = "Rename Palette"
    bl_description = "Double-click to rename this palette"
    bl_options = {'INTERNAL'}

    clicked = ("", 0.0)  # the last click: palette, time

    def invoke(self, context, event):
        cls = type(self)
        (name, at), now = cls.clicked, time.monotonic()
        cls.clicked = (self.palette, now)
        if name != self.palette or (now - at) * 1000 > context.preferences.inputs.mouse_double_click_time:
            return {'CANCELLED'}
        cls.clicked = ("", 0.0)
        VERTX_PT_palette_name.palette = self.palette
        return bpy.ops.wm.call_panel(name="VERTX_PT_palette_name", keep_open=False)


class VERTX_PT_palette_name(bpy.types.Panel):
    """The rename field, as Blender's F2 (TOPBAR_PT_name)."""
    bl_label = "Rename Palette"
    bl_space_type = 'TOPBAR'  # (a popup only: never drawn in the top bar)
    bl_region_type = 'HEADER'
    bl_options = {'INSTANCED'}
    bl_ui_units_x = 14

    palette = ""

    def draw(self, context):
        p = model.get(self.palette)
        self.layout.label(text="Palette Name")
        if p is not None:
            row = self.layout.row()
            row.activate_init = True
            row.prop(p, "name", text="", icon='COLOR')


class VERTX_OT_palette_move(PaletteOp, bpy.types.Operator):
    bl_idname = "vertx_artist.move_palette"
    bl_label = "Move Palette"
    bl_description = "Move palette one step higher or lower"
    bl_options = {'REGISTER', 'UNDO'}

    direction: bpy.props.IntProperty(options={'HIDDEN'})

    def execute(self, context):
        undo.flush()
        p = self.target()
        if p is None or not model.move(p, self.direction):
            return {'CANCELLED'}
        undo.store_file()
        return {'FINISHED'}


class VERTX_OT_palette_color_add(PaletteOp, bpy.types.Operator):
    bl_idname = "vertx_artist.add_palette_color"
    bl_label = "Add Palette Color"
    bl_description = "Add single palette color into the palette"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        undo.flush()
        p = self.target()
        if p is None:
            return {'CANCELLED'}
        v = p.vertx
        v.colors.add()  # white, "Color": below the active one, and made active
        at = min(v.index + 1, len(v.colors) - 1)
        v.colors.move(len(v.colors) - 1, at)
        v.index = at
        undo.store_file()
        return {'FINISHED'}


class VERTX_OT_palette_color_remove(PaletteOp, bpy.types.Operator):
    bl_idname = "vertx_artist.remove_palette_color"
    bl_label = "Remove Palette Color"
    bl_description = "Remove single palette color from the palette"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        undo.flush()
        p = self.target()
        if p is None or not 0 <= p.vertx.index < len(p.vertx.colors):
            return {'CANCELLED'}
        v = p.vertx
        v.colors.remove(v.index)
        v.index = max(0, min(v.index, len(v.colors) - 1))
        undo.store_file()
        return {'FINISHED'}


class VERTX_OT_palette_color_move(PaletteOp, bpy.types.Operator):
    bl_idname = "vertx_artist.move_palette_color"
    bl_label = "Move Palette Color"
    bl_description = "Move palette color one step higher or lower"
    bl_options = {'REGISTER', 'UNDO'}

    direction: bpy.props.IntProperty(options={'HIDDEN'})

    def execute(self, context):
        undo.flush()
        p = self.target()
        if p is None:
            return {'CANCELLED'}
        v = p.vertx
        i, j = v.index, v.index + self.direction
        if not (0 <= i < len(v.colors) and 0 <= j < len(v.colors)):
            return {'CANCELLED'}
        v.colors.move(i, j)
        v.index = j
        undo.store_file()
        return {'FINISHED'}


class VERTX_OT_palette_apply(PaletteOp, bpy.types.Operator):
    """A palette colour's check mark: Set Color with that colour."""
    bl_idname = "vertx_artist.palette_apply"
    bl_label = "Set Color"
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}  # (needs its palette and colour: no use in the search)

    index: bpy.props.IntProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def description(cls, context, props):
        return VERTX_OT_set_color.description(context, props)

    def execute(self, context):
        undo.flush()
        p = self.target()
        if p is None:
            return {'CANCELLED'}
        if not 0 <= self.index < len(p.vertx.colors):
            self.report({'WARNING'}, f'No color {self.index} in palette "{p.name}"')
            return {'CANCELLED'}
        return apply_color(self, context, tuple(p.vertx.colors[self.index].color))


classes = (VERTX_OT_palette_create, VERTX_OT_palette_import, VERTX_OT_palette_export_menu, VERTX_OT_palette_export,
           VERTX_OT_palette_remove, VERTX_OT_palette_rename, VERTX_PT_palette_name, VERTX_OT_palette_move,
           VERTX_OT_palette_color_add, VERTX_OT_palette_color_remove, VERTX_OT_palette_color_move,
           VERTX_OT_palette_apply)
