"""Stack operators: create (or join), remove, copy from another collection, add an effect, remove, move, show / hide
one, the active effect's mask from the selection and its conversion to alpha (stack/masks.py), and adding a gradient
that is in no stack; and Show Base (a mesh's active layer). All UNDO operators; they work on the stack of the
active object (a mesh's VertX modifier, the stack a gradient is in). The structural ones store the whole file with
their undo step (core/undo.py), once they are sure to change something."""
import bpy

from ..core import table, undo
from ..gradients import objects
from ..gradients.sync import is_gradient
from ..layers import views
from . import build, masks, members, region
from .model import KINDS

DEFAULTS = {'LAYER': ('MIX', 1.0), 'SOLID': ('MIX', 1.0), 'GRADIENT': ('MULTIPLY', 1.0)}  # (blend, strength)
BLACK, WHITE = (0.0, 0.0, 0.0), (1.0, 1.0, 1.0)  # a new gradient, bottom to top


def context_stack(context):
    return members.stack_of(context.active_object)


def remove_effects(ng, indices):
    """Remove these effects of the stack with their gradient objects, and the mask layers the add-on made for them
    (masks.drop). The stack is rebuilt once (before the objects go: their node groups are removed with them once
    nothing uses them)."""
    st = ng.vertx_stack
    gone = [(st.effects[i].gradient, st.effects[i].mask, st.effects[i].mask_made) for i in indices]
    for i in sorted(indices, reverse=True):
        st.effects.remove(i)
    for _, mask, made in gone:
        masks.drop(ng, mask, made)
    build.rebuild(ng)
    for gob, _, _ in gone:
        if is_gradient(gob):
            objects.remove(gob)


def new_stack(collection, base):
    """An empty stack on this collection, with every mesh whose home it becomes."""
    ng = bpy.data.node_groups.new(f"VertX {collection.name}", "GeometryNodeTree")
    ng.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    st = ng.vertx_stack
    st.is_stack, st.base = True, base
    build.rebuild(ng)
    collection.vertx_stack = ng
    for ob, home in members.homes(bpy.context.scene).items():
        if home == ng and not is_gradient(ob):
            members.join(ob, ng)
    return ng


class VERTX_OT_stack_create(bpy.types.Operator):
    bl_idname = "vertx_artist.stack_create"
    bl_label = "Create Effects"
    bl_description = ("Give the active mesh's collection an effect stack (every mesh in it joins), or join the "
                      "stack its collection already has")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        ob, ng = context.active_object, members.stack_of(context.active_object)
        return (ob is not None and ob.type == 'MESH' and not is_gradient(ob)
                and (ng is None or members.homes(context.scene).get(ob) not in (None, ng)))

    def execute(self, context):
        undo.flush()
        ob = context.active_object
        home = members.homes(context.scene).get(ob)
        base = table.layer_of(ob)
        if home is None and base is None:
            self.report({'WARNING'}, "The active color layer must be a Byte Color layer on Face Corner")
            return {'CANCELLED'}
        if home is not None:  # moved or linked into the collection, or its modifier was removed
            members.join(ob, home)
        else:
            new_stack(members.home_collection(ob, context.scene), base)
        undo.store_file()
        return {'FINISHED'}


class VERTX_OT_stack_remove(bpy.types.Operator):
    bl_idname = "vertx_artist.stack_remove"
    bl_label = "Remove Effects"
    bl_description = ("Remove the Effects of this collection: the VertX Effects modifier from every mesh, the gradient "
                      "objects, the mask layers made from selections. The meshes keep their colors as stored")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context_stack(context) is not None

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(
            self, event, title="Remove Effects", confirm_text="Remove", icon='WARNING',
            message="The whole stack: its effects, gradient objects and mask layers made from selections")

    def execute(self, context):
        undo.flush()
        ng = context_stack(context)
        remove_effects(ng, range(len(ng.vertx_stack.effects)))
        for ob in members.members(ng):
            ob.modifiers.remove(members.modifier(ob))
        for c in members.collections_of(ng):
            c.vertx_stack = None
        bpy.data.node_groups.remove(ng)
        undo.store_file()
        return {'FINISHED'}


