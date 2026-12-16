"""The "Color Layers" panel in Properties > Object Data, above Effects, laid out as v3.5.3's: the layer list (name,
channel tag, view toggle, render toggle; the active row's name renames the layer on this mesh), beside it
add, add from channels, remove and the tag-editing lock, and below it Bake Alpha (an old v3.5.3 "<name>_alpha" layer
only). New since v3.5.3: the view toggle (which replaces Extract Alpha) and the separate one-click add.
A mesh without a usable active layer gets the button that fixes it."""
import bpy

from ..colors import setup
from ..core import attrs, channels
from ..gradients.sync import is_gradient
from ..layers.ops import bake_target


TAG_UNITS = 5  # (4.8 still fits "RGBA" and its arrow at ui scale 1, just: a little room left)


class VERTX_UL_color_layers(bpy.types.UIList):
    """One row per colour attribute of the mesh: name (the active row's is a field: double-click renames), the channel
    tag (a menu while tag editing is on), the view toggle (R, G, B and RGBA layers), the render toggle."""

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        me, cas = data, data.color_attributes
        # The tag and the toggles get a fixed width of TAG_UNITS UI units (the tag menu fits "RGBA" and its arrow),
        # the name the rest (at least 30 %): a too narrow row shrinks every item alike, a split keeps the tag whole.
        unit = 20 * context.preferences.system.ui_scale
        split = layout.split(factor=max(0.3, 1 - TAG_UNITS * unit / max(context.region.width - 4 * unit, 1)))
        if index == cas.active_color_index:
            split.prop(me, "vertx_layer_name", text="", emboss=False, icon='GROUP_VCOL')
        else:
            split.label(text=item.name, icon='GROUP_VCOL')
        row = split.row(align=True)
        if attrs.usable(item):
            tag = channels.get(me, item.name)
            if context.scene.vertx_edit_tags:
                row.context_pointer_set("vertx_layer", item)
                row.menu("VERTX_MT_layer_tag", text=tag)
            else:
                row.label(text=tag)
            if tag in channels.VIEWABLE:
                on = channels.viewing(me, item.name)
                row.operator("vertx_artist.layer_view", text="", emboss=False, depress=on,
                             icon='IMAGE_ZDEPTH' if on else 'IMAGE_RGB').layer = item.name
            else:
                row.label(text="", icon='BLANK1')
        else:
            row.label(text=item.data_type.replace('_', ' ').title())
            row.label(text="", icon='BLANK1')
        render = index == cas.render_color_index
        row.operator("vertx_artist.layer_render", text="", emboss=False,
                     icon='RESTRICT_RENDER_OFF' if render else 'RESTRICT_RENDER_ON').layer = item.name


class VERTX_MT_layer_tag(bpy.types.Menu):
    """The channel tags of a layer row (`context.vertx_layer`), the current one checked."""
    bl_label = "Channels"

    def draw(self, context):
        attr = context.vertx_layer
        now = channels.get(attr.id_data, attr.name)
        for t in channels.TAGS:
            op = self.layout.operator("vertx_artist.layer_tag", text=t, icon='CHECKMARK' if t == now else 'BLANK1')
            op.layer, op.tag = attr.name, t


class VERTX_PT_color_layers(bpy.types.Panel):
    bl_label = "Color Layers"
    bl_idname = "VERTX_PT_color_layers"
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = "data"

    @classmethod
    def poll(cls, context):
        ob = context.active_object
        return ob is not None and ob.type == 'MESH' and ob.library is None and not is_gradient(ob)

    def draw(self, context):
        layout = self.layout
        ob = context.active_object
        me = ob.data
        if setup.case(ob) is not None:
            setup.draw_fix(layout, ob)
        row = layout.row()
        row.template_list("VERTX_UL_color_layers", "", me, "color_attributes", me.color_attributes,
                          "active_color_index")
        side = row.column()
        col = side.column(align=True)
        col.operator("vertx_artist.layer_add", text="", icon='ADD')
        col.operator("vertx_artist.layer_add_channels", text="", icon='NEWFOLDER')
        col.operator("vertx_artist.layer_remove", text="", icon='REMOVE')
        side.separator(factor=0.25)
        side.operator("vertx_artist.toggle_tag_editing", text="", icon='GREASEPENCIL',
                      depress=context.scene.vertx_edit_tags)
        if "None" in me.color_attributes:  # the layer menus use "None" for "no layer"
            row = layout.row()
            row.alert = True
            row.label(text='A layer should not be named "None"', icon='ERROR')
        if bake_target(me) is not None:  # an old v3.5.3 "<name>_alpha" layer
            row = layout.row()
            row.alert = True
            row.operator("vertx_artist.bake_alpha", icon='PASTEDOWN')


classes = (VERTX_UL_color_layers, VERTX_MT_layer_tag, VERTX_PT_color_layers)
