"""The 3D View UI, laid out as v3.5.3: a header box (Set Color), the colour palettes (ui/palettes.py), an "HSV Adjust"
box, a "Reduce Colors" box (ui/reduce.py; new) and an "Adjust Object Colors" box. In the left tool region (default)
they are drawn above the tools; in the sidebar ("VertX Artist" tab) each is its own panel. Removed on purpose since
v3.5.3: Checkpoint, Refresh, the pie menu.
The "Color Layers" and "Effects" panels live in Properties > Object Data (ui/layers.py, ui/effects.py).
New since v3.5.3: the "Active Layers" list (only when the meshes in scope use several layer names, or the one they use
is switched off), the scrolling list box for long swatch lists, and Object Mode: the same boxes act on the selected
meshes as wholes (no Active Color row, no Select By Color; the tooltips say so)."""
import math

import bpy

from .. import migrate, prefs
from ..colors import live, setup
from ..colors.ops import VERTX_OT_set_color
from ..core import table
from . import effects, layers, palettes, reduce

LIST_MIN_ROWS = 3  # the list box's handle shrinks it down to this many rows


def tool_mode(context):
    """Edit Mode on a mesh, or Object Mode: the states the colour tools work in."""
    return context.mode in ('EDIT_MESH', 'OBJECT')


def fix_object(context):
    """The active mesh, when the tools work on it (Object Mode: selected, visible, not linked) but cannot use its active
    layer: the header offers the fix."""
    ob = context.active_object
    if (tool_mode(context) and ob is not None and ob.type == 'MESH' and ob.data.session_uid in table.objects()
            and table.layer_of(ob) is None):
        return ob


def draw_header(layout, context):
    """Title with the preferences popover and the Set Color row; the first-run button when the active mesh has no
    usable colour layer; Upgrade v3.5 File while the file holds old data (migrate)."""
    settings = context.window_manager.vertx_settings
    box = layout.box()
    row = box.row()
    row.label(text="VertX Artist", icon='BRUSHES_ALL')
    row.popover("VERTX_PT_preferences", text="", icon='SETTINGS')

    row = box.row(align=True)  # (the colour field and its check mark touch)
    row.prop(settings, "color", text="Set Color")
    col = row.column(align=True)
    col.enabled = VERTX_OT_set_color.poll(context)
    col.operator("vertx_artist.set_color", text="", icon='CHECKMARK').use_static = True

    ob = fix_object(context)
    if ob is not None:
        setup.draw_fix(box, ob)
    if migrate.has_old():  # (shown while the file holds v3.5.3 data, whatever is active)
        row = box.row()
        row.alert = True
        row.operator("vertx_artist.upgrade", icon='FILE_REFRESH')


def draw_skipped(layout, context):
    """The objects whose active layer the tools cannot use, with the fix for each case the header does not already
    offer (it shows the active object's case)."""
    t = table.peek()
    if t is None or not t.skipped:
        return
    row = layout.row()
    row.label(text=f"{len(t.skipped)} skipped, no usable layer", icon='ERROR')
    shown = fix_object(context)  # (the header shows this one's case)
    cases = {setup.case(ob) for ob in table.objects().values()} - {None, shown and setup.case(shown)}
    fix = row.row(align=True)
    fix.alignment = 'RIGHT'
    if 'ADD' in cases:
        fix.operator("vertx_artist.add_color_layer", text="", icon='ADD')
    if 'CONVERT' in cases:
        red = fix.row(align=True)
        red.alert = True
        red.operator("vertx_artist.convert_color_layer", text="", icon='DECORATE_LIBRARY_OVERRIDE')


def draw_hsv(layout, context, title=True):
    """HSV step fields with - / + buttons; the OPTIONS button runs the operator with no change, which opens its redo
    panel for typing exact values. `title`: the title row with that button (the sidebar panel has both in its
    header)."""
    settings = context.window_manager.vertx_settings
    if title:
        row = layout.row()
        row.label(text="HSV Adjust", icon='GROUP_VCOL')
        right = row.row(align=True)
        right.alignment = 'RIGHT'
        hsv_button(right, 'OPTIONS')
    for label, prop, field, unit in (("Hue:", "hue_step", "hue_change", "Degrees"),
                                     ("Saturation:", "saturation_step", "saturation_change", "Percent"),
                                     ("Value:", "value_step", "value_change", "Percent")):
        row = layout.row()
        row.label(text=label)
        row.prop(settings, prop, text=unit)
        ops = row.row(align=True)
        for sign, icon in ((-1, 'REMOVE'), (1, 'ADD')):
            hsv_button(ops, icon, **{field: sign * getattr(settings, prop)})


def hsv_button(layout, icon, **change):
    """An Adjust HSV button; every change not given is set to 0 (operator properties otherwise keep their last
    values)."""
    op = layout.operator("vertx_artist.adjust_hsv", text="", icon=icon)
    for field in ("hue_change", "saturation_change", "value_change"):
        setattr(op, field, change.get(field, 0))


