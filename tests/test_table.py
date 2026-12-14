"""The derived colour table against a brute-force count, after every kind of change (headless)."""
import bmesh
import bpy
import vx

table = vx.mod("core.table")
FILE = vx.ROOT + "/docu/crocodile_demo.blend"
LAYER = "Main Color"


def open_croc(edit=True):
    bpy.ops.wm.open_mainfile(filepath=FILE, load_ui=False)
    ob = bpy.context.view_layer.objects.active
    mode = 'EDIT' if edit else 'OBJECT'
    if ob.mode != mode:
        bpy.ops.object.mode_set(mode=mode)
    bpy.context.view_layer.update()
    return ob


def brute(objs, layer):
    """{(r, g, b): [count, selected]} straight from bmesh loops, no numpy and no table code."""
    out = {}
    mode = bpy.context.tool_settings.mesh_select_mode
    faces_only = mode[2] and not (mode[0] or mode[1])
    for ob in objs:
        bm = bmesh.from_edit_mesh(ob.data)
        lay = bm.loops.layers.color.get(layer)
        if lay is None:
            continue
        for f in bm.faces:
            for l in f.loops:
                rgb = tuple(round(x * 255) for x in l[lay][:3])
                e = out.setdefault(rgb, [0, 0])
                e[0] += 1
                e[1] += int(f.select if faces_only else l.vert.select)
    return out


def edit_objs():
    seen = {}
    for ob in table.edit_objects().values():
        seen[ob.data.session_uid] = ob
    return list(seen.values())


def check(layer=LAYER, expect_dirty=None, peek=False):
    """Table == brute force. `peek`: the table as it is now, no rescan on demand (right after load / undo / redo,
    which rescan at once; their depsgraph echo then marks it dirty, costing one more rescan)."""
    if expect_dirty is not None:
        dirty = table._dirty or table._sel_dirty  # colours or selection
        assert dirty == expect_dirty, f"dirty={dirty}"
    t = table.peek() if peek else table.get()
    got = {e.rgb: [e.count, e.selected] for e in t.entries}
    want = brute(edit_objs(), layer)
    assert got == want, f"table != brute force ({len(got)} vs {len(want)} colours)"
    keys = [e.hsv for e in t.entries]
    assert keys == sorted(keys), "entries not in hue/saturation/value order"
    return t


def settle():
    bpy.context.view_layer.update()


def test_initial_and_selection_modes():
    open_croc()
    check(peek=True)  # load rescans at once
    for mode in ((True, False, False), (False, True, False), (False, False, True), (True, False, True)):
        bpy.context.tool_settings.mesh_select_mode = mode
        bpy.ops.mesh.select_all(action='DESELECT')
        bpy.ops.mesh.select_random(ratio=0.3, seed=3)
        settle()
        check(expect_dirty=True)  # selection and select mode changes mark the table dirty on their own


def test_topology_edits():
    ob = open_croc()
    check()
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.mesh.subdivide()
    settle()
    check(expect_dirty=True)
    bpy.ops.mesh.select_all(action='DESELECT')
    bpy.ops.mesh.select_random(ratio=0.2, seed=1)
    bpy.ops.mesh.delete(type='FACE')
    settle()
    check(expect_dirty=True)
    bpy.ops.mesh.select_random(ratio=0.1, seed=2)
    bpy.ops.mesh.extrude_region_move(TRANSFORM_OT_translate={"value": (0, 0, 0.1)})
    settle()
    check(expect_dirty=True)


def test_undo_redo():
    open_croc()
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.ed.undo_push(message="base")
    check()
    bpy.ops.mesh.subdivide()
    bpy.ops.ed.undo_push(message="sub")
    check()
    bpy.ops.ed.undo()  # undo / redo rescan at once: no stale swatches
    check(peek=True)
    settle()
    check()
    bpy.ops.ed.redo()
    check(peek=True)
    settle()
    check()


def test_layer_object_and_mode_switches():
    ob = open_croc()
    check()
    me = ob.data
    for i in (2, 1, 0):
        me.color_attributes.active_color_index = i
        settle()
        check(layer=me.color_attributes[i].name, expect_dirty=True)
    # mode: leaving Edit Mode leaves nothing in scope, entering again rebuilds
    bpy.ops.object.mode_set(mode='OBJECT')
    settle()
    t = table.get()
    assert not t.scans and not t.entries
    bpy.ops.object.mode_set(mode='EDIT')
    settle()
    check(expect_dirty=True)
    # a second object with different colours becomes active
    bpy.ops.object.mode_set(mode='OBJECT')
    other = ob.copy()
    other.data = ob.data.copy()
    bpy.context.scene.collection.objects.link(other)
    bpy.context.view_layer.objects.active = other
    for o in bpy.context.view_layer.objects:
        o.select_set(o is other)
    bpy.ops.object.mode_set(mode='EDIT')
    bm = bmesh.from_edit_mesh(other.data)
    lay = bm.loops.layers.color[LAYER]
    for f in list(bm.faces)[::2]:
        for l in f.loops:
            l[lay][0] = 0.123
    bmesh.update_edit_mesh(other.data)
    settle()
    t = check()
    assert any(e.rgb[0] == round(0.123 * 255) for e in t.entries)


