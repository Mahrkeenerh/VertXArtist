"""Where a new gradient goes (plan 12.18): the region R for every row of the table, the path through it, the flat-floor
and single-vertex rules, hidden vertices, base positions, meshes of another stack. References are written out from
the boxes' known corners, not read through the add-on."""
import bmesh
import bpy
import numpy as np
import vx

members = vx.mod("stack.members")
region = vx.mod("stack.region")

BASE = np.tile(np.array([128, 128, 128, 255], np.uint8), (24, 1))


def box(name, lo, hi, collection):
    """An axis-aligned box mesh with these world corners (object at the origin, so local = world), with a Base
    layer."""
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    me = bpy.data.meshes.new(name)
    me.from_pydata([(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)], [],
                   [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
    me.color_attributes.new("Base", 'BYTE_COLOR', 'CORNER').data.foreach_set(
        "color_srgb", (BASE / 255).astype(np.float32).ravel())
    ob = bpy.data.objects.new(name, me)
    collection.objects.link(ob)
    return ob


def scene():
    """Stack "Part": A (0..2, 0..2, 0..4), B (10..12, 0..2, 0..1), D (-6..-4, 0..1, 0..1). Another stack "Other":
    C (100..101, ...), never part of R."""
    vx.reset_file()
    part, other = bpy.data.collections.new("Part"), bpy.data.collections.new("Other")
    for c in (part, other):
        bpy.context.scene.collection.children.link(c)
    obs = dict(A=box("A", (0, 0, 0), (2, 2, 4), part), B=box("B", (10, 0, 0), (12, 2, 1), part),
               D=box("D", (-6, 0, 0), (-4, 1, 1), part), C=box("C", (100, 0, 0), (101, 1, 50), other))
    vx.activate(obs["C"])
    bpy.ops.vertx_artist.stack_create()
    vx.activate(obs["A"])
    bpy.ops.vertx_artist.stack_create()
    obs["A"].modifiers.new("Array", 'ARRAY')  # after the stack: R uses base positions, not the array's
    return obs


def edit(obs, names, select):
    """Edit Mode on these objects (the first active), with `select` = {name: [vertex indices]} selected."""
    for o in bpy.context.view_layer.objects:
        o.select_set(o.name in names)
    bpy.context.view_layer.objects.active = obs[names[0]]
    bpy.ops.object.mode_set(mode='EDIT')
    for n in names:
        bm = bmesh.from_edit_mesh(obs[n].data)
        for i, v in enumerate(bm.verts):
            v.select_set(i in select.get(n, ()))
        bm.select_flush(False)
        bmesh.update_edit_mesh(obs[n].data)


def gradient(selection_only=True):
    """Add a gradient; its (start, end) in world space, start = the black end."""
    assert bpy.ops.vertx_artist.effect_add(kind='GRADIENT', selection_only=selection_only) == {'FINISHED'}
    gob = members.stack_of(bpy.context.active_object).vertx_stack.effects[-1].gradient
    m = np.array(gob.matrix_world)
    co = np.array([v.co[:] for v in gob.data.vertices]) @ m[:3, :3].T + m[:3, 3]
    start = int(np.argmax([d.value for d in gob.data.attributes["vx_start"].data]))
    assert [tuple(s.color) for s in gob.vertx_gradient.stops] == [(0, 0, 0), (1, 1, 1)]
    return co[start], co[1 - start]


def same(got, want, label):
    assert np.allclose(got[0], want[0]) and np.allclose(got[1], want[1]), f"{label}: {got} != {want}"


def vertical(lo, hi):
    """The path over a bounding box: up world Z through the middle of its XY."""
    cx, cy = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2
    return (cx, cy, lo[2]), (cx, cy, hi[2])


# A's vertices: index = 4 x + 2 y + z over its (lo, hi) corners: 0 = (0, 0, 0), 7 = (2, 2, 4)
def test_edit_mode_selection_only_rows():
    obs = scene()
    edit(obs, ["A", "B", "C"], {"A": [0, 7], "C": [0, 1]})  # (0, 0, 0) and (2, 2, 4); C's selection is ignored
    same(gradient(), vertical((0, 0, 0), (2, 2, 4)), "row 1: the selection of the stack's edited meshes")
    same(gradient(selection_only=False), vertical((0, 0, 0), (12, 2, 4)), "row 2: the edited meshes (as row 3)")
    bpy.ops.object.mode_set(mode='OBJECT')
    edit(obs, ["A", "B", "C"], {})
    same(gradient(), vertical((0, 0, 0), (12, 2, 4)), "row 3: the edited meshes of the stack (D is not edited)")


def test_hidden_vertices_are_left_out():
    obs = scene()
    edit(obs, ["A"], {})
    bm = bmesh.from_edit_mesh(obs["A"].data)
    for i, v in enumerate(bm.verts):
        v.hide_set(i in (1, 3, 5, 7))  # the top of A (z = 4)
    bmesh.update_edit_mesh(obs["A"].data)
    lo_z = region.region(bpy.context, members.stack_of(obs["A"]), True)[:, 2]
    assert len(lo_z) == 4 and (lo_z == 0).all()
    # all of R is at z = 0 now: flat, along its longest axis (X and Y tie: X)
    same(gradient(), ((0, 1, 0), (2, 1, 0)), "row 3 without hidden vertices")


def test_object_mode_rows():
    obs = scene()
    vx.activate(obs["B"])
    obs["D"].select_set(True)
    obs["C"].select_set(True)  # another stack's mesh: not part of R
    same(gradient(), vertical((-6, 0, 0), (12, 2, 1)), "row 4: the selected meshes of the stack")
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    bpy.context.view_layer.objects.active = obs["A"]
    same(gradient(), vertical((-6, 0, 0), (12, 2, 4)), "row 5: nothing selected: the whole stack")


def test_flat_floor_runs_along_the_longest_axis():
    obs = scene()
    floor = box("Floor", (0, -3, 1), (20, 5, 1.1), bpy.data.collections["Part"])  # Z extent 0.1: 0.5% of X
    vx.activate(floor)
    bpy.context.view_layer.update()  # (it joins the stack)
    assert members.stack_of(floor) == members.stack_of(obs["A"])
    same(gradient(), ((0, 1, 1.05), (20, 1, 1.05)), "floor: along X through the middle")
    floor.data.vertices.foreach_set("co", [c for v in floor.data.vertices for c in (v.co.x, v.co.y * 4, v.co.z)])
    floor.data.update()
    same(gradient(), ((10, -12, 1.05), (10, 20, 1.05)), "floor: along Y when Y is longer")
    for v in floor.data.vertices:
        v.co.z = 2.0 if v.co.z > 1.05 else 1.0  # Z extent 1: over 1% of 32: vertical again
    floor.data.update()
    same(gradient(), vertical((0, -12, 1), (20, 20, 2)), "not flat any more: vertical")


def test_single_vertex_widens_to_the_edited_meshes_then_the_stack():
    obs = scene()
    edit(obs, ["A", "C"], {"A": [7]})  # one vertex: no extent
    same(gradient(), vertical((0, 0, 0), (2, 2, 4)), "one vertex: the edited meshes")
    bpy.ops.object.mode_set(mode='OBJECT')
    point = bpy.data.meshes.new("Point")
    point.from_pydata([(5, 5, 5)], [], [])
    p = bpy.data.objects.new("Point", point)
    bpy.data.collections["Part"].objects.link(p)
    bpy.context.view_layer.update()
    edit(dict(obs, Point=p), ["Point"], {"Point": [0]})  # only a one-vertex mesh in Edit Mode: the whole stack
    same(gradient(), vertical((-6, 0, 0), (12, 5, 5)), "one vertex, one edited mesh: the stack")


def test_members_outside_the_view_layer_and_linked_duplicates():
    obs = scene()
    sub = bpy.data.collections.new("Sub")
    bpy.data.collections["Part"].children.link(sub)
    far = box("Far", (50, 0, 0), (51, 1, 1), sub)
    bpy.context.view_layer.update()
    assert members.stack_of(far) == members.stack_of(obs["A"])
    bpy.context.view_layer.layer_collection.children["Part"].children["Sub"].exclude = True  # not in the view layer
    vx.activate(obs["B"])
    same(gradient(), vertical((10, 0, 0), (12, 2, 1)), "Object Mode: the selected member, no error")
    twin = obs["A"].copy()  # a linked duplicate of A (same mesh), far off, not in Edit Mode
    twin.location.x = 30
    bpy.data.collections["Part"].objects.link(twin)
    bpy.context.view_layer.update()
    edit(obs, ["A"], {})
    same(gradient(), vertical((0, 0, 0), (2, 2, 4)), "Edit Mode: only the object being edited")
