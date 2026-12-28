"""Bake (v3.5.3's Apply Stack): the stack's result written into a layer "Baked" of every mesh running it, which becomes
the active and the render layer; then the stack is switched off. The base layer and the effects stay: a later Bake
starts again from the base and overwrites "Baked". When the stack itself reads a layer "Baked" (its base, a Color
Layer's source, a mask) the first name it does not read is used instead ("Baked.001", ...).

The values are the stack's own result (masks, targets, alpha, display-space blend) and nothing else: each mesh is
evaluated on a temporary object that has the member's mesh and place (its child, so that shear from a parent is
kept) and a single modifier, running a temporary group (all of them in one evaluation: `_evaluate`)
filled from the stack's model (build.fill: every effect or the shown ones, switched on). The user's modifiers,
the channel view and the Reduce preview are never part of it, and nothing of the user's is switched for it; hidden
objects bake too. In Edit Mode the temporary object gets a copy of the live edit mesh. The add-on's handlers are paused
meanwhile (the temporary object would be taken for a new mesh joining a stack).
Linked duplicates are baked once and stay linked: the active object's placement is used if it runs that mesh, else the
first member's. Skipped: linked (library) meshes, meshes without the base layer, and meshes whose "Baked" is something
else than a byte colour on face corners (with a warning).
Known and accepted: a modifier the user put before the effects (Array, Mirror...) is not part of a bake.
"""
import bmesh
import bpy

from ..core import attrs, channels, table, undo, watch
from ..core.nodes import new_tree
from ..layers import views
from . import build, masks, members

NAME = "Baked"


def bakeable(st):
    """The effects a bake can run (a deleted gradient's row cannot)."""
    return [(i, e) for i, e in enumerate(st.effects) if not e.gone()]


def out_name(ng):
    """ "Baked", or the first "Baked.001", ... the stack does not read."""
    name, k = NAME, 0
    while masks.in_use(ng, name):
        k += 1
        name = f"{NAME}.{k:03d}"
    return name


def _objects(ng, active):
    """One object per local mesh of the stack: the active object for its own mesh, else the first member found."""
    out = {}
    for ob in members.members(ng):
        if ob.data.library is None and (ob.data not in out or ob == active):
            out[ob.data] = ob
    return list(out.values())


def _evaluate(obs, group, base):
    """[(n_corners, 4) uint8] of these objects: the base layer as `group` gives it on each one's mesh, placed as the
    object is. All temporary objects are evaluated together: each addition makes Blender go over the whole scene."""
    tmps, copies = [], []
    try:
        for ob in obs:
            me = ob.data
            if me.is_editmode:
                copies.append(bpy.data.meshes.new("vx_bake"))
                bmesh.from_edit_mesh(me).to_mesh(copies[-1])
                me = copies[-1]
            tmp = bpy.data.objects.new("vx_bake", me)
            tmps.append(tmp)
            tmp.parent = ob  # (a matrix set on it would lose the shear of a rotated child under an uneven scale)
            tmp.modifiers.new("vx_bake", 'NODES').node_group = group
            bpy.context.scene.collection.objects.link(tmp)
        depsgraph = bpy.context.evaluated_depsgraph_get()
        out = []
        for tmp in tmps:
            ev = tmp.evaluated_get(depsgraph)
            try:
                out.append(attrs.colors_u8(ev.to_mesh(), base))
            finally:
                ev.to_mesh_clear()
        return out
    finally:
        bpy.data.batch_remove(tmps + copies)


def _write(ob, name, rgba, tag):
    """Store the result in the layer `name` (made if missing), the active and render layer, with the base's tag."""
    me = ob.data
    cas = me.color_attributes
    if name not in cas:
        if me.is_editmode:
            bmesh.from_edit_mesh(me).loops.layers.color.new(name)
        else:
            cas.new(name, 'BYTE_COLOR', 'CORNER')
    attrs.write_all(ob, name, rgba)
    cas.active_color_name = name
    cas.render_color_index = cas.find(name)
    me.update_tag()  # (a name set from Python sends no depsgraph update: the viewport would not follow)
    channels.put(me, name, tag=tag)
    views.update(me)