class VERTX_OT_effect_add(bpy.types.Operator):
    bl_idname = "vertx_artist.effect_add"
    bl_label = "Add Effect"
    bl_description = "Add an effect at the end of the stack"
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}  # (not in the search: it needs its kind, the + menu gives it)

    kind: bpy.props.EnumProperty(items=KINDS)
    # Edit Mode with something selected: the new effect applies to the selection only (a mask layer is made for
    # it), and a new gradient spans it (stack/region.py). Off: for code that wants the whole stack whatever is selected.
    selection_only: bpy.props.BoolProperty(name="Selection Only", default=True, options={'HIDDEN'})

    @classmethod
    def poll(cls, context):
        return context_stack(context) is not None

    @classmethod
    def description(cls, context, props):
        return next(k[2] for k in KINDS if k[0] == props.kind)

    def execute(self, context):
        undo.flush()
        ng = context_stack(context)
        st = ng.vertx_stack
        if self.kind == 'GRADIENT':  # made first: if it fails, nothing was added to the stack
            start, end = region.gradient_path(region.region(context, ng, self.selection_only))
            where = next(iter(members.collections_of(ng)), context.active_object.users_collection[0])
            gob = objects.create(where, (start, end), (BLACK, WHITE))
        e = st.effects.add()
        e.kind = self.kind
        e.blend, e.strength = DEFAULTS[self.kind]
        if self.kind == 'LAYER':  # the first layer that is neither the base nor a mask
            e.source = next((n for n in members.layer_names(ng) if n != st.base
                             and not any(x.mask == n for x in st.effects)), "")
        elif self.kind == 'SOLID':
            e.color = context.window_manager.vertx_settings.color
        else:
            e.gradient = gob
        st.active_index = len(st.effects) - 1
        if self.selection_only and context.mode == 'EDIT_MESH' and masks.write(ng, e, 'REPLACE'):
            self.report({'INFO'}, f'For the selection only: mask layer "{e.mask}" added')  # (none selected: no mask)
        build.rebuild(ng)
        undo.store_file()
        return {'FINISHED'}


class VERTX_OT_base_show(bpy.types.Operator):
    bl_idname = "vertx_artist.base_show"
    bl_label = "Show Base Layer"
    bl_description = "Make the stack's base layer this mesh's active color layer (the one shown and edited)"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        ob, ng = context.active_object, context_stack(context)
        return (ng is not None and not is_gradient(ob) and ob.data.library is None
                and ng.vertx_stack.base in ob.data.color_attributes)

    def execute(self, context):
        undo.flush()
        ob = context.active_object
        ob.data.color_attributes.active_color_name = context_stack(context).vertx_stack.base
        ob.data.update_tag()  # (a name set from Python sends no depsgraph update: the viewport would not follow)
        views.sync_mesh(ob.data)
        return {'FINISHED'}


class VERTX_OT_effect_remove(bpy.types.Operator):
    bl_idname = "vertx_artist.effect_remove"
    bl_label = "Remove Effect"
    bl_description = "Remove the active effect (a gradient: with its object)"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        ng = context_stack(context)
        return ng is not None and ng.vertx_stack.active() is not None

    def execute(self, context):
        undo.flush()
        ng = context_stack(context)
        st = ng.vertx_stack
        i = st.active_index
        remove_effects(ng, [i])
        st.active_index = min(i, len(st.effects) - 1)
        undo.store_file()
        return {'FINISHED'}


class VERTX_OT_effect_move(bpy.types.Operator):
    bl_idname = "vertx_artist.effect_move"
    bl_label = "Move Effect"
    bl_description = "Move the active effect up (applied earlier) or down (applied later)"
    bl_options = {'REGISTER', 'UNDO'}

    direction: bpy.props.EnumProperty(items=[('UP', "Up", ""), ('DOWN', "Down", "")])

    @classmethod
    def poll(cls, context):
        ng = context_stack(context)
        return ng is not None and ng.vertx_stack.active() is not None

    def execute(self, context):
        undo.flush()
        ng = context_stack(context)
        st = ng.vertx_stack
        i = st.active_index
        j = i - 1 if self.direction == 'UP' else i + 1
        if not 0 <= j < len(st.effects):  # (the panel greys the button out at the ends)
            return {'CANCELLED'}
        st.effects.move(i, j)
        st.active_index = j
        build.rebuild(ng)
        undo.store_file()
        return {'FINISHED'}


