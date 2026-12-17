"""Swatch list, live recolouring, session invalidation, merge on rescan (headless; the timer is driven by hand)."""
import time

import bmesh
import bpy
import numpy as np
import vx

table = vx.mod("core.table")
attrs = vx.mod("core.attrs")
live = vx.mod("colors.live")
watch = vx.mod("core.watch")
undo = vx.mod("core.undo")
FILE = vx.ROOT + "/docu/crocodile_demo.blend"
LAYER = "Main Color"


def setup():
    bpy.ops.wm.open_mainfile(filepath=FILE, load_ui=False)
    ob = bpy.context.view_layer.objects.active
    bpy.context.view_layer.update()
    table.get()
    return ob


def swatches():
    return bpy.context.window_manager.vertx_swatches


def colours(ob):
    return vx.read_u8(ob, LAYER)


def settle():
    """Let the depsgraph evaluate (in the GUI this follows every event): our writes' echoes arrive here."""
    bpy.context.view_layer.update()


def quiet():
    """Pretend the picker has been closed for a while, then let the debounce fire."""
    settle()
    table._own_at = -1e9
    table._on_quiet()


def tick(sw, rgb):
    """One picker tick on a swatch, then the evaluation that follows it in the GUI."""
    sw.color = [c / 255 for c in rgb]
    settle()


def u8(sw):
    return tuple(round(c * 255) for c in sw.color)


def test_refill_matches_table_and_does_not_touch_mesh():
    ob = setup()
    before = colours(ob)
    t = table.peek()
    sw = swatches()
    assert len(sw) == len(t.entries) == 7
    assert [u8(s) for s in sw] == [e.rgb for e in t.entries]
    assert [s.index for s in sw] == list(range(7))
    assert (colours(ob) == before).all() and not undo_pending()


def undo_pending():
    return bpy.app.timers.is_registered(undo._push)


def test_live_edit_recolours_exactly_its_bucket():
    ob = setup()
    before = colours(ob)
    sw = swatches()[2]
    old = u8(sw)
    for new in ((10, 20, 30), (200, 100, 50), (255, 0, 128)):
        sw.color = [c / 255 for c in new]
        want = before.copy()
        want[(before[:, :3] == old).all(axis=1), :3] = new  # alpha untouched
        assert (colours(ob) == want).all(), new
        assert undo_pending()
    assert table.is_dirty() and table._pending
    gen = table.generation()
    settle()
    assert not table._pending and table.generation() == gen, "our own echo was taken for an outside edit"
    quiet()
    t = table.peek()
    assert not table.is_dirty() and any(e.rgb == (255, 0, 128) for e in t.entries)
    # the slot an open picker is bound to keeps its place and colour, even though the new order would move it
    assert u8(swatches()[2]) == (255, 0, 128) and live._session is not None and live._session.index == 2
    sw = swatches()[2]
    sw.color = [c / 255 for c in (1, 2, 3)]  # a later tick still edits the same bucket
    want = before.copy()
    want[(before[:, :3] == old).all(axis=1), :3] = (1, 2, 3)
    assert (colours(ob) == want).all()
    # a selection change neither rescans nor ends the session; an outside colour change does, then all is sorted
    quiet()
    bpy.ops.mesh.select_all(action='SELECT')
    settle()
    assert live._session is not None and live._session.valid()
    bpy.ops.vertx_artist.set_color('EXEC_DEFAULT', color=(0.5, 0.5, 0.5))
    settle()
    quiet()
    assert live._session is None
    assert [u8(s) for s in swatches()] == [e.rgb for e in table.peek().entries]


def test_rescan_waits_while_a_drag_is_recent():
    setup()
    swatches()[0].color = (0.5, 0.5, 0.5)
    table._on_quiet()  # own write is fresh: must not rescan (and must re-arm)
    assert table.is_dirty() and bpy.app.timers.is_registered(table._debounce._timer)
    quiet()
    assert not table.is_dirty()


def test_outside_edit_after_a_drag_rescans_without_waiting():
    """The freeze only holds back the rescan of our own write: an outside edit right after it shows at once."""
    setup()
    bpy.ops.mesh.select_all(action='SELECT')
    settle()
    tick(swatches()[0], (10, 20, 30))
    bpy.ops.vertx_artist.set_color('EXEC_DEFAULT', color=(0.5, 0.5, 0.5))
    settle()
    assert table.own_age() < table.FREEZE
    table._on_quiet()
    assert not table.is_dirty() and [e.rgb for e in table.peek().entries] == [(128, 128, 128)]