def test_multi_object_and_skipped_layer():
    ob = open_croc(edit=False)
    twin = ob.copy()
    twin.data = ob.data.copy()
    bpy.context.scene.collection.objects.link(twin)
    bare = bpy.data.objects.new("bare", bpy.data.meshes.new_from_object(ob))
    bpy.context.scene.collection.objects.link(bare)
    bare.data.color_attributes.remove(bare.data.color_attributes[LAYER])
    for o in (ob, twin, bare):
        o.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')  # all selected objects enter Edit Mode
    settle()
    t = check()
    assert len(t.scans) == 2 and t.skipped == ["bare"], (len(t.scans), t.skipped)
    assert sum(e.count for e in t.entries) == 2 * 11196


def test_file_load():
    open_croc()
    check()
    bpy.ops.wm.open_mainfile(filepath=FILE, load_ui=False)  # reloads in Edit Mode (saved that way)
    check(peek=True)  # rescanned in load_post: no swatches of the previous file, not even for 0.2 s
    check()


def test_outside_colour_changes():
    ob = open_croc()
    me = ob.data
    check()
    bm = bmesh.from_edit_mesh(me)  # direct bmesh write by a script
    lay = bm.loops.layers.color[LAYER]
    bm.faces.ensure_lookup_table()
    for l in bm.faces[5].loops:
        l[lay][1] = 0.77
    bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)
    settle()
    check(expect_dirty=True)
    me.attributes.active = me.attributes[LAYER]
    bpy.ops.mesh.select_all(action='SELECT')  # native operator
    bpy.ops.mesh.attribute_set(value_color=(0.2, 0.4, 0.6, 1.0))
    settle()
    t = check(expect_dirty=True)
    assert len(t.entries) == 1
    bpy.ops.object.mode_set(mode='VERTEX_PAINT')  # native paint operator, then back
    bpy.ops.paint.vertex_color_set()
    bpy.ops.object.mode_set(mode='EDIT')
    settle()
    check(expect_dirty=True)
    bpy.ops.object.mode_set(mode='OBJECT')  # attribute data in Object Mode
    me.attributes[LAYER].data[0].color_srgb = (1, 0, 0, 1)
    me.attributes[LAYER].data[7].color_srgb = (0, 1, 0, 1)
    bpy.ops.object.mode_set(mode='EDIT')
    settle()
    check(expect_dirty=True)


def test_selection_change_rereads_selection_only():
    """A selection change neither rescans the colours nor ends live sessions; the counts are still exact."""
    open_croc()
    check()
    n, gen = [0], table.generation()
    table.rebuilt.append(lambda t: n.__setitem__(0, n[0] + 1))
    try:
        for mode in ((True, False, False), (False, False, True)):
            bpy.context.tool_settings.mesh_select_mode = mode
            bpy.ops.mesh.select_all(action='DESELECT')
            bpy.ops.mesh.select_random(ratio=0.4, seed=7)
            settle()
            assert table._sel_dirty and not table.is_dirty(), "selection marked the colours dirty"
            table._on_quiet()  # the timer re-reads only the selection
            assert n[0] == 0 and table.generation() == gen
            check()
            assert n[0] == 0 and table.generation() == gen
    finally:
        table.rebuilt.pop()


def test_select_mode_switch_without_depsgraph_update():
    """Switching vertex/face mode by key sends no depsgraph update (seen in the GUI); get() must still notice."""
    open_croc()
    bpy.context.tool_settings.mesh_select_mode = (True, False, False)
    bpy.ops.mesh.select_all(action='DESELECT')
    bpy.ops.mesh.select_random(ratio=0.3, seed=5)
    settle()
    check()
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)  # no settle: no handler call at all
    check()


def test_layer_rename_changes_scope():
    ob = open_croc()
    check()
    gen = table.generation()
    ob.data.color_attributes.active_color.name = "Renamed"
    settle()
    t = check(layer="Renamed")
    assert [s.layer for s in t.scans.values()] == ["Renamed"] and table.generation() != gen