def swatch(layout, sw, select=True):
    """One swatch: its select-by-colour button (Edit Mode: `select`) and its colour field (the picker recolours
    live)."""
    row = layout.row(align=True)
    if select:
        op = row.operator("vertx_artist.select_by_color", text="", icon='RESTRICT_SELECT_OFF')
        op.key = live.key_of(sw)
        op.tolerance = prefs.get().selection_tolerance  # as v3.5.3's panel did
    row.prop(sw, "color", text="", emboss=True)


def swatch_grid(layout, even=False):
    return layout.grid_flow(columns=prefs.get().object_color_columns, row_major=True, even_columns=even,
                            even_rows=False, align=False)


def show_layers():
    t = table.peek()
    return t is not None and t.show_layers()


def draw_layers(layout, title=True):
    """One row per layer name of the meshes in scope (each mesh's own active layer): a toggle, the name and the number
    of meshes using it. A switched-off layer's colours are left out of Adjust Object Colors."""
    t = table.peek()
    if title:
        layout.label(text="Active Layers:", icon='RENDERLAYERS')
    col = layout.column(align=True)
    for name, n in sorted(t.layers.items()):
        row = col.row()
        row.alignment = 'LEFT'  # the toggle as wide as its text, next to its check box
        row.operator("vertx_artist.toggle_layer", text=f"{name} ({n})", emboss=False,
                     icon='CHECKBOX_HLT' if name not in t.hidden else 'CHECKBOX_DEHLT').name = name


class VERTX_UL_swatches(bpy.types.UIList):
    """The swatches of a long list in a scrolling box: each list row draws the next `object_color_columns` swatches
    (template_list has one item per row and no grid type in 5.2), so only the first swatch of each row is a visible
    item; only visible rows are drawn."""
    _rows = {}  # index of a row's first swatch -> indices of the swatches in that row (set by filter_items)

    def filter_items(self, context, data, prop):
        swatches = data.vertx_swatches
        shown = live.shown(swatches)
        cols = prefs.get().object_color_columns
        VERTX_UL_swatches._rows = {shown[k]: shown[k:k + cols] for k in range(0, len(shown), cols)}
        flags = [self.bitflag_item_never_show] * len(swatches)
        for i in VERTX_UL_swatches._rows:
            flags[i] = self.bitflag_filter_item
        return flags, []

    def draw_item(self, context, layout, data, item, icon, active_data, active_prop, index, flt_flag):
        swatches = data.vertx_swatches
        grid = swatch_grid(layout, even=True)  # (a row of its own: its empty cells as wide as its swatches)
        row = self._rows.get(index, ())
        for i in row:
            swatch(grid, swatches[i], context.mode == 'EDIT_MESH')
        for _ in range(prefs.get().object_color_columns - len(row)):  # keep the last row's cells the grid's width
            grid.label(text="")

    def draw_filter(self, context, layout):
        pass  # Blender always draws the filter toggle; swatches have no names to filter or sort, so it opens nothing


def list_rows(swatches):
    """Rows of the scrolling list box when the shown swatches are more than the List Above preference (as tall as the
    grid of that many colours), else None: the plain grid."""
    p = prefs.get()
    if len(live.shown(swatches)) <= p.list_threshold:
        return None
    return math.ceil(p.list_threshold / p.object_color_columns)


def draw_object_colors(layout, context, sidebar=False):
    """The colours of every mesh in scope, each on its own active layer, layers switched off left out: in Edit Mode
    the selection's colour ("Active Color"), and one swatch per colour; a long list scrolls in a box of its own.
    In the tool region: the layer list above it (when needed) and the titled box; the sidebar has a panel for the
    layer list, and the panel's title replaces the box."""
    wm = context.window_manager
    if sidebar:
        box = layout
    else:
        if show_layers():
            draw_layers(layout.box())
        box = layout.box()
        box.label(text="Adjust Object Colors", icon='GROUP_VCOL')
    draw_skipped(box, context)
    edit = context.mode == 'EDIT_MESH'
    if edit:
        split = box.split()
        split.label(text="Active Color:")
        active = live.active_swatch(wm.vertx_swatches)
        if active is not None:
            swatch(split.row(align=True), active)
    box.label(text="Object Colors:", icon='RESTRICT_COLOR_OFF')
    rows = list_rows(wm.vertx_swatches)
    if rows is not None:  # `rows` is the smallest height the handle allows, `maxrows` the default height
        box.template_list("VERTX_UL_swatches", "", wm, "vertx_swatches", wm.vertx_settings, "no_row",
                          rows=min(LIST_MIN_ROWS, rows), maxrows=rows)
        return
    grid = swatch_grid(box)
    for i in live.shown(wm.vertx_swatches):
        swatch(grid, wm.vertx_swatches[i], edit)


