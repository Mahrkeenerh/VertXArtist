"""The Manual settings of Reduce Colors, on the Scene: saved with the file, as the Color Space and the Preview they
shape are. A change is one undo step (Blender records Scene settings in Object Mode; in Edit Mode through
core/undo.py)."""
from math import pi

import bpy

from ..core import undo


def _changed(self, context):
    from . import preview, view
    view.refresh()
    preview.refresh()
    undo.edited("Reduce Colors")


def _shown(self, context):
    from . import view
    view.refresh()
    undo.edited("Reduce Colors")


def _slider(name):
    return bpy.props.IntProperty(
        name=name, subtype='PERCENTAGE', min=0, max=100, update=_changed,
        description=f"How far the colors (not the greys) move together along {name.lower()}, towards the midpoint "
                    f"beside it (100 %: all the way)")


def _mid(name, default, low, high):
    return bpy.props.IntProperty(
        name="Midpoint", subtype='PERCENTAGE', min=0, max=100, default=default, update=_changed,
        description=f"The {name} the colors move towards ({low} at 0 %, {high} at 100 %)")


def _get_hue(self):
    from . import model
    return self.hue_set if self.hue_set >= 0 else model.auto_hue() * 2 * pi


def _set_hue(self, value):
    self.hue_set = value


def _count(name, default):
    return bpy.props.IntProperty(name=name, default=default, min=1, soft_max=64, update=_changed,
                                 description=f"Number of {name.lower()} Cluster leaves")


class VertXReduce(bpy.types.PropertyGroup):
    space: bpy.props.EnumProperty(
        name="Space", update=_changed, default='HSV',
        items=[('RGB', "RGB", "Group in the RGB cube"),
               ('HSV', "HSV", "Group in the HSV cylinder (hue around, saturation outwards, value upwards)")])
    red: _slider("Red")
    green: _slider("Green")
    blue: _slider("Blue")
    hue: _slider("Hue")
    saturation: _slider("Saturation")
    value: _slider("Value")
    red_mid: _mid("red", 50, "none", "full")
    green_mid: _mid("green", 50, "none", "full")
    blue_mid: _mid("blue", 50, "none", "full")
    hue_mid: bpy.props.FloatProperty(
        name="Midpoint", subtype='ANGLE', soft_min=0, soft_max=2 * pi, min=-1, max=2 * pi, default=-1, precision=0,
        get=_get_hue, set=_set_hue, update=_changed,
        description="The hue the colors move towards (red 0, green 120, blue 240 degrees). The most used hue until you "
                    "set one; Reset to Default Value goes back to it")
    hue_set: bpy.props.FloatProperty(default=-1, options={'HIDDEN'})  # the hue set; below 0: none, the most used one
    saturation_mid: _mid("saturation", 0, "grey", "full")
    value_mid: _mid("value", 50, "black", "full brightness")
    separate_greys: bpy.props.BoolProperty(
        name="Separate Greys", default=True, update=_changed,
        description="Keep black, grey and white apart from the colors: the sliders and Apply leave them where they are, "
                    "and Cluster groups them on their own (off: they are treated like every other color)")
    grey_limit: bpy.props.IntProperty(
        name="Limit", subtype='PERCENTAGE', min=0, max=50, default=15, update=_changed,
        description="Colors with at most this saturation count as greys (0 %: only pure greys)")
    colors: bpy.props.BoolProperty(name="Colors", default=True, update=_changed,
                                   description="Cluster groups the colors (off: Cluster leaves them as they are)")
    color_auto: bpy.props.BoolProperty(name="Auto", default=True, update=_changed,
                                       description="Find the number of colors from the colors themselves")
    color_count: _count("Colors", 8)
    greys: bpy.props.BoolProperty(name="Greys", default=True, update=_changed,
                                  description="Cluster groups the greys (off: Cluster leaves them as they are)")
    grey_auto: bpy.props.BoolProperty(name="Auto", default=True, update=_changed,
                                      description="Find the number of greys from the greys themselves")
    grey_count: _count("Greys", 4)
    show_groups: bpy.props.BoolProperty(
        name="Show Groups", default=True, update=_shown,
        description="Show in the Color Space the color each group gets (a mark at its dot, lines to it)")

    def axes(self):
        """Names of the three sliders of the current space."""
        return ("red", "green", "blue") if self.space == 'RGB' else ("hue", "saturation", "value")

    def comp(self):
        """The current space's three compressions, 0-1."""
        return tuple(getattr(self, a) / 100 for a in self.axes())

    def targets(self):
        """The current space's three midpoints, 0-1 (hue: None for the most used one)."""
        if self.space == 'RGB':
            return self.red_mid / 100, self.green_mid / 100, self.blue_mid / 100
        return (self.hue_set / (2 * pi) if self.hue_set >= 0 else None, self.saturation_mid / 100,
                self.value_mid / 100)

    def limit(self):
        """The highest saturation of a grey, 0-1; -1 (no color is one) with Separate Greys off."""
        return self.grey_limit / 100 if self.separate_greys else -1.0

    def sets(self):
        """(on, number of groups or None for automatic) of the colors and of the greys."""
        return ((self.colors, None if self.color_auto else self.color_count),
                (self.greys, None if self.grey_auto else self.grey_count))

    def key(self):
        """Everything the grouping depends on."""
        return (self.space, self.comp(), self.targets(), self.limit(), self.sets())


classes = (VertXReduce,)
