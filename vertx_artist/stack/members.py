"""Which meshes run which stack.

Membership is the modifier: the stack group a mesh's VertX modifier runs is its stack. A collection's `vertx_stack` is
the default: a mesh's home is the nearest collection above it that has a stack; the Scene Collection's stack serves
only the objects directly in it (on the root it would otherwise claim every mesh of the scene). The modifier, added
first, comes when the stack is created, when a new mesh (added, duplicated, pasted, appended) lands in the stack's
collection (`follow`), and from the panel's Join button (a mesh moved or linked into the collection, or one whose
modifier the user removed). Gradient objects are never members: a gradient belongs to the stack whose effect points
at it. A linked (library) stack is not ours: it is no stack here.
"""
import bpy

from ..core import attrs
from ..gradients.sync import is_gradient
from ..reduce import preview

NAME = "VertX Effects"


def is_stack(ng):
    return ng is not None and ng.library is None and ng.vertx_stack.is_stack


def stacks():
    """The stacks of this file."""
    return [ng for ng in bpy.data.node_groups if is_stack(ng)]


def modifier(ob):
    """The object's VertX modifier (a geometry-nodes modifier running a stack), or None."""
    return next((md for md in ob.modifiers if md.type == 'NODES' and is_stack(md.node_group)), None)


def stack_of(ob):
    """The stack an object belongs to, or None."""
    if ob is None or ob.type != 'MESH':
        return None
    if is_gradient(ob):
        return next((ng for ng in stacks() if any(e.gradient == ob for e in ng.vertx_stack.effects)), None)
    md = modifier(ob)
    return md.node_group if md else None


def members(ng):
    """The meshes running this stack."""
    return [ob for ob in bpy.data.objects if ob.type == 'MESH' and not is_gradient(ob) and stack_of(ob) == ng]


def layer_names(ng):
    """Names of the colour layers the stack's meshes have that effects can use (byte colour per face corner), in order
    of first appearance."""
    names = {}
    for ob in members(ng):
        for a in ob.data.color_attributes:
            if attrs.usable(a):
                names[a.name] = None
    return list(names)


def collections_of(ng):
    """The collections (Scene Collections included) pointing at this stack: one, unless copies.split has work."""
    return [c for c in [*bpy.data.collections, *(s.collection for s in bpy.data.scenes)] if c.vertx_stack == ng]


def homes(scene):
    """{mesh object: its home stack} for the meshes (gradient objects included) of the scene that have one (a mesh in
    several collections: the first found, depth first). Not library objects: a modifier added there is lost when the
    file is opened again."""
    out = {}

    def walk(c, ng):
        if is_stack(c.vertx_stack):
            ng = c.vertx_stack
        if ng is not None:
            for ob in c.objects:
                if ob.type == 'MESH' and ob.library is None and ob not in out:
                    out[ob] = ng
        for child in c.children:
            walk(child, ng)
    root = scene.collection
    if is_stack(root.vertx_stack):
        for ob in root.objects:
            if ob.type == 'MESH' and ob.library is None:
                out[ob] = root.vertx_stack
    for child in root.children:
        walk(child, None)
    return out


def home_collection(ob, scene):
    """Where a new stack for this mesh goes: the collection of its home stack, else its first collection in the
    scene (the Scene Collection for an object only there)."""
    ng = homes(scene).get(ob)
    if ng is not None:
        return next(c for c in collections_of(ng))
    tree = {scene.collection, *scene.collection.children_recursive}
    return next(c for c in ob.users_collection if c in tree)


def join(ob, ng):
    """Make the mesh run this stack: its VertX modifier re-pointed, or a new one first in its modifier stack (the user
    may move it later)."""
    md = modifier(ob)
    if md is None:
        md = ob.modifiers.new(NAME, 'NODES')
        # first (the last one may be the pinned view modifier), after Reduce Colors' preview
        ob.modifiers.move(ob.modifiers.find(md.name), int(preview.modifier(ob) is not None))
    md.node_group = ng
    md.show_in_editmode = ng.vertx_stack.live


def follow(scene, new):
    """New meshes of the scene (`new`: session uids of what is new since the last look) join their home stack.
    Returns True on a change."""
    joining = [(ob, ng) for ob, ng in homes(scene).items()
               if ob.session_uid in new and not is_gradient(ob) and stack_of(ob) != ng]
    for ob, ng in joining:
        join(ob, ng)
    return bool(joining)


def set_edit_display(ng, live):
    """The Edit Mode rule: the modifiers show in Edit Mode while the stack shows some effect (and is on). Switched only
    when that changes, so the user's own setting in between is kept."""
    st = ng.vertx_stack
    if st.live == live:
        return
    st.live = live
    for ob in members(ng):
        modifier(ob).show_in_editmode = live
