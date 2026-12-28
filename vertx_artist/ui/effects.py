"""The "Effects" panel in Properties > Object Data, laid out as v3.5.3's Color Transformations: the switch for the
whole stack in the header (and a gear for how gradients are drawn), the base layer, the effect list with its add /
remove / move column (Copy Effects and Remove Effects at its foot), Bake (stack/bake.py), and the settings of the
active effect below, with its mask row.
A mesh without a stack gets the button that creates one
(and Copy Effects beside it), or first the button that gives it a usable colour layer; a mesh whose collection's stack
it does not run, the button that adds it; a gradient in no stack (pasted) the button that adds it."""
import bpy

from .. import prefs
from ..colors import setup
from ..core import table
from ..gradients.path import PINNED
from ..gradients.sync import is_gradient
from ..stack import masks, members
from ..stack.model import ICONS, KINDS
from ..stack.ops import MASK_MODES


NAME_SHARE = 0.4  # an effect row: the name's share of it
TARGET_UNITS = 2.9  # and the width of its Target field, in UI units ("Alpha" and its arrow fit)


class VERTX_UL_effects(bpy.types.UIList):
    """One row per effect, top = applied first: eye, name (double-click renames; a gradient's is its object's name, see
    stack/model.py), target, blend mode, strength."""

    base_tag = None  # the base layer's tag, read once per panel draw (finding it walks the stack's meshes)

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        e = item
        split = layout.split(factor=NAME_SHARE)  # the name keeps its share of the row in a narrow editor
        row = split.row(align=True)
        row.operator("vertx_artist.effect_eye", text="", emboss=False,
                     icon='HIDE_OFF' if e.visible else 'HIDE_ON').index = index
        if e.gone():
            row.label(text="(gradient deleted)", icon='ERROR')
        else:
            row.prop(e, "name", text="", emboss=False, icon=ICONS[e.kind])
        # A too narrow row shrinks all its fields alike; a split keeps the Target readable (at most 40 % of the space),
        # and the blend mode and the strength share the rest.
        unit = 20 * context.preferences.system.ui_scale
        width = (1 - NAME_SHARE) * max(context.region.width - 4 * unit, unit)
        right = split.split(factor=min(0.4, TARGET_UNITS * unit / width), align=True)
        right.active = e.visible
        sub = right.row(align=True)
        sub.alert = unused_target(e.id_data, e, self.base_tag) is not None  # (the settings box says why)
        sub.prop(e, "target", text="")
        rest = right.row(align=True)
        rest.prop(e, "blend", text="")
        rest.prop(e, "strength", text="", slider=True)


class VERTX_MT_effect_add(bpy.types.Menu):
    bl_label = "Add Effect"

    def draw(self, context):
        for kind, label, _, icon, _ in KINDS:
            self.layout.operator("vertx_artist.effect_add", text=label, icon=icon).kind = kind


class VERTX_PT_gradient_display(bpy.types.Panel):
    """The Effects header's gear popover: how gradients are drawn."""
    bl_label = "Gradient Display"
    bl_idname = "VERTX_PT_gradient_display"
    bl_space_type = 'VIEW_3D'  # (as the colour panel's popover: a type that is never drawn on its own)
    bl_region_type = 'WINDOW'
    bl_ui_units_x = 12

    def draw(self, context):
        self.layout.label(text="Gradient Display")
        prefs.draw_gradients(self.layout, prefs.get())


