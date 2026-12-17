import bpy


def _relocate(self, context):
    from . import ui
    ui.relocate()


def _resize(self, context):
    from .gradients import objects
    objects.resize_all()


class VertXPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    # Names, defaults and limits as in v3.5.3.
    panel_location: bpy.props.EnumProperty(
        name="Panel Location", description="Where to display the VertX Artist panels",
        items=[('TOOLS', "Tools Panel", "Display in the left tools panel"),
               ('NPANEL', "N-Panel", "Display in the right properties panel")],
        default='TOOLS', update=_relocate)
    color_grid_columns: bpy.props.IntProperty(
        name="Color Grid Columns", description="Number of columns to use for grid color display (1: a list with names)",
        default=1, min=1, max=100)
    palette_grid_columns: bpy.props.IntProperty(
        name="Palette Columns", description="Number of columns to use for palette grid display",
        default=1, min=1, max=100)
    object_color_columns: bpy.props.IntProperty(
        name="Object Color Columns", description="Number of columns to use for grid object color display",
        default=4, min=2, max=100)
    selection_tolerance: bpy.props.FloatProperty(
        name="Default Selection Tolerance", description="Face select mode: how much of a face can have other colors",
        default=0.0, min=0.0, max=1.0)
    list_threshold: bpy.props.IntProperty(
        name="List Above", description=("Above this many colors, Object Colors scroll in a list box (as tall as the grid "
                                        "of this many colors; drag its handle to resize it)"),
        default=60, min=1, soft_max=1000)
    gradient_path_size: bpy.props.FloatProperty(
        name="Gradient Path Size", description="Thickness of the gradients' tubes (display only)",
        default=1.0, min=0.01, soft_min=0.1, soft_max=5.0, update=_resize)
    gradient_stop_size: bpy.props.FloatProperty(
        name="Gradient Stop Size", description="Size of the gradients' stop markers (display only)",
        default=1.0, min=0.01, soft_min=0.1, soft_max=5.0, update=_resize)
    hide_edit_warning: bpy.props.BoolProperty(
        name="Hide Edit Warning", description="Hide warning about editing layer channels", default=False)
    # Not drawn with the others: the tool region's Reduce Colors box unfolded (its title's triangle), kept across files
    # and sessions.
    reduce_open: bpy.props.BoolProperty(
        name="Reduce Colors", description="Show the Reduce Colors tools", default=False)

    def draw(self, context):
        draw(self.layout, self)


def draw(layout, p):
    """Every preference, in five groups (the add-on preferences and the colour panel's gear show this)."""
    layout.prop(p, "panel_location")
    col = layout.column(align=True)
    col.label(text="Color Palettes")
    col.prop(p, "color_grid_columns")
    col.prop(p, "palette_grid_columns")
    col = layout.column(align=True)
    col.label(text="Object Colors")
    col.prop(p, "object_color_columns")
    col.prop(p, "list_threshold")
    col.prop(p, "selection_tolerance")
    col = layout.column(align=True)
    col.label(text="Color Layers")
    col.prop(p, "hide_edit_warning")
    col = layout.column(align=True)
    col.label(text="Gradients")
    draw_gradients(col, p)


def draw_gradients(layout, p):
    """(the Effects panel's gear shows these alone)"""
    layout.prop(p, "gradient_path_size")
    layout.prop(p, "gradient_stop_size")


def get():
    return bpy.context.preferences.addons[__package__].preferences


classes = (VertXPreferences,)
