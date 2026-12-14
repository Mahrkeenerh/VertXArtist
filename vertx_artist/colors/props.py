"""Property groups: the swatch list and the panel settings live on the WindowManager, so nothing derived from the mesh
is ever saved in a .blend; the layer names switched off in the panel live on the Scene (saved per file)."""
import bpy

from . import live


class VertXSwatch(bpy.types.PropertyGroup):
    color: bpy.props.FloatVectorProperty(
        name="Color", description="Recolour every corner of this colour", size=3, subtype='COLOR_GAMMA',
        min=0.0, max=1.0, update=live.on_color)
    src: bpy.props.IntProperty(options={'HIDDEN'})    # packed colour this swatch had at the last refill
    index: bpy.props.IntProperty(options={'HIDDEN'})  # position in the collection


class VertXSettings(bpy.types.PropertyGroup):
    color: bpy.props.FloatVectorProperty(
        name="Color", description="Color that Set Color applies (RGB; alpha is left alone)", size=3,
        subtype='COLOR_GAMMA', min=0.0, max=1.0, default=(1.0, 1.0, 1.0))
    hue_step: bpy.props.IntProperty(name="Hue", description="Degrees per click", default=1, min=1, max=360)
    saturation_step: bpy.props.IntProperty(name="Saturation", description="Percent per click", default=1, min=1, max=100)
    value_step: bpy.props.IntProperty(name="Value", description="Percent per click", default=1, min=1, max=100)
    # The swatch list box's active row: always none (no row highlight, clicks between swatches change nothing).
    no_row: bpy.props.IntProperty(name="Object Colors", get=lambda self: -1, set=lambda self, value: None,
                                  options={'HIDDEN'})


class VertXLayerName(bpy.types.PropertyGroup):
    """A layer name switched off in the panel (the built-in `name`)."""


classes = (VertXSwatch, VertXSettings, VertXLayerName)