def test_two_swatches_with_same_colour_merge_on_rescan():
    ob = setup()
    sw = swatches()
    target = sw[3].color[:]
    sw[1].color = target
    quiet()
    assert len(table.peek().entries) == 6 and len(swatches()) == 6


def test_stale_session_is_dropped_after_topology_change_and_undo():
    ob = setup()
    sw = swatches()[0]
    tick(sw, (25, 51, 76))
    s1 = live._session
    assert s1 is not None and s1.valid()
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.mesh.subdivide()
    bpy.context.view_layer.update()
    assert not s1.valid()
    n = len(colours(ob))
    swatches()[0].color = (0.9, 0.8, 0.7)  # table is stale (topology changed): edit dropped, truth shown
    assert not table.is_dirty() and len(colours(ob)) == n
    assert sum(e.count for e in table.peek().entries) == n
    # undo path: tick, push, tick, undo -> mesh restored, next tick opens a new session
    bpy.ops.ed.undo_push(message="a")
    base = colours(ob).copy()
    sw = swatches()[0]
    sw.color = (0.3, 0.3, 0.3)
    undo.flush()  # what the push timer does
    s2 = live._session
    bpy.ops.ed.undo()
    bpy.context.view_layer.update()
    ob = bpy.context.view_layer.objects.active  # undo invalidates old Python references
    assert (colours(ob) == base).all() and not s2.valid()
    table.get()
    swatches()[1].color = (0.6, 0.1, 0.1)
    assert live._session is not s2 and live._session.valid()


def test_outside_edit_before_tick_wins():
    ob = setup()
    bm = bmesh.from_edit_mesh(ob.data)
    lay = bm.loops.layers.color[LAYER]
    bm.faces.ensure_lookup_table()
    for l in bm.faces[0].loops:
        l[lay][0] = 0.0
    bmesh.update_edit_mesh(ob.data, loop_triangles=False, destructive=False)
    bpy.context.view_layer.update()
    mid = colours(ob).copy()
    swatches()[0].color = (0.2, 0.2, 0.2)  # swatch list is stale: this must not write
    assert (colours(ob) == mid).all()
    assert [u8(s) for s in swatches()] == [e.rgb for e in table.peek().entries]


def test_picker_drag_ticks_do_not_rescan():
    ob = setup()
    n = [0]
    table.rebuilt.append(lambda t: n.__setitem__(0, n[0] + 1))
    try:
        gen = table.generation()
        for i in range(20):
            tick(swatches()[4], (i * 6, 128, 51))
            table._on_quiet()
        assert n[0] == 0 and table.generation() == gen
    finally:
        table.rebuilt.pop()


def bucket(arr, rgb):
    return (arr[:, :3] == rgb).all(axis=1)


def test_outside_edit_right_after_own_write_is_seen():
    """The old 0.5 s window took any edit within it for ours. Now only the echo of the write itself is."""
    ob = setup()
    before = colours(ob)
    sw = swatches()[2]
    old = u8(sw)
    tick(sw, (10, 20, 30))  # our write and its echo
    gen, s = table.generation(), live._session
    bm = bmesh.from_edit_mesh(ob.data)  # an outside script recolours part of the same bucket immediately after
    lay = bm.loops.layers.color[LAYER]
    bm.faces.ensure_lookup_table()
    hit = next(f for f in bm.faces if tuple(round(x * 255) for x in f.loops[0][lay][:3]) == (10, 20, 30))
    for l in hit.loops:
        l[lay] = (1.0, 1.0, 1.0, l[lay][3])
    bmesh.update_edit_mesh(ob.data, loop_triangles=False, destructive=False)
    settle()
    assert table.generation() != gen and not s.valid(), "outside edit taken for our own echo"
    outside = colours(ob)
    sw.color = (0.5, 0.5, 0.5)  # next tick: stale swatches, so no write; truth shown instead
    assert (colours(ob) == outside).all()
    assert [u8(x) for x in swatches()] == [e.rgb for e in table.peek().entries]
    assert old not in [u8(x) for x in swatches()] and (outside[bucket(before, old)][:, :3] != old).all()


