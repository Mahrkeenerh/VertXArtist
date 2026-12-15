"""Milestone 2 budget: the add-on's Python per depsgraph tick stays under 2 ms with 5 gradients while a heavy model
(a 2.5M-corner grid built here) is edited in Edit Mode, and while a gradient's path is edited. Measures the time
spent in the add-on's depsgraph subscribers (all of them: colour table and stack), not Blender's own evaluation
(printed for information). Run it alone: timings mean nothing with other Blender work in parallel."""
import time

import bmesh
import bpy
import numpy as np
import vx

watch = vx.mod("core.watch")
members = vx.mod("stack.members")
BUDGET = 0.002


def heavy():
    """A grid of about 2.5M corners with random Base colours, in a stack with 5 gradients."""
    vx.reset_file()
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=790, y_subdivisions=790, size=10)
    ob = bpy.context.active_object
    me = ob.data
    rgba = np.random.default_rng(1).integers(0, 256, (len(me.loops), 4)).astype(np.float32) / 255
    a = me.color_attributes.new("Base", 'BYTE_COLOR', 'CORNER')
    a.data.foreach_set("color_srgb", rgba.ravel())
    me.color_attributes.active_color = a
    bpy.ops.vertx_artist.stack_create()
    for _ in range(5):
        vx.activate(ob)
        assert bpy.ops.vertx_artist.effect_add(kind='GRADIENT') == {'FINISHED'}
    ng = members.stack_of(ob)
    for i, e in enumerate(ng.vertx_stack.effects):  # spread them out so each does some work
        e.gradient.location.x += i - 2
        e.strength = 0.5
    vx.activate(ob)
    return ob, ng


def timed_ticks(edit, n=12):
    """Run `edit` then a depsgraph update n times; per tick: (seconds in the add-on's subscribers, total)."""
    subs = watch._subs["depsgraph_update_post"]
    spent = [0.0]
    originals = list(subs)

    def wrap(fn):
        def timed(*args):
            t0 = time.perf_counter()
            try:
                return fn(*args)
            finally:
                spent[0] += time.perf_counter() - t0
        return timed
    subs[:] = [wrap(fn) for fn in originals]
    out = []
    try:
        for i in range(n):
            spent[0] = 0.0
            edit(i)
            t0 = time.perf_counter()
            bpy.context.view_layer.update()
            out.append((spent[0], time.perf_counter() - t0))
    finally:
        subs[:] = originals
    return out[2:]  # the first ticks pay for one-off work (loop tables, the table's first scan)


def report(label, ticks):
    py = np.array([t[0] for t in ticks]) * 1000
    total = np.array([t[1] for t in ticks]) * 1000
    print(f"  {label}: add-on Python per tick median {np.median(py):.3f} ms, max {py.max():.3f} ms; "
          f"whole update median {np.median(total):.0f} ms")
    return np.median(py) / 1000, py.max() / 1000


def test_python_per_tick_with_five_gradients_on_a_heavy_model():
    ob, ng = heavy()
    print(f"  {len(ob.data.loops)} corners")
    assert len(ob.data.loops) > 2.4e6 and len(ng.vertx_stack.effects) == 5
    assert members.modifier(ob).show_in_editmode
    bpy.ops.object.mode_set(mode='EDIT')
    bm = bmesh.from_edit_mesh(ob.data)
    bm.verts.ensure_lookup_table()
    some = [bm.verts[i] for i in range(0, len(bm.verts), 997)]
    lay = bm.loops.layers.color["Base"]
    loops = [lp for v in some for lp in v.link_loops]

    def move(i):  # a grab: some vertices move
        for v in some:
            v.co.z = 0.01 * (i % 3)
        bmesh.update_edit_mesh(ob.data, loop_triangles=False, destructive=False)

    def paint(i):  # a swatch drag: corners recoloured
        for lp in loops:
            lp[lay] = (i / 20, 0.5, 0.5, 1.0)
        bmesh.update_edit_mesh(ob.data, loop_triangles=False, destructive=False)
    med_move, _ = report("model vertices moved", timed_ticks(move))
    med_paint, _ = report("model corners recoloured", timed_ticks(paint))
    bpy.ops.object.mode_set(mode='OBJECT')

    gob = ng.vertx_stack.effects[0].gradient  # the gradient's path edited (its stops synced each tick)
    for o in (ob, gob):
        o.select_set(True)
    bpy.context.view_layer.objects.active = gob
    bpy.ops.object.mode_set(mode='EDIT')
    gbm = bmesh.from_edit_mesh(gob.data)
    gbm.verts.ensure_lookup_table()

    def drag_stop(i):
        gbm.verts[1].co.x = 0.1 * i
        bmesh.update_edit_mesh(gob.data, loop_triangles=False, destructive=False)
    med_stop, _ = report("gradient end point dragged", timed_ticks(drag_stop))
    bpy.ops.object.mode_set(mode='OBJECT')
    assert max(med_move, med_paint, med_stop) < BUDGET, (med_move, med_paint, med_stop)