def test_edit_evaluated_with_the_undo_echo_is_seen():
    """The redo panel (Adjust Last Operation) runs undo and the operator again with no evaluation in between, so the
    undo's echo and the operator's change arrive as one geometry update (seen in the GUI, tests/gui/gui_redo_panel.py).
    Headless `ed.undo` evaluates inside itself, so the restore is called here directly, then an edit, then one
    evaluation: the table must follow the edit (a topology edit, then a colour-only one)."""
    ob = open_croc()
    check()
    table._on_restore()  # undo_post: rescan
    bm = bmesh.from_edit_mesh(ob.data)
    bm.edges.ensure_lookup_table()
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:40], cuts=2, use_grid_fill=True)  # evaluated with the echo
    bmesh.update_edit_mesh(ob.data)
    settle()
    assert table.is_dirty(), "the edit was taken for the echo"
    check()
    table._on_restore()
    lay = bm.loops.layers.color[LAYER]
    bm.faces.ensure_lookup_table()
    for l in bm.faces[0].loops:
        l[lay] = (0.0, 1.0, 0.0, 1.0)
    bmesh.update_edit_mesh(ob.data)
    settle()
    assert table.is_dirty()
    check()


def test_missed_update_costs_a_rescan_never_an_error():
    """A table that missed an update (simulated by muting the depsgraph handler) is never used against the live mesh:
    get(), the quiet timer and a swatch tick rescan instead of raising or writing to the wrong corners."""
    watch, live = vx.mod("core.watch"), vx.mod("colors.live")

    def unseen(*ops):
        watch.unsubscribe("depsgraph_update_post", table._on_depsgraph)
        try:
            for op in ops:
                op()
            settle()
        finally:
            watch.subscribe("depsgraph_update_post", table._on_depsgraph)

    def current():
        return len(table.peek().scans[ob.data.session_uid].starts) == len(bmesh.from_edit_mesh(ob.data).faces)
    ob = open_croc()
    check()
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    unseen(lambda: bpy.ops.mesh.select_all(action='SELECT'), bpy.ops.mesh.subdivide)
    assert not table.is_dirty() and not current()
    check()  # get() notices on its own
    unseen(bpy.ops.mesh.subdivide)
    table.mark_selection()
    table._on_quiet()  # the timer re-reading the selection used to raise "operands could not be broadcast"
    assert current()
    unseen(bpy.ops.mesh.subdivide)
    before = vx.read_u8(ob, LAYER)
    live.reset()
    bpy.context.window_manager.vertx_swatches[0].color = (0.0, 1.0, 0.0)
    assert (vx.read_u8(ob, LAYER) == before).all(), "a stale table wrote to the mesh"
    assert current()
    check()


def outside_edit(ob, face=0, rgb=(0.0, 1.0, 0.0)):
    """A script recolours one face through bmesh, then the depsgraph evaluates."""
    bm = bmesh.from_edit_mesh(ob.data)
    lay = bm.loops.layers.color[LAYER]
    bm.faces.ensure_lookup_table()
    for l in bm.faces[face].loops:
        l[lay] = (*rgb, l[lay][3])
    bmesh.update_edit_mesh(ob.data, loop_triangles=False, destructive=False)
    settle()


def test_outside_edit_after_undo_on_the_other_mesh_is_seen():
    """Two meshes in Edit Mode; undo a step that changed one mesh (or only the selection): an outside edit to the
    other mesh afterwards must still count as an outside change."""
    for kind in ("one mesh edited", "selection only"):
        ob = open_croc(edit=False)
        twin = ob.copy()
        twin.data = ob.data.copy()
        bpy.context.scene.collection.objects.link(twin)
        for o in (ob, twin):
            o.select_set(True)
        bpy.ops.object.mode_set(mode='EDIT')
        settle()
        table.get()
        bpy.ops.ed.undo_push(message="base")
        if kind == "one mesh edited":
            outside_edit(ob, 1, (1.0, 0.0, 1.0))
        else:
            bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.ed.undo_push(message="step")
        bpy.ops.ed.undo()
        settle()
        gen = table.generation()
        ob, twin = [o for o in bpy.context.view_layer.objects if o.type == 'MESH' and o.mode == 'EDIT'][:2]
        outside_edit(twin, 2)
        assert table.generation() != gen and table.is_dirty(), f"{kind}: edit swallowed"
        assert any(e.rgb == (0, 255, 0) for e in table.get().entries)


def test_quiet_timer_after_leaving_edit_mode():
    """The selection changed, then Edit Mode is left before the timer runs: the timer must not re-read the selection
    of a mesh that left (it used to raise KeyError); the table ends up empty."""
    open_croc()
    check()
    bpy.ops.mesh.select_all(action='SELECT')
    settle()
    assert table._sel_dirty
    bpy.ops.object.mode_set(mode='OBJECT')
    settle()
    table._on_quiet()
    assert not table.get().scans