def bake(ng, effects, name, active):
    """Bake these (index, effect) pairs of stack `ng` into the layer `name`. Returns (meshes baked, names of the meshes
    skipped because their `name` is another kind of attribute)."""
    st = ng.vertx_stack
    todo, wrong = [], []
    for ob in _objects(ng, active):
        me = ob.data
        base = me.color_attributes.get(st.base)
        if base is None or not attrs.usable(base):
            continue
        old = me.attributes.get(name)
        if old is not None and not attrs.usable(old):
            wrong.append(me.name)
            continue
        todo.append(ob)
    if not todo:
        return 0, wrong
    before = set(bpy.data.node_groups)
    with watch.paused():
        try:
            group = new_tree("vx_bake", [("Geometry", "NodeSocketGeometry")], [("Geometry", "NodeSocketGeometry")])[0]
            build.fill(group, st, effects, True)
            results = list(zip(todo, _evaluate(todo, group, st.base)))
        finally:
            for g in set(bpy.data.node_groups) - before:  # the group, and shared ones it may have made
                bpy.data.node_groups.remove(g)
    for ob, rgba in results:
        _write(ob, name, rgba, channels.get(ob.data, st.base))
    return len(results), wrong


class VERTX_OT_stack_bake(bpy.types.Operator):
    bl_idname = "vertx_artist.stack_bake"
    bl_label = "Bake"
    bl_description = ("Write the result of the effects into a layer \"Baked\" of every mesh of this stack (made the "
                      "active and render layer), then switch the effects off. The base layer and the effects stay; "
                      "baking again starts from the base")
    bl_options = {'REGISTER', 'UNDO'}

    effects: bpy.props.EnumProperty(name="Bake", items=[('ALL', "All", "Bake every effect, the hidden ones too"),
                                                        ('VISIBLE', "Only Visible", "Bake the shown effects only")],
                                   options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        ng = members.stack_of(context.active_object)
        if ng is None:
            return False
        if not bakeable(ng.vertx_stack):
            cls.poll_message_set("The stack has no effect to bake")
            return False
        return True

    def invoke(self, context, event):
        st = members.stack_of(context.active_object).vertx_stack
        if all(e.visible for _, e in bakeable(st)):
            self.effects = 'ALL'
            return self.execute(context)
        return context.window_manager.invoke_props_dialog(self, title="Bake Effects", confirm_text="Bake")

    def draw(self, context):
        self.layout.label(text="Some effects are hidden")
        self.layout.row().prop(self, "effects", expand=True)

    def execute(self, context):
        undo.flush()
        ng = members.stack_of(context.active_object)
        st = ng.vertx_stack
        effects = [(i, e) for i, e in bakeable(st) if self.effects == 'ALL' or e.visible]
        if not effects:
            self.report({'WARNING'}, "No effect shown: nothing to bake")
            return {'CANCELLED'}
        name = out_name(ng)
        n, wrong = bake(ng, effects, name, context.active_object)
        if n:
            self.report({'INFO'}, f'Baked into "{name}": {n} mesh{"es" if n > 1 else ""}')
        if wrong:
            self.report({'WARNING'}, f'Not baked: "{name}" is not a Byte Color layer on Face Corner on '
                                     + ", ".join(wrong))
        if not n:
            if not wrong:
                self.report({'WARNING'}, f'Nothing baked: no mesh of this stack has the base layer "{st.base}"')
            return {'CANCELLED'}
        if st.enabled:
            st.enabled = False
        table.mark_dirty(invalidate=True)
        undo.store_file()
        return {'FINISHED'}


classes = (VERTX_OT_stack_bake,)