def test_undo_then_drag_same_swatch_at_once():
    """Ctrl+Z, then the picker of the same slot is used before any timer ran: the slot must already show the restored
    colour, and the drag must recolour exactly that colour. The undo's depsgraph echo counts as an outside change, so
    the first tick after it only shows the truth (rescan) and writes nothing; the next ones write."""
    ob = setup()
    base = colours(ob)
    bpy.ops.ed.undo_push(message="base")
    sw = swatches()[2]
    old = u8(sw)
    tick(sw, (10, 20, 30))
    undo.flush()  # what the push timer does
    quiet()  # picker closed; the list is rebuilt (slot 2 pinned with the new colour)
    assert u8(swatches()[2]) == (10, 20, 30)
    bpy.ops.ed.undo()
    ob = bpy.context.view_layer.objects.active
    assert (colours(ob) == base).all()
    # no settle / no timer: the swatches must already be right
    assert [u8(x) for x in swatches()] == [e.rgb for e in table.peek().entries] == [e.rgb for e in table.build().entries]
    assert u8(swatches()[2]) == old
    settle()
    tick(swatches()[2], (100, 0, 100))
    assert (colours(ob) == base).all() and u8(swatches()[2]) == old, "a tick on the stale table wrote"
    tick(swatches()[2], (200, 0, 200))
    want = base.copy()
    want[bucket(base, old), :3] = (200, 0, 200)
    assert (colours(ob) == want).all(), "the drag after undo edited another colour"


def test_topology_change_during_picker_session():
    ob = setup()
    sw = swatches()[3]
    old = u8(sw)
    n_old = bucket(colours(ob), old).sum()
    tick(sw, (9, 9, 9))
    s = live._session
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.mesh.subdivide()
    settle()
    assert not s.valid()
    after_sub = colours(ob)
    tick(swatches()[3], (8, 8, 8))  # stale: dropped, list rebuilt from the subdivided mesh
    assert (colours(ob) == after_sub).all() and not table.is_dirty()
    k = next(i for i, x in enumerate(swatches()) if u8(x) == (9, 9, 9))
    tick(swatches()[k], (7, 7, 7))  # a fresh session covers every corner of the colour, new ones included
    want = after_sub.copy()
    want[bucket(after_sub, (9, 9, 9)), :3] = (7, 7, 7)
    assert (colours(ob) == want).all() and bucket(after_sub, (9, 9, 9)).sum() > n_old


def test_live_edit_with_object_lacking_layer():
    ob = setup()
    bpy.ops.object.mode_set(mode='OBJECT')
    twin = ob.copy()
    twin.data = ob.data.copy()
    bare = bpy.data.objects.new("bare", bpy.data.meshes.new_from_object(ob))
    bare.data.color_attributes.remove(bare.data.color_attributes[LAYER])
    for o in (twin, bare):
        bpy.context.scene.collection.objects.link(o)
    for o in (ob, twin, bare):
        o.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    settle()
    t = table.get()
    assert len(t.scans) == 2 and t.skipped == ["bare"]
    befores = [colours(o) for o in (ob, twin)]
    bare_before = {a.name: vx.read_u8(bare, a.name) for a in bare.data.color_attributes}
    sw = swatches()[1]
    old = u8(sw)
    tick(sw, (1, 2, 3))
    gen = table.generation()
    tick(sw, (4, 5, 6))
    assert table.generation() == gen, "echo from two meshes taken for an outside edit"
    for o, b in zip((ob, twin), befores):
        want = b.copy()
        want[bucket(b, old), :3] = (4, 5, 6)
        assert (colours(o) == want).all(), o.name
    assert all((vx.read_u8(bare, n) == v).all() for n, v in bare_before.items())