class VERTX_OT_effect_eye(bpy.types.Operator):
    bl_idname = "vertx_artist.effect_eye"
    bl_label = "Show Effect"
    bl_description = "Show or hide this effect (a hidden effect costs nothing)"
    bl_options = {'REGISTER', 'UNDO'}

    index: bpy.props.IntProperty(options={'HIDDEN'})

    @classmethod
    def poll(cls, context):
        return context_stack(context) is not None

    def execute(self, context):
        undo.flush()
        ng = context_stack(context)
        e = ng.vertx_stack.effects[self.index]
        e.visible = not e.visible
        build.rebuild(ng)
        undo.store_file()
        return {'FINISHED'}


MASK_MODES = (('REPLACE', "Replace", "Apply the effect to the selection only", 'SELECT_SET'),
              ('ADD', "Add", "Add the selection to where the effect applies", 'SELECT_EXTEND'),
              ('SUBTRACT', "Subtract", "Clear the effect from the selection", 'SELECT_SUBTRACT'),
              ('CLEAR', "Clear", "Remove the mask: the effect applies everywhere", 'X'))


class VERTX_OT_effect_mask(bpy.types.Operator):
    bl_idname = "vertx_artist.effect_mask"
    bl_label = "Effect Mask"
    bl_description = "Set where the active effect applies"
    bl_options = {'REGISTER', 'UNDO'}

    mode: bpy.props.EnumProperty(items=[m[:3] for m in MASK_MODES])

    @classmethod
    def poll(cls, context):
        ng = context_stack(context)
        return ng is not None and ng.vertx_stack.active() is not None

    @classmethod
    def description(cls, context, props):
        return next(m[2] for m in MASK_MODES if m[0] == props.mode)

    def execute(self, context):
        undo.flush()
        ng = context_stack(context)
        e = ng.vertx_stack.active()
        if self.mode == 'CLEAR':
            if not e.mask:  # (the panel greys the button out)
                return {'CANCELLED'}
            name, made = e.mask, e.mask_made
            masks.set_mask(e, "")
            masks.drop(ng, name, made)
        elif self.mode == 'ADD' and not e.mask:
            self.report({'INFO'}, "The effect already applies everywhere")
            return {'CANCELLED'}
        elif not masks.write(ng, e, self.mode):
            self.report({'WARNING'}, "Nothing selected (in Edit Mode, on the meshes of this stack)")
            return {'CANCELLED'}
        build.rebuild(ng)
        undo.store_file()
        return {'FINISHED'}


class VERTX_OT_mask_to_alpha(bpy.types.Operator):
    bl_idname = "vertx_artist.mask_to_alpha"
    bl_label = "Convert to Alpha"
    bl_description = ("Move the black and white mask painted in this layer's colors into its alpha, which the effect "
                      "reads (alpha = red, colors white), on every mesh of the stack")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        """Not on a layer whose colours the stack uses (the base, a Color Layer's source): they would be lost."""
        ng = context_stack(context)
        e = ng and ng.vertx_stack.active()
        return e is not None and bool(e.mask) and not masks.in_use(ng, e.mask, as_mask=False)

    def execute(self, context):
        undo.flush()
        ng = context_stack(context)
        masks.to_alpha(ng, ng.vertx_stack.active().mask)
        build.rebuild(ng)
        undo.store_file()
        return {'FINISHED'}


_sources = []  # the source items of Copy Effects (Blender needs the strings kept alive)


def _source_items(self, context):
    """The stacks to copy from, by the collection they belong to (not the active object's own)."""
    target = context_stack(context)
    _sources[:] = [(ng.name, c.name, f'The Effects of "{c.name}"') for ng in members.stacks() if ng != target
                   for c in members.collections_of(ng)[:1]]
    return _sources


