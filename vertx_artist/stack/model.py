"""The effect stack: a property group on its geometry-nodes group, so it travels with the group through renames, append
and paste. A collection points at its stack (`Collection.vertx_stack`); a mesh is a member through its VertX modifier
(stack/members.py).

The nodes are generated from this model (stack/build.py): a setting with a node of its own writes that one value; any
other change (an effect added, removed, moved, shown or hidden) is made by an operator that rebuilds the group, and so
do the Target and Mask settings (and a Color Layer's layer with target Alpha) from their updates. A
setting changed in Edit Mode, or a layer picked in a search field, gets its own undo step (core/undo.py `edited`).
"""
import bpy

from ..core import undo
from ..gradients.sync import is_gradient
from . import build, members

KINDS = (('LAYER', "Color Layer", "Blend another color layer of the mesh over the base", 'GROUP_VCOL', 0),
         ('SOLID', "Solid Color", "Blend one color over the base", 'COLOR', 1),
         ('GRADIENT', "Gradient", "Blend a gradient along a path you edit in the viewport", 'NODE_TEXTURE', 2))
ICONS = {k[0]: k[3] for k in KINDS}
TARGETS = (('RGB', "RGB", "The blend changes the base's color", 0),
           ('R', "R", "The blend changes the base's red alone", 1),
           ('G', "G", "The blend changes the base's green alone", 2),
           ('B', "B", "The blend changes the base's blue alone", 3),
           ('RG', "RG", "The blend changes the base's red and green alone", 4),
           ('RB', "RB", "The blend changes the base's red and blue alone", 5),
           ('GB', "GB", "The blend changes the base's green and blue alone", 6),
           ('ALPHA', "Alpha", "The blend changes the base's alpha alone, by the brightest channel of the color (a "
                              "Color Layer: its channel by its tag, as a mask)", 7))


def _layers(self, context, text):
    """Search list of the layer fields: the colour layers of the stack's meshes that effects can use."""
    return members.layer_names(self.id_data)


def _value(attr):
    def update(self, context):
        build.set_value(self, attr)
        undo.edited(self.bl_rna.properties[attr].name)
    return update


def _default_name(self):
    return "Solid Color" if self.kind == 'SOLID' else self.source or "(no layer)"


def _get_name(self):
    """A gradient's name is its object's; another effect's the one the user typed, else its default (a Color Layer's
    follows its layer)."""
    if self.kind == 'GRADIENT':
        return self.gradient.name if self.gradient else ""
    return self.typed or _default_name(self)


def _set_name(self, value):
    if self.kind == 'GRADIENT':
        self.gradient.name = value
    else:
        self.typed = "" if value == _default_name(self) else value  # (the default confirmed: still the default)


def _name(self, context):
    undo.edited("Effect Name")


def _source(self, context):
    """A Color Layer's layer: one value, unless the effect targets Alpha (the channel it reads depends on the layer's
    tag)."""
    if self.target == 'ALPHA':
        build.rebuild(self.id_data)
    else:
        build.set_value(self, "source")
    undo.edited("Layer", search=True)


def _target(self, context):
    build.rebuild(self.id_data)
    undo.edited("Target")


def _mask(self, context):
    """A mask layer picked by hand (not one the add-on made for this effect; code sets a mask with masks.set_mask)."""
    self.mask_made = False
    build.rebuild(self.id_data)
    undo.edited("Mask", search=True)


def _base(self, context):
    build.set_base(self)
    undo.edited("Base Layer", search=True)


def _enabled(self, context):
    build.set_enabled(self)
    undo.edited("Effects")


class VertXEffect(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty(name="Name", get=_get_name, set=_set_name, update=_name)
    typed: bpy.props.StringProperty(options={'HIDDEN'})  # the name the user gave it ("": the default)
    kind: bpy.props.EnumProperty(items=KINDS, name="Kind")
    source: bpy.props.StringProperty(name="Layer", description="Color layer blended over the base",
                                     update=_source, search=_layers, search_options={'SORT'})
    color: bpy.props.FloatVectorProperty(name="Color", subtype='COLOR_GAMMA', size=3, min=0.0, max=1.0,
                                         default=(1.0, 1.0, 1.0), update=_value("color"))
    gradient: bpy.props.PointerProperty(type=bpy.types.Object, name="Gradient")
    blend: bpy.props.EnumProperty(
        name="Blend", update=_value("blend"),
        items=[(i.identifier, i.name, i.description)
               for i in bpy.types.ShaderNodeMix.bl_rna.properties["blend_type"].enum_items])
    strength: bpy.props.FloatProperty(name="Strength", min=0.0, max=1.0, default=1.0, subtype='FACTOR',
                                      update=_value("strength"))
    target: bpy.props.EnumProperty(name="Target", items=TARGETS, update=_target,
                                   description="The channels of the base the effect changes")
    visible: bpy.props.BoolProperty(name="Visible", default=True)  # the eye operator rebuilds
    # Where the effect applies: the channel of this colour layer its tag says (empty: everywhere; a mesh without it: nowhere); see
    # stack/masks.py, also for `mask_made` (the selection buttons made the layer for it).
    mask: bpy.props.StringProperty(name="Mask", update=_mask, search=_layers, search_options={'SORT'},
                                   description="Color layer whose alpha (red for an RGB or R layer; green, blue for "
                                               "a G, B layer) says where the effect applies (empty: everywhere)")
    mask_made: bpy.props.BoolProperty(options={'HIDDEN'})

    def gone(self):
        """A gradient effect whose object was deleted (X in the viewport only takes it out of its collections while
        the effect points at it; Ctrl+Z puts it back)."""
        return self.kind == 'GRADIENT' and not (is_gradient(self.gradient) and self.gradient.users_collection)


class VertXStack(bpy.types.PropertyGroup):
    is_stack: bpy.props.BoolProperty(options={'HIDDEN'})
    base: bpy.props.StringProperty(name="Base Layer", update=_base,
                                   description="Color layer the effects are blended onto (and shown on)",
                                   search=_layers, search_options={'SORT'})
    enabled: bpy.props.BoolProperty(name="Effects", default=True, update=_enabled,
                                    description="Show the effects (off: the meshes show their base layer as stored)")
    active_index: bpy.props.IntProperty(name="Active Effect")
    effects: bpy.props.CollectionProperty(type=VertXEffect)
    live: bpy.props.BoolProperty(options={'HIDDEN'})  # the stack showed some effect at the last change (Edit Mode display)

    def active(self):
        return self.effects[self.active_index] if 0 <= self.active_index < len(self.effects) else None


def _is_stack(self, ng):
    return ng.vertx_stack.is_stack


classes = (VertXEffect, VertXStack)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.NodeTree.vertx_stack = bpy.props.PointerProperty(type=VertXStack)
    bpy.types.Collection.vertx_stack = bpy.props.PointerProperty(type=bpy.types.NodeTree, poll=_is_stack)


def unregister():
    del bpy.types.Collection.vertx_stack
    del bpy.types.NodeTree.vertx_stack
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