def test_active_row_follows_the_selection():
    """v3.5.3's "Active Color": the colour of the selection after selecting (it needed Refresh), after Set Color and
    after Select By Color. Here: the colour with the most selected corners, kept while nothing is selected."""
    ob = setup()
    assert live.active_swatch(swatches()) == swatches()[0]  # nothing selected yet: the first swatch, as v3.5.3
    n, gen = [0], table.generation()
    table.rebuilt.append(lambda t: n.__setitem__(0, n[0] + 1))
    try:
        bpy.context.tool_settings.mesh_select_mode = (False, False, True)
        bpy.ops.mesh.select_random(ratio=0.2, seed=9)  # a selection tool: shading-only update
        settle()
        bm = bmesh.from_edit_mesh(ob.data)
        lay = bm.loops.layers.color[LAYER]
        tally = {}
        for f in bm.faces:
            if f.select:
                for l in f.loops:
                    c = tuple(round(x * 255) for x in l[lay][:3])
                    tally[c] = tally.get(c, 0) + 1
        want = max(tally, key=tally.get)
        assert table._sel_dirty
        table._on_quiet()  # the quiet timer: counts re-read, no rescan
        assert not table._sel_dirty and n[0] == 0 and table.generation() == gen
        assert u8(live.active_swatch(swatches())) == want
    finally:
        table.rebuilt.pop()
    bpy.ops.vertx_artist.set_color('EXEC_DEFAULT', color=(0.2, 0.4, 0.6))
    settle()
    table.get()
    assert u8(live.active_swatch(swatches())) == (51, 102, 153)
    key = next(e.key for e in table.peek().entries if e.rgb == (160, 160, 160))
    bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=key)
    settle()
    table.get()
    assert u8(live.active_swatch(swatches())) == (160, 160, 160)
    bpy.ops.mesh.select_all(action='DESELECT')
    settle()
    table.get()
    assert u8(live.active_swatch(swatches())) == (160, 160, 160)  # kept while nothing is selected



def test_active_row_shows_the_clicked_colour():
    """v3.5.3: after Select By Color the Active row shows the clicked colour, also when the selection has more corners
    of another one (vertex mode: the neighbours' colours; face mode: a Shift+click added to a selection). The next
    selection change moves it to the colour with the most selected corners again."""
    setup()
    act = lambda: u8(live.active_swatch(swatches()))
    bpy.context.tool_settings.mesh_select_mode = (True, False, False)
    bpy.ops.mesh.select_all(action='DESELECT')
    settle()
    key = table.pack(55, 49, 161)
    bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=key)
    settle()
    t = table.get()
    assert act() == (55, 49, 161) and live.top(t)[0] != key
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.mesh.select_all(action='DESELECT')
    bpy.ops.mesh.select_random(ratio=0.3, seed=2)
    settle()
    t = table.get()
    assert act() == table.unpack(live.top(t)[0])
    big, small = (f(t.entries, key=lambda e: e.count) for f in (max, min))
    bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=big.key)
    bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=small.key, additive=True)
    settle()
    t = table.get()
    assert act() == small.rgb and live.top(t)[0] == big.key
    bpy.ops.mesh.select_random(ratio=0.3, seed=3)
    settle()
    t = table.get()
    assert act() == table.unpack(live.top(t)[0])


def test_editing_the_active_swatch_keeps_the_row_on_it():
    """Nothing selected: the Active row stays on the swatch being edited, also once the list is re-sorted (an outside
    change ends the picker's pin; here a plain rescan). The first swatch before any selection; a clicked colour after
    deselecting."""
    ob = setup()
    act = lambda: u8(live.active_swatch(swatches()))
    bpy.ops.mesh.select_all(action='DESELECT')
    settle()
    table.get()
    first = live.active_swatch(swatches())
    assert first == swatches()[0]
    tick(first, (250, 1, 2))
    quiet()
    table.rescan(invalidate=True)
    assert act() == (250, 1, 2) and u8(swatches()[0]) != (250, 1, 2)  # re-sorted, still the Active one
    e = max(table.peek().entries, key=lambda e: e.count)
    bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=e.key)
    bpy.ops.mesh.select_all(action='DESELECT')
    settle()
    table.get()
    assert act() == e.rgb
    tick(live.active_swatch(swatches()), (3, 250, 4))
    quiet()
    table.rescan(invalidate=True)
    assert act() == (3, 250, 4)


