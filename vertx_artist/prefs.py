import bpy


def _relocate(self, context):
    from . import ui
    ui.relocate()


class VertXPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    # Names, defaults and limits as in v3.5.3.
    panel_location: bpy.props.EnumProperty(
        name="Panel Location", description="Where to display the VertX Artist panels",
        items=[('TOOLS', "Tools Panel", "Display in the left tools panel"),
               ('NPANEL', "N-Panel", "Display in the right properties panel")],
        default='TOOLS', update=_relocate)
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

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "panel_location")
        layout.prop(self, "object_color_columns")
        layout.prop(self, "selection_tolerance")
        layout.prop(self, "list_threshold")


def get():
    return bpy.context.preferences.addons[__package__].preferences


classes = (VertXPreferences,)