def draw_gradient(layout, ob):
    """A gradient's settings: the error line, path and Soften, the stop list (colour, percent, add / remove), pin and
    reverse."""
    g = ob.vertx_gradient
    layout.context_pointer_set("vx_gradient", ob)
    if g.error:
        col = layout.column(align=True)
        col.alert = True
        col.label(text="Gradient not applied: " + g.error, icon='ERROR')
    row = layout.row()
    row.prop(g, "path", text="")
    row.prop(g, "soften")
    col = layout.column(align=True)
    n_pins = sum(s.kind == PINNED for s in g.stops)
    k = -1
    for i, s in enumerate(g.stops):
        row = col.row(align=True)
        end = False
        if s.kind == PINNED:
            k += 1
            end = k in (0, n_pins - 1)
            row.label(text="Start" if k == 0 else "End" if k == n_pins - 1 else f"Point {k + 1}", icon='PINNED')
        else:
            row.prop(s, "percent", text="", slider=True)
        row.prop(s, "color", text="")
        sub = row.row(align=True)
        sub.enabled = i + 1 < len(g.stops)
        sub.operator("vertx_artist.stop_add", text="", icon='ADD').index = i
        sub = row.row(align=True)
        sub.enabled = not end
        sub.operator("vertx_artist.stop_remove", text="", icon='X').index = i
    row = layout.row(align=True)
    sub = row.row(align=True)
    sub.enabled = ob.data.is_editmode
    sub.operator("vertx_artist.stop_pin", icon='PINNED')
    row.operator("vertx_artist.stop_reverse", text="", icon='ARROW_LEFTRIGHT')


def draw_mask(layout, context, ng, e):
    """Where the effect applies: the mask layer field (read by its tag: alpha, or the tag's first channel), an error line when no mesh has that layer,
    a warning when it holds its mask in RGB instead (with the fix, unless the stack uses the layer's colours); on the
    same row the buttons that set it from the selection (Edit Mode on the stack's meshes, so not shown while a
    gradient's path is edited) and Clear."""
    row = layout.row()
    row.prop(e, "mask", text="Mask", icon='MOD_MASK')
    buttons = row.row(align=True)
    sub = buttons.row(align=True)
    sub.enabled = context.mode == 'EDIT_MESH'
    for mode, _, _, icon in MASK_MODES[:3] if not is_gradient(context.active_object) else ():
        sub.operator("vertx_artist.effect_mask", text="", icon=icon).mode = mode
    sub = buttons.row(align=True)
    sub.enabled = bool(e.mask)
    sub.operator("vertx_artist.effect_mask", text="", icon=MASK_MODES[3][3]).mode = 'CLEAR'
    col = layout.column(align=True)
    col.alert = True
    if e.mask and e.mask not in members.layer_names(ng):
        col.label(text=f'No mesh has the layer "{e.mask}": the effect applies nowhere', icon='ERROR')
    elif e.mask and masks.in_rgb(ng, e.mask):
        col.label(text="Mask painted in color, not alpha", icon='ERROR')
        if masks.in_use(ng, e.mask, as_mask=False):
            col.label(text="Its colors are in use: no Convert")  # (the base, or a Color Layer's)
        else:
            col.operator("vertx_artist.mask_to_alpha")


def unused_target(ng, e, tag=None):
    """The base layer's tag (`tag`, when the caller has read it) when it holds none of the channels the effect's
    target writes, else None."""
    tag = tag or masks.tag(ng, ng.vertx_stack.base)
    return tag if not set(tag) & set('A' if e.target == 'ALPHA' else e.target) else None


def draw_settings(layout, context, ng, e):
    box = layout.box()
    tag = unused_target(ng, e)
    if tag is not None:
        row = box.row()
        row.alert = True
        name = "Alpha" if e.target == 'ALPHA' else e.target
        row.label(text=f'Base is "{tag}": {name} not used', icon='ERROR')
    if e.kind == 'LAYER':
        box.prop(e, "source", text="Layer")
    elif e.kind == 'SOLID':
        box.row().prop(e, "color")
    elif not e.gone():
        draw_gradient(box, e.gradient)
    else:
        box.label(text="Its gradient object was deleted (Ctrl+Z brings it back)", icon='ERROR')
    draw_mask(box, context, ng, e)