def test_list_threshold_counts_shown_swatches():
    """List Above preference: the scrolling list replaces the grid above that many SHOWN colours; a pinned slot that
    leaves a spare, hidden entry must not count (it kept the list on screen at exactly the threshold). The list's
    default height is the grid of that many colours."""
    ui, p = vx.mod("ui"), vx.mod("prefs").get()
    setup()
    try:
        p.list_threshold, p.object_color_columns = 6, 4
        assert ui.list_rows(swatches()) == 2  # 7 colours > 6: list of ceil(6 / 4) rows
        tick(swatches()[6], u8(swatches()[0]))  # the last swatch dragged onto the first one's colour
        quiet()  # merged: 6 colours, the dragged slot pinned at 6, so slot 5 is a spare
        assert len(table.peek().entries) == 6 and len(swatches()) == 7 and 5 not in live.shown(swatches())
        assert ui.list_rows(swatches()) is None, "the spare slot was counted"
        p.list_threshold = 5
        assert ui.list_rows(swatches()) == 2
        p.object_color_columns = 2
        assert ui.list_rows(swatches()) == 3
    finally:
        p.list_threshold, p.object_color_columns = 60, 4


def test_dragged_swatch_back_in_hue_order_after_the_pin_ends():
    """A dragged swatch keeps its slot while its picker may be open (pinned), whatever its new hue; the next outside
    change (here a topology edit) ends the pin and the list is in hue order again."""
    setup()
    sw = swatches()[1]
    tick(sw, (200, 40, 220))  # purple: sorts after slot 1 by hue
    quiet()
    assert u8(swatches()[1]) == (200, 40, 220), "the pinned slot moved while its picker may be open"
    bpy.ops.mesh.select_all(action='DESELECT')
    bpy.ops.mesh.select_random(ratio=0.05, seed=3)
    bpy.ops.mesh.subdivide()
    settle()
    quiet()
    t = table.get()
    shown = [u8(s) for s in vx.shown_swatches()]
    assert shown == [e.rgb for e in t.entries] and len(shown) == len(swatches()), shown


def test_new_swatch_edit_right_after_a_merge_moves_both_colours():
    """Swatch A set to exactly swatch B's colour, then B edited before the rescan (within the freeze window): B's
    edit must move every corner of that colour, A's included, and nothing else."""
    ob = setup()
    before = colours(ob)
    a, b = u8(swatches()[2]), u8(swatches()[4])
    tick(swatches()[2], b)
    assert table.is_dirty()  # the rescan waits: our own write is recent
    tick(swatches()[4], (0, 0, 255))
    got = colours(ob)
    both = bucket(before, a) | bucket(before, b)
    assert (got[both][:, :3] == (0, 0, 255)).all(), "only B's old corners moved"
    assert (got[~both] == before[~both]).all()
    assert u8(swatches()[4]) == (0, 0, 255), "the slot under edit was refilled with another colour"


def test_merged_swatch_edit_after_rescan_moves_both_colours():
    """Drag A onto B's colour; once the rescan merged them, editing the merged swatch moves both colours' corners."""
    ob = setup()
    before = colours(ob)
    a, b = u8(swatches()[2]), u8(swatches()[4])
    tick(swatches()[2], b)
    quiet()
    assert len(table.peek().entries) == 6
    k = next(i for i in live.shown(swatches()) if u8(swatches()[i]) == b)
    swatches()[k].color = (0.0, 0.0, 1.0)
    got = colours(ob)
    both = bucket(before, a) | bucket(before, b)
    assert (got[both][:, :3] == (0, 0, 255)).all(), "merged swatch moved only part of its corners"
    assert (got[~both] == before[~both]).all()


def test_loading_a_file_drops_swatches_session_and_active_colour():
    setup()
    swatches()[2].color = (0.1, 0.1, 0.1)
    bpy.ops.mesh.select_all(action='SELECT')
    settle()
    table.get()
    assert live.active_swatch(swatches()) is not None and live._session is not None
    bpy.ops.wm.read_homefile(use_empty=True)  # a file that is not in Edit Mode
    assert not vx.shown_swatches(), "old swatches still listed after load"
    assert live._session is None and live.active_swatch(swatches()) is None and not table.peek().scans


def test_own_echo_is_consumed_before_leaving_edit_mode():
    """A write whose echo was still pending when Edit Mode is left must not eat the first outside edit after
    re-entry. Every way to leave Edit Mode is an operator, and Blender evaluates before each one: the echo is gone."""
    ob = setup()
    swatches()[2].color = (0.1, 0.2, 0.3)  # no settle
    assert table._pending
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.ops.object.mode_set(mode='EDIT')
    assert not table._pending
    settle()
    gen = table.generation()
    bm = bmesh.from_edit_mesh(ob.data)
    lay = bm.loops.layers.color[LAYER]
    bm.faces.ensure_lookup_table()
    for l in bm.faces[5].loops:
        l[lay] = (0.0, 1.0, 0.0, l[lay][3])
    bmesh.update_edit_mesh(ob.data, loop_triangles=False, destructive=False)
    settle()
    assert table.generation() != gen


