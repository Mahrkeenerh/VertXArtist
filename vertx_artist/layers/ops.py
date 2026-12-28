"""Color Layers operators: add (one click, or from channels of other layers: v3.5.3's dialog), remove, render layer,
channel tag, view toggle, the tag-editing lock and Bake Alpha. Any mode; all UNDO operators storing the
whole file with their step (core/undo.py: tags live on the meshes, outside Edit Mode's undo).

Layer values are display bytes, alpha included, so a channel moves between layers as it is: v3.5.3's per-channel gamma
"Correction" of the Add Layer dialog is gone.
"""
import bpy
import numpy as np

from .. import prefs
from ..core import attrs, channels, table, undo
from ..gradients.sync import is_gradient
from ..stack import build, members
from . import model, views

SOURCES = {c: tuple(t for t in channels.TAGS if c in t) for c in "RGBA"}  # tags that hold each channel
OUTSIDE = (0, 0, 0, 255)  # channels a new layer's tag leaves out (v3.5.3's flat defaults)
_items = {}  # dynamic enum items of the channel sources, kept alive (Blender needs the strings)


def mesh_ob(context):
    """The active object if it is a mesh of ours to edit (not a gradient, neither it nor its mesh linked), else
    None."""
    ob = context.active_object
    return ob if (ob is not None and ob.type == 'MESH' and ob.library is None and ob.data.library is None
                  and not is_gradient(ob)) else None


def targets(context):
    """One object per mesh of the selected objects and the active one (as v3.5.3's Bake Alpha)."""
    obs = [o for o in (*context.selected_objects, context.active_object) if o is not None]
    return list({o.data: o for o in obs if o.type == 'MESH' and o.library is None and o.data.library is None
                 and not is_gradient(o)}.values())


def new_layer(ob, name, rgba, tag='RGBA'):
    """A new byte colour layer on face corners (name made unique by Blender) holding `rgba`, made the active one."""
    me = ob.data
    name = me.color_attributes.new(name, 'BYTE_COLOR', 'CORNER').name
    attrs.write_all(ob, name, rgba)
    me.color_attributes.active_color_name = name
    me.update_tag()  # (a name set from Python sends no depsgraph update: the viewport would not follow)
    if tag != 'RGBA':
        channels.put(me, name, tag=tag)
    views.update(me)
    return name


def done():
    table.mark_dirty(invalidate=True)
    undo.store_file()
    return {'FINISHED'}


