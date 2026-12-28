"""Linked library data: what the add-on would write there is lost when the file is opened again, so nothing is written:
no layer operator on a linked mesh, no modifier on a linked object in a collection with Effects, no mask layer or tag
on a linked mesh of a stack (headless)."""
import os
import tempfile

import bmesh
import bpy
import vx
from test_stack import BASE

members = vx.mod("stack.members")
channels = vx.mod("core.channels")
SCRATCH = os.environ.get("VX_SCRATCH", os.path.join(tempfile.gettempdir(), "vx_linked"))


def scene():
    """Collection "Part" with the local mesh A, and the linked collection "Lib" (one object, its mesh with "Base" and
    "Other") inside it. -> (Part, A, the linked object)."""
    vx.reset_file()
    lib = bpy.data.collections.new("Lib")
    vx.strip("L", {"Base": BASE, "Other": BASE}, lib)
    os.makedirs(SCRATCH, exist_ok=True)
    path = os.path.join(SCRATCH, f"linked_{os.getpid()}.blend")
    bpy.data.libraries.write(path, {lib})
    vx.reset_file()
    with bpy.data.libraries.load(path, link=True) as (src, dst):
        dst.collections = ["Lib"]
    os.remove(path)
    part = bpy.data.collections.new("Part")
    bpy.context.scene.collection.children.link(part)
    a = vx.strip("A", {"Base": BASE, "Other": BASE}, part)
    linked = dst.collections[0].objects[0]
    assert linked.library is not None and linked.data.library is not None
    vx.activate(a)
    return part, a, linked


def local_object(part, linked):
    """A local object of the linked mesh in Part, active."""
    ob = bpy.data.objects.new("Local", linked.data)
    part.objects.link(ob)
    vx.activate(ob)
    bpy.context.view_layer.update()
    return ob


def test_linked_objects_do_not_join_effects():
    """Neither when the stack is created above them nor when they are linked in later; new local meshes still join."""
    for before in (True, False):
        part, a, linked = scene()
        if before:
            part.children.link(linked.users_collection[0] if linked.users_collection else bpy.data.collections["Lib"])
        assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}
        if not before:
            part.children.link(bpy.data.collections["Lib"])
        bpy.context.view_layer.update()
        assert members.modifier(a) is not None and not len(linked.modifiers), (before, list(linked.modifiers))
        b = vx.strip("B", {"Base": BASE}, part)
        bpy.context.view_layer.update()
        assert members.stack_of(b) == part.vertx_stack


def test_layer_operators_refuse_a_linked_mesh():
    part, a, linked = scene()
    local_object(part, linked)
    ops = bpy.ops.vertx_artist
    for op in (ops.layer_add, ops.layer_add_channels, ops.layer_remove, ops.layer_render, ops.layer_tag,
               ops.layer_view):
        assert not op.poll(), op
    vx.activate(a)
    assert ops.layer_add.poll() and ops.layer_remove.poll()


def test_masks_and_tags_leave_linked_meshes_alone():
    """A local object of a linked mesh runs the stack (its modifier is local); masks, tags and Show Base write to the
    local meshes only."""
    part, a, linked = scene()
    assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}
    ob = local_object(part, linked)
    ng = part.vertx_stack
    assert members.stack_of(ob) == ng and not bpy.ops.vertx_artist.base_show.poll()
    vx.activate(a)
    assert bpy.ops.vertx_artist.effect_add(kind='SOLID') == {'FINISHED'}
    names = list(linked.data.color_attributes.keys())
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='DESELECT')
    bm = bmesh.from_edit_mesh(a.data)
    next(iter(bm.faces)).select_set(True)  # (part of A: with all of it subtracted no mesh needs the layer)
    bmesh.update_edit_mesh(a.data)
    assert bpy.ops.vertx_artist.effect_mask(mode='SUBTRACT') == {'FINISHED'}
    bpy.ops.object.mode_set(mode='OBJECT')
    assert "Mask" in a.data.color_attributes and list(linked.data.color_attributes.keys()) == names
    assert bpy.ops.vertx_artist.layer_tag(layer="Other", tag='R') == {'FINISHED'}
    assert channels.get(a.data, "Other") == 'R' and channels.get(linked.data, "Other") == 'RGBA'