def copy_effect(x, ng, where, layers):
    """Append a copy of effect `x` to stack `ng`; a gradient gets a copy of its object in collection `where`. A mask
    picked by hand is kept when one of `layers` (the stack's layer names) has its name; one made from a selection is
    not (its layer of that name here is another selection)."""
    e = ng.vertx_stack.effects.add()
    e.kind = x.kind
    if x.kind == 'GRADIENT':
        e.gradient = objects.copy(x.gradient, where)
    e.source, e.color, e.typed = x.source, x.color, x.typed
    e.blend, e.strength, e.visible = x.blend, x.strength, x.visible
    if e.target != x.target:  # (each change rebuilds)
        e.target = x.target
    if x.mask in layers and not x.mask_made:
        masks.set_mask(e, x.mask)


class VERTX_OT_stack_copy(bpy.types.Operator):
    bl_idname = "vertx_artist.stack_copy"
    bl_label = "Copy Effects From..."
    bl_description = ("Copy the effects of another collection to this one (gradients as new objects of their own; a "
                      "mask only where these meshes have its layer)")
    bl_options = {'REGISTER', 'UNDO'}

    source: bpy.props.EnumProperty(name="From", items=_source_items)
    mode: bpy.props.EnumProperty(name="Mode", items=[('REPLACE', "Replace", "Remove the effects this stack has first"),
                                                     ('ADD', "Add", "Add after the effects this stack has")])

    @classmethod
    def poll(cls, context):
        ob = context.active_object
        if ob is None or ob.type != 'MESH' or is_gradient(ob):
            return False
        ng = context_stack(context)
        if ng is None and (members.homes(context.scene).get(ob) is not None or table.layer_of(ob) is None):
            return False  # (the panel offers Apply the Effects, or the layer fix, first)
        return any(s != ng and members.collections_of(s) for s in members.stacks())  # (as _source_items)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        undo.flush()
        src = bpy.data.node_groups.get(self.source)
        ng = context_stack(context)
        if not members.is_stack(src) or src == ng or not members.collections_of(src):
            return {'CANCELLED'}  # (a stale choice: the list offers only other stacks with a collection)
        if ng is not None and not members.collections_of(ng):
            self.report({'WARNING'}, "The Effects of this mesh belong to no collection (a pasted copy)")
            return {'CANCELLED'}
        ob = context.active_object
        ng = ng or new_stack(members.home_collection(ob, context.scene), table.layer_of(ob))
        st = ng.vertx_stack
        if self.mode == 'REPLACE':
            remove_effects(ng, range(len(st.effects)))
        where, layers = members.collections_of(ng)[0], members.layer_names(ng)
        for x in src.vertx_stack.effects:
            if not x.gone():
                copy_effect(x, ng, where, layers)
        st.active_index = max(len(st.effects) - 1, 0)
        build.rebuild(ng)
        undo.store_file()
        return {'FINISHED'}


class VERTX_OT_gradient_join(bpy.types.Operator):
    bl_idname = "vertx_artist.gradient_join"
    bl_label = "Add to Effects"
    bl_description = "Add this gradient (pasted or appended: in no stack yet) to the Effects of its collection"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        ob = context.active_object
        return (is_gradient(ob) and members.stack_of(ob) is None
                and members.homes(context.scene).get(ob) is not None)

    def execute(self, context):
        undo.flush()
        ob = context.active_object
        ng = members.homes(context.scene)[ob]
        objects.own_groups(ob)  # (a copy of a gradient that shares its node groups)
        st = ng.vertx_stack
        e = st.effects.add()
        e.kind, e.gradient = 'GRADIENT', ob
        e.blend, e.strength = DEFAULTS['GRADIENT']
        st.active_index = len(st.effects) - 1
        build.rebuild(ng)
        undo.store_file()
        return {'FINISHED'}


classes = (VERTX_OT_stack_create, VERTX_OT_stack_remove, VERTX_OT_stack_copy, VERTX_OT_effect_add, VERTX_OT_base_show,
           VERTX_OT_effect_remove, VERTX_OT_effect_move, VERTX_OT_effect_eye, VERTX_OT_effect_mask,
           VERTX_OT_mask_to_alpha, VERTX_OT_gradient_join)