class VERTX_OT_layer_add(bpy.types.Operator):
    bl_idname = "vertx_artist.layer_add"
    bl_label = "Add Layer"
    bl_description = ("Add a color layer (Byte Color on face corners; white, its color in the redo panel) and make it "
                      "active")
    bl_options = {'REGISTER', 'UNDO'}

    color: bpy.props.FloatVectorProperty(name="Color", size=4, subtype='COLOR_GAMMA', min=0.0, max=1.0,
                                         default=(1.0, 1.0, 1.0, 1.0), options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return mesh_ob(context) is not None

    def execute(self, context):
        undo.flush()
        new_layer(mesh_ob(context), "Color", attrs.to_u8(self.color))
        return done()


def _sources(ch):
    """Items of a channel's source field: none (a flat value), or a layer of the active mesh holding that channel."""
    def items(self, context):
        ob = mesh_ob(context)
        me = ob.data if ob else None
        _items[ch] = [('None', "None", "A flat value")] + [
            (a.name, a.name, "") for a in (me.color_attributes if me else ())
            if attrs.usable(a) and channels.get(me, a.name) in SOURCES[ch]]
        return _items[ch]
    return items


class VERTX_OT_layer_add_channels(bpy.types.Operator):
    bl_idname = "vertx_artist.layer_add_channels"
    bl_label = "Add Layer from Channels"
    bl_description = "Add a layer with a channel tag, each channel taken from another layer or a flat value"
    bl_options = {'REGISTER', 'UNDO'}

    layer_name: bpy.props.StringProperty(name="Layer Name", default="Color", options={'SKIP_SAVE'})
    channels: bpy.props.EnumProperty(name="Channels", items=[(t, t, "") for t in channels.TAGS],
                                     options={'SKIP_SAVE'})
    r_channel: bpy.props.EnumProperty(name="R Channel", items=_sources('R'), options={'SKIP_SAVE'})
    g_channel: bpy.props.EnumProperty(name="G Channel", items=_sources('G'), options={'SKIP_SAVE'})
    b_channel: bpy.props.EnumProperty(name="B Channel", items=_sources('B'), options={'SKIP_SAVE'})
    a_channel: bpy.props.EnumProperty(name="A Channel", items=_sources('A'), options={'SKIP_SAVE'})
    r_channel_value: bpy.props.FloatProperty(name="R Value", min=0.0, max=1.0, default=1.0, options={'SKIP_SAVE'})
    g_channel_value: bpy.props.FloatProperty(name="G Value", min=0.0, max=1.0, default=1.0, options={'SKIP_SAVE'})
    b_channel_value: bpy.props.FloatProperty(name="B Value", min=0.0, max=1.0, default=1.0, options={'SKIP_SAVE'})
    a_channel_value: bpy.props.FloatProperty(name="A Value", min=0.0, max=1.0, default=1.0, options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return mesh_ob(context) is not None

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=400)

    def draw(self, context):
        layout = self.layout
        layout.row(heading="Layer Name").prop(self, "layer_name", text="")
        layout.row(heading="Channels").prop(self, "channels", text="")
        layout.separator(factor=0.5)
        row = layout.row()
        row.label(text="")
        row.label(text="Color Layer")
        row.label(text="Flat Value")
        for ch in "RGBA":
            if ch in self.channels:
                c = ch.lower()
                row = layout.row(heading=f"{ch} channel")
                row.prop(self, f"{c}_channel", text="")
                sub = row.row()
                sub.enabled = getattr(self, f"{c}_channel") == 'None'
                sub.prop(self, f"{c}_channel_value", text="")

    def execute(self, context):
        undo.flush()
        ob = mesh_ob(context)
        with attrs.snapshot(ob) as me:
            rgba = np.tile(np.array(OUTSIDE, np.uint8), (len(me.loops), 1))
        for i, ch in enumerate("RGBA"):
            if ch not in self.channels:
                continue
            src = getattr(self, f"{ch.lower()}_channel")
            if src in ob.data.color_attributes:
                rgba[:, i] = attrs.read_all(ob, src)[:, i]
            else:
                rgba[:, i] = attrs.to_u8(getattr(self, f"{ch.lower()}_channel_value"))
        new_layer(ob, self.layer_name or "Color", rgba, self.channels)
        return done()


class VERTX_OT_layer_remove(bpy.types.Operator):
    bl_idname = "vertx_artist.layer_remove"
    bl_label = "Remove Layer"
    bl_description = "Remove the active color layer"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        ob = mesh_ob(context)
        return ob is not None and ob.data.color_attributes.active_color is not None

    def execute(self, context):
        undo.flush()
        me = mesh_ob(context).data
        bpy.ops.geometry.color_attribute_remove()  # (Blender's own: it picks the next active and render layers)
        me.update_tag()  # (in Edit Mode Blender's own leaves the viewport on the removed layer)
        channels.prune(me)
        views.update(me)
        return done()


class VERTX_OT_layer_render(bpy.types.Operator):
    bl_idname = "vertx_artist.layer_render"
    bl_label = "Render Color Layer"
    bl_description = "Set the color layer used for rendering"
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    layer: bpy.props.StringProperty(options={'HIDDEN'})

    @classmethod
    def poll(cls, context):
        return mesh_ob(context) is not None

    def execute(self, context):
        undo.flush()
        cas = mesh_ob(context).data.color_attributes
        cas.render_color_index = cas.find(self.layer)
        return done()


def _channel_users(name):
    """Rebuild every stack with an effect that reads one channel of the layer `name` by its tag: masked by it, or a
    Color Layer effect with target Alpha taking it as its source."""
    for ng in members.stacks():
        if any(e.mask == name or e.kind == 'LAYER' and e.target == 'ALPHA' and e.source == name
               for e in ng.vertx_stack.effects):
            build.rebuild(ng)


class VERTX_OT_layer_tag(bpy.types.Operator):
    bl_idname = "vertx_artist.layer_tag"
    bl_label = "Channel Tag"
    bl_description = ("Which channels of the layer hold its data: what Set Color, HSV Adjust and the swatches edit, "
                      "and which channel an effect mask or an Alpha target reads (on every mesh of the collection's "
                      "Effects)")
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    layer: bpy.props.StringProperty(options={'HIDDEN'})
    tag: bpy.props.EnumProperty(name="Channels", items=[(t, t, "") for t in channels.TAGS])

    @classmethod
    def poll(cls, context):
        return mesh_ob(context) is not None

    def execute(self, context):
        undo.flush()
        for me in model.meshes(mesh_ob(context), self.layer):
            channels.put(me, self.layer, tag=self.tag)
            views.update(me)
        _channel_users(self.layer)
        return done()


class VERTX_OT_layer_view(bpy.types.Operator):
    bl_idname = "vertx_artist.layer_view"
    bl_label = "View Channel"
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    layer: bpy.props.StringProperty(options={'HIDDEN'})

    @classmethod
    def description(cls, context, props):
        ob = mesh_ob(context)
        tag = channels.get(ob.data, props.layer) if ob else 'RGBA'
        name = {'R': "red", 'G': "green", 'B': "blue"}.get(tag, "alpha")
        return (f"While this layer is the active one, show its {name} channel as grey; the color tools then list and "
                "set that channel alone (the stored colors stay as they are)")

    @classmethod
    def poll(cls, context):
        return mesh_ob(context) is not None

    def execute(self, context):
        undo.flush()
        ob = mesh_ob(context)
        on = not channels.viewing(ob.data, self.layer)
        for me in model.meshes(ob, self.layer):
            if channels.get(me, self.layer) not in channels.VIEWABLE:
                continue
            channels.put(me, self.layer, view=on)
            views.update(me)
        return done()


class VERTX_OT_toggle_tag_editing(bpy.types.Operator):
    bl_idname = "vertx_artist.toggle_tag_editing"
    bl_label = "Toggle Layer Editing"
    bl_description = "Enable or disable editing the layers' channel tags"
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        if context.scene.vertx_edit_tags or prefs.get().hide_edit_warning:
            return self.execute(context)
        return context.window_manager.invoke_props_dialog(self, width=400)

    def draw(self, context):
        self.layout.label(text="Warning - editing layer channels may result in unwanted behavior.", icon='ERROR')
        self.layout.prop(prefs.get(), "hide_edit_warning", text="Don't show again")

    def execute(self, context):
        undo.flush()
        context.scene.vertx_edit_tags = not context.scene.vertx_edit_tags
        undo.store_file()
        return {'FINISHED'}


def _rgba(me, name):
    attr = me.color_attributes.get(name)
    return attr is not None and attrs.usable(attr) and channels.get(me, name) == 'RGBA'


def bake_target(me):
    """The layer Bake Alpha folds the mesh's active layer into: "<name>" for a v3.5.3 "<name>_alpha" layer (untagged,
    its value as grey in RGB) when "<name>" is an RGBA layer; None: nothing to bake."""
    name = me.color_attributes.active_color_name
    return name[:-6] if name.endswith("_alpha") and _rgba(me, name) and _rgba(me, name[:-6]) else None


class VERTX_OT_bake_alpha(bpy.types.Operator):
    bl_idname = "vertx_artist.bake_alpha"
    bl_label = "Bake Alpha"
    bl_description = ("Fold an old v3.5.3 \"<name>_alpha\" layer (its grey) into the alpha of \"<name>\" and remove "
                      "it, on the selected meshes whose active layer is one")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        ob = mesh_ob(context)
        return ob is not None and bake_target(ob.data) is not None

    def execute(self, context):
        undo.flush()
        for ob in targets(context):
            me = ob.data
            target = bake_target(me)
            if target is None:
                continue
            cas = me.color_attributes
            rgba = attrs.read_all(ob, target)
            rgba[:, 3] = attrs.read_all(ob, cas.active_color_name)[:, 0]
            attrs.write_all(ob, target, rgba)
            cas.remove(cas.active_color)
            cas.active_color_name = target
            me.update_tag()  # (as in new_layer)
            if cas.render_color_index < 0:  # (the API's remove of the render layer leaves none in Object Mode)
                cas.render_color_index = cas.find(target)
            channels.prune(me)
            views.update(me)
        return done()


classes = (VERTX_OT_layer_add, VERTX_OT_layer_add_channels, VERTX_OT_layer_remove, VERTX_OT_layer_render,
           VERTX_OT_layer_tag, VERTX_OT_layer_view, VERTX_OT_toggle_tag_editing, VERTX_OT_bake_alpha)