def draw_base_warning(layout, ob, base):
    """The effects are written to the base layer: a mesh without it gets none, and a mesh showing another layer
    (its active one) does not show them."""
    shown = ob.data.color_attributes.active_color_name
    if base not in ob.data.color_attributes:
        row = layout.row()
        row.alert = True
        row.label(text=f'No layer "{base}" on this mesh' if base else "No base layer picked", icon='ERROR')
    elif shown != base:
        row = layout.row()
        row.alert = True
        row.label(text=f'Viewing "{shown}": effects not shown' if shown else "No active layer: effects not shown", icon='ERROR')
        row.operator("vertx_artist.base_show", text="Show Base")


class VERTX_PT_effects(bpy.types.Panel):
    bl_label = "Effects"
    bl_idname = "VERTX_PT_effects"
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = "data"

    @classmethod
    def poll(cls, context):
        ob = context.active_object
        return ob is not None and ob.type == 'MESH' and ob.library is None

    def draw_header(self, context):
        ng = members.stack_of(context.active_object)
        if ng is not None:
            self.layout.prop(ng.vertx_stack, "enabled", text="")

    def draw_header_preset(self, context):
        self.layout.emboss = 'NONE'
        self.layout.popover("VERTX_PT_gradient_display", text="", icon='SETTINGS')

    def draw(self, context):
        layout = self.layout
        ob = context.active_object
        ng = members.stack_of(ob)
        home = members.homes(context.scene).get(ob)
        name = home and members.collections_of(home)[0].name
        if ng is None and is_gradient(ob):
            layout.label(text="A pasted copy, in no stack", icon='INFO')
            if home is not None:
                layout.operator("vertx_artist.gradient_join", text=f'Add This Gradient to the Effects of "{name}"',
                              icon='ADD')
            return
        if home not in (None, ng) and not is_gradient(ob):  # moved or linked here, or its modifier was removed
            layout.operator("vertx_artist.stack_create", text=f'Apply the Effects of "{name}" to This Mesh', icon='ADD')
        if ng is None:
            if home is None and table.layer_of(ob) is None:  # a new stack needs a base layer: fix that first
                setup.draw_fix(layout, ob)
            elif home is None:
                text = f'Create Effects on "{members.home_collection(ob, context.scene).name}"'
                row = layout.row(align=True)
                row.operator("vertx_artist.stack_create", text=text, icon='ADD')
                row.operator("vertx_artist.stack_copy", text="", icon='COPYDOWN')
            return
        st = ng.vertx_stack
        layout = self.layout.column()
        layout.active = st.enabled
        layout.prop(st, "base", text="Base Layer")
        if not is_gradient(ob):
            draw_base_warning(layout, ob, st.base)
        row = layout.row()
        VERTX_UL_effects.base_tag = masks.tag(ng, st.base)
        row.template_list("VERTX_UL_effects", "", st, "effects", st, "active_index", rows=6)  # as tall as the buttons
        side = row.column()
        col = side.column(align=True)
        col.menu("VERTX_MT_effect_add", text="", icon='ADD')
        col.operator("vertx_artist.effect_remove", text="", icon='REMOVE')
        side.separator(factor=0.25)
        col = side.column(align=True)
        sub = col.row(align=True)
        sub.enabled = st.active_index > 0
        sub.operator("vertx_artist.effect_move", text="", icon='TRIA_UP').direction = 'UP'
        sub = col.row(align=True)
        sub.enabled = st.active_index < len(st.effects) - 1
        sub.operator("vertx_artist.effect_move", text="", icon='TRIA_DOWN').direction = 'DOWN'
        side.separator(factor=1.5)
        col = side.column(align=True)
        col.operator("vertx_artist.stack_copy", text="", icon='COPYDOWN')
        col.operator("vertx_artist.stack_remove", text="", icon='TRASH')
        self.layout.operator("vertx_artist.stack_bake", text="Bake", icon='CHECKMARK')  # (works while switched off too)
        layout = self.layout.column()
        layout.active = st.enabled
        e = st.active()
        if e is not None:
            draw_settings(layout, context, ng, e)


classes = (VERTX_UL_effects, VERTX_MT_effect_add, VERTX_PT_gradient_display, VERTX_PT_effects)