def draw_tools(self, context):
    """Prepended to the tool region's panel (VIEW3D_PT_tools_active), as v3.5.3 did; in Edit Mode on a mesh and in
    Object Mode, so the toolbar stays clean elsewhere."""
    if not tool_mode(context):
        return
    layout = self.layout
    draw_header(layout, context)
    palettes.draw_palettes(layout, context)
    usable = table.usable_in(context)
    if usable:
        layout.separator(factor=0.5)
        draw_hsv(layout.box(), context)
    if reduce.shown(context):
        layout.separator(factor=0.5)
        reduce.draw_reduce(layout.box(), context)
    if usable:
        layout.separator(factor=0.5)
        draw_object_colors(layout, context)
    layout.separator(factor=0.25)


class SidebarPanel:
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "VertX Artist"


class VERTX_PT_header(SidebarPanel, bpy.types.Panel):
    """Sidebar: the header box. The box carries the title, so the panel shows no header of its own."""
    bl_label = "VertX Artist"
    bl_idname = "VERTX_PT_header"
    bl_order = 0
    bl_options = {'HIDE_HEADER'}

    @classmethod
    def poll(cls, context):
        return tool_mode(context)

    def draw(self, context):
        draw_header(self.layout, context)


class VERTX_PT_palettes(SidebarPanel, bpy.types.Panel):
    bl_label = "Color Palettes"
    bl_idname = "VERTX_PT_palettes"
    bl_order = 1
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        return tool_mode(context)

    def draw(self, context):
        palettes.draw_palettes(self.layout, context)


class VERTX_PT_hsv(SidebarPanel, bpy.types.Panel):
    bl_label = "HSV Adjust"
    bl_idname = "VERTX_PT_hsv"
    bl_order = 2

    @classmethod
    def poll(cls, context):
        return table.usable_in(context)

    def draw_header_preset(self, context):
        hsv_button(self.layout, 'OPTIONS')

    def draw(self, context):
        draw_hsv(self.layout, context, title=False)


class VERTX_PT_reduce(SidebarPanel, bpy.types.Panel):
    bl_label = "Reduce Colors"
    bl_idname = "VERTX_PT_reduce"
    bl_order = 3

    @classmethod
    def poll(cls, context):
        return tool_mode(context) and reduce.shown(context)

    def draw(self, context):
        reduce.draw_reduce(self.layout, context, title=False)


class VERTX_PT_layers(SidebarPanel, bpy.types.Panel):
    """Sidebar: the layer list, when the meshes in scope use several layer names or the one they use is switched
    off."""
    bl_label = "Active Layers"
    bl_idname = "VERTX_PT_layers"
    bl_order = 4

    @classmethod
    def poll(cls, context):
        return table.usable_in(context) and show_layers()

    def draw(self, context):
        draw_layers(self.layout, title=False)


class VERTX_PT_object_colors(SidebarPanel, bpy.types.Panel):
    bl_label = "Adjust Object Colors"
    bl_idname = "VERTX_PT_object_colors"
    bl_order = 5

    @classmethod
    def poll(cls, context):
        return table.usable_in(context)

    def draw(self, context):
        draw_object_colors(self.layout, context, sidebar=True)


class VERTX_PT_preferences(bpy.types.Panel):
    """The header's gear popover: the add-on preferences, at hand."""
    bl_label = "Preferences"
    bl_idname = "VERTX_PT_preferences"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'WINDOW'
    bl_ui_units_x = 16  # wide enough for "Panel Location" beside its value

    def draw(self, context):
        self.layout.label(text="Preferences")
        prefs.draw(self.layout, prefs.get())


SIDEBAR = (VERTX_PT_header, VERTX_PT_palettes, VERTX_PT_hsv, VERTX_PT_reduce, VERTX_PT_layers, VERTX_PT_object_colors)


ALWAYS = (VERTX_PT_preferences, VERTX_UL_swatches, palettes.VERTX_UL_palette) + layers.classes + effects.classes


def relocate():
    """Follow the Panel Location preference (live): the tool region's draw function, or the sidebar panels."""
    tools = bpy.types.VIEW3D_PT_tools_active
    tools.remove(draw_tools)  # no-op when absent
    for cls in SIDEBAR:
        if cls.is_registered:
            bpy.utils.unregister_class(cls)
    if prefs.get().panel_location == 'TOOLS':
        tools.prepend(draw_tools)
    else:
        for cls in SIDEBAR:
            bpy.utils.register_class(cls)
    table.redraw()


def register():
    """The popover, the list types, the Color Layers and Effects panels (in this order: Properties shows them so)
    always; the colour UI where the preference puts it."""
    for cls in ALWAYS:
        bpy.utils.register_class(cls)
    relocate()


def unregister():
    bpy.types.VIEW3D_PT_tools_active.remove(draw_tools)
    for cls in SIDEBAR + ALWAYS:
        if cls.is_registered:
            bpy.utils.unregister_class(cls)