def many_colours():
    """A grid with a random colour per corner (tens of thousands of colours), one common colour on a quarter."""
    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=120, y_subdivisions=120)
    ob = bpy.context.active_object
    me = ob.data
    bpy.ops.object.mode_set(mode='OBJECT')
    a = me.color_attributes.new(LAYER, 'BYTE_COLOR', 'CORNER')
    me.color_attributes.active_color = a
    n = len(me.loops)
    cols = np.random.default_rng(0).integers(0, 256, (n, 4)).astype(np.float32) / 255
    cols[: n // 4] = (0.5, 0.25, 0.75, 1.0)
    a.data.foreach_set("color_srgb", cols.ravel())
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.mesh.select_all(action='DESELECT')
    settle()
    return ob


def test_every_colour_has_a_swatch():
    """No cap (as v3.5.3): one swatch per colour, in hue order, quickly."""
    many_colours()
    t0 = time.perf_counter()
    t = table.get()
    dt = time.perf_counter() - t0
    shown = vx.shown_swatches()
    print(f"  {len(t.entries)} colours, {len(shown)} swatches, rescan + refill {dt:.3f} s")
    assert len(t.entries) > 10000 and [s.src for s in shown] == [e.key for e in t.entries] and dt < 1.0


def test_active_color_shows_a_rare_colour():
    """The selection's colour is the Active Color even when only one face has it, and editing it moves that face."""
    ob = many_colours()
    rare = (12, 34, 56)
    bm = bmesh.from_edit_mesh(ob.data)
    bm.faces.ensure_lookup_table()
    lay = bm.loops.layers.color[LAYER]
    face = bm.faces[len(bm.faces) - 7]  # one face with a colour nothing else has, far down the list
    for l in face.loops:
        l[lay] = (*(c / 255 for c in rare), 1.0)
    face.select_set(True)
    bmesh.update_edit_mesh(ob.data)
    settle()
    t = table.get()
    assert t.entry(table.pack(*rare)).count == 4 and len(t.entries) > 10000
    act = live.active_swatch(swatches())
    assert u8(act) == rare, (u8(act), rare)
    before = colours(ob)
    act.color = (0.0, 1.0, 0.0)
    after = colours(ob)
    hit = bucket(before, rare)
    assert hit.sum() == 4 and (after[hit][:, :3] == (0, 255, 0)).all() and (after[~hit] == before[~hit]).all()


def test_refill_from_tens_of_thousands_to_few_is_quick():
    """Reducing ~42,000 colours to a few (Reduce Colors) empties the swatch list at once, not one slot at a time
    (that took ~16 s); growing back (Ctrl+Z) stays quick too."""
    vx.reset_file()
    n = 42000
    rgb = np.random.default_rng(2).integers(0, 256, (n, 3)).astype(np.uint8)
    me = bpy.data.meshes.new("Big")
    me.from_pydata([(x, y, 0) for x in range(n + 1) for y in (0, 1)], [],
                   [(2 * i, 2 * i + 2, 2 * i + 3, 2 * i + 1) for i in range(n)])
    a = me.color_attributes.new("Color", 'BYTE_COLOR', 'CORNER')
    me.color_attributes.active_color = a
    ob = bpy.data.objects.new("Big", me)
    bpy.context.scene.collection.objects.link(ob)
    vx.activate(ob)
    for colours_now, size in ((rgb, None), (rgb // 128 * 128, 8), (rgb, None)):
        a.data.foreach_set("color_srgb", (np.repeat(np.c_[colours_now, np.full(n, 255)], 4, 0) / 255)
                           .astype(np.float32).ravel())
        me.update()
        table.mark_dirty(invalidate=True)
        t0 = time.perf_counter()
        table.get()
        took = time.perf_counter() - t0
        t = table.peek()
        assert len(swatches()) == len(t.entries) == (size or len(t.entries)) and took < 1.5, (len(t.entries), took)
        assert [u8(s) for s in swatches()] == [e.rgb for e in t.entries]
