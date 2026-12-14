"""Multi-object Edit Mode: each mesh on its own active colour layer; layer names switched off in the panel (stored on
the Scene) leave the swatches, Select By Color and the Active row, while Set Color and HSV Adjust still act on the
selection everywhere (headless)."""
import colorsys
import os
import tempfile

import bmesh
import bpy
import numpy as np
import vx

attrs = vx.mod("core.attrs")
table = vx.mod("core.table")
live = vx.mod("colors.live")
ui = vx.mod("ui")
SCRATCH = os.environ.get("VX_SCRATCH", os.path.join(tempfile.gettempdir(), "vx_layers"))

RED, WHITE, BLUE, GREEN, BLACK, GREY, YELLOW = ((220, 40, 40), (255, 255, 255), (40, 60, 220), (40, 200, 60),
                                                (0, 0, 0), (128, 128, 128), (240, 200, 30))


def cube(name, x, layers, mesh=None):
    """A cube (6 faces) at x; layers: [(name, data_type, six face colours)], the last one active. `mesh`: share it."""
    if mesh is None:
        mesh = bpy.data.meshes.new(name)
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1.0)
        bm.to_mesh(mesh)
        for lname, dt, faces in layers:
            a = mesh.color_attributes.new(lname, dt, 'CORNER')
            rgba = np.array([(*faces[p.index], 255) for p in mesh.polygons for _ in p.loop_indices], np.float32)
            a.data.foreach_set("color_srgb", (rgba / 255).ravel())
            mesh.color_attributes.active_color = a
    ob = bpy.data.objects.new(name, mesh)
    ob.location.x = x
    bpy.context.scene.collection.objects.link(ob)
    return ob


def build(new_file=True):
    """A: "Color"; B: "Paint" active ("Color" too, not active); C: a "Mask" layer whose white collides with the real
    whites of A and B; D: only a float layer; E: no layer; Twin / Twin 2: one mesh on "Color". All in Edit Mode.
    `new_file` False: in the current file, its objects removed (keeps the UI of a GUI test)."""
    if new_file:
        bpy.ops.wm.read_homefile(use_empty=True)
    else:
        vx.clear_scene()
    obs = {
        "A": cube("A", 0, [("Color", 'BYTE_COLOR', [RED, WHITE, RED, BLUE, WHITE, WHITE])]),
        "B": cube("B", 3, [("Color", 'BYTE_COLOR', [GREY] * 6),
                           ("Paint", 'BYTE_COLOR', [GREEN, WHITE, GREEN, GREEN, BLUE, WHITE])]),
        "C": cube("C", 6, [("Mask", 'BYTE_COLOR', [WHITE, BLACK, WHITE, BLACK, BLACK, WHITE])]),
        "D": cube("D", 9, [("Float", 'FLOAT_COLOR', [RED] * 6)]),
        "E": cube("E", 12, []),
        "Twin": cube("Twin", 0, [("Color", 'BYTE_COLOR', [YELLOW, RED, YELLOW, RED, YELLOW, RED])]),
    }
    obs["Twin 2"] = cube("Twin 2", 3, [], mesh=obs["Twin"].data)
    for ob in obs.values():
        ob.select_set(True)
    bpy.context.view_layer.objects.active = obs["A"]
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.mesh.select_all(action='DESELECT')
    settle()
    return obs


def settle():
    bpy.context.view_layer.update()


def own_layer(ob):
    a = ob.data.color_attributes.active_color
    return a.name if a is not None and a.data_type == 'BYTE_COLOR' and a.domain == 'CORNER' else None


def edited(obs):
    """One object per mesh in Edit Mode (no add-on code)."""
    out = {}
    for ob in obs.values():
        if ob.data.is_editmode and ob.mode == 'EDIT':
            out.setdefault(ob.data.as_pointer(), ob)
    return list(out.values())


def brute(objs, hidden=()):
    """{(r, g, b): [count, selected]} over each object's own active layer, straight from bmesh loops."""
    out = {}
    for ob in objs:
        layer = own_layer(ob)
        if layer is None or layer in hidden:
            continue
        bm = bmesh.from_edit_mesh(ob.data)
        lay = bm.loops.layers.color[layer]
        for f in bm.faces:
            for l in f.loops:
                e = out.setdefault(tuple(round(x * 255) for x in l[lay][:3]), [0, 0])
                e[0] += 1
                e[1] += int(f.select)
    return out


def face_rgb(ob, layer=None):
    """Colour of every face's first corner on a layer (the object's own active one by default)."""
    bm = bmesh.from_edit_mesh(ob.data)
    lay = bm.loops.layers.color[layer or own_layer(ob)]
    return [tuple(round(x * 255) for x in f.loops[0][lay][:3]) for f in bm.faces]


def select_faces(ob, which):
    bm = bmesh.from_edit_mesh(ob.data)
    for f in bm.faces:
        f.select_set(f.index in which)
    bmesh.update_edit_mesh(ob.data)


def toggle(name):
    assert 'FINISHED' in bpy.ops.vertx_artist.toggle_layer(name=name)


def check(obs, hidden=()):
    t = table.get()
    got = {e.rgb: [e.count, e.selected] for e in t.entries}
    want = brute(edited(obs), hidden)
    assert got == want, (got, want)
    return t


def test_each_mesh_on_its_own_layer():
    obs = build()
    t = check(obs)
    assert t.layers == {"Color": 2, "Paint": 1, "Mask": 1}, t.layers  # the twins' mesh counts once
    assert sorted(t.skipped) == ["D", "E"] and len(t.scans) == 4
    assert t.show_layers() and ui.show_layers()
    assert {table.unpack(e.key) for e in t.entries} >= {WHITE, BLACK, GREEN, YELLOW}
    # switching a non-active object's active layer updates the table by itself
    obs["B"].data.color_attributes.active_color_name = "Color"
    settle()
    assert table.is_dirty()
    t = check(obs)
    assert t.layers == {"Color": 3, "Mask": 1} and GREEN not in {e.rgb for e in t.entries}
    # an object leaving Edit Mode with the others: only edited meshes count
    bpy.ops.object.mode_set(mode='OBJECT')
    for ob in obs.values():
        ob.select_set(ob.name in ("A", "C"))
    bpy.ops.object.mode_set(mode='EDIT')
    settle()
    t = check(obs)
    assert t.layers == {"Color": 1, "Mask": 1} and not t.skipped


def test_single_layer_shows_no_list():
    obs = build()
    for name in ("C", "D", "E"):
        obs[name].select_set(False)
    obs["B"].data.color_attributes.active_color_name = "Color"
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.ops.object.mode_set(mode='EDIT')
    settle()
    t = check(obs)
    assert t.layers == {"Color": 3} and not t.show_layers() and not ui.show_layers()
    toggle("Color")  # the only layer switched off: the list must stay, or it could not be switched on again
    t = check(obs, hidden={"Color"})
    assert not t.entries and t.show_layers() and ui.show_layers()
    toggle("Color")
    assert not table.get().show_layers() and table.get().entries


def test_switched_off_layer_is_protected():
    obs = build()
    toggle("Mask")
    assert [i.name for i in bpy.context.scene.vertx_hidden_layers] == ["Mask"]
    t = check(obs, hidden={"Mask"})
    assert BLACK not in {e.rgb for e in t.entries}  # Mask's own colour: gone from the list
    mask_before = face_rgb(obs["C"])
    # the swatch of white (on A, B and the mask) recolours A and B only
    sw = next(s for s in bpy.context.window_manager.vertx_swatches if s.src == table.pack(*WHITE))
    sw.color = (0.5, 0.0, 0.5)
    settle()
    assert face_rgb(obs["C"]) == mask_before, "a switched-off layer was recoloured"
    assert face_rgb(obs["A"]) == [RED, (128, 0, 128), RED, BLUE, (128, 0, 128), (128, 0, 128)]
    # Select By Color on a colour the mask shares selects nothing on the mask
    bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=table.pack(*RED))
    assert not any(f.select for f in bmesh.from_edit_mesh(obs["C"].data).faces)
    assert [f.index for f in bmesh.from_edit_mesh(obs["A"].data).faces if f.select] == [0, 2]
    # the Active row ignores the mask: its selection (black, the largest) does not make black active
    bpy.ops.mesh.select_all(action='DESELECT')
    select_faces(obs["C"], {1, 3, 4})
    select_faces(obs["A"], {3})
    settle()
    table.get()
    assert tuple(round(c * 255) for c in live.active_swatch(bpy.context.window_manager.vertx_swatches).color) == BLUE
    # Set Color and HSV act on whatever is selected, the mask included, each on its own layer
    a_before, b_before = face_rgb(obs["A"]), face_rgb(obs["B"])
    assert 'FINISHED' in bpy.ops.vertx_artist.set_color('EXEC_DEFAULT', color=(0.2, 0.4, 0.6))
    assert face_rgb(obs["C"]) == [WHITE, (51, 102, 153), WHITE, (51, 102, 153), (51, 102, 153), WHITE]
    assert face_rgb(obs["A"]) == [c if i != 3 else (51, 102, 153) for i, c in enumerate(a_before)]
    assert face_rgb(obs["B"]) == b_before and face_rgb(obs["B"], "Color") == [GREY] * 6
    select_faces(obs["B"], {0, 1})
    settle()
    before = {n: face_rgb(obs[n]) for n in ("A", "B", "C")}
    assert 'FINISHED' in bpy.ops.vertx_artist.adjust_hsv('EXEC_DEFAULT', hue_change=90, value_change=-10)
    sel = {"A": {3}, "B": {0, 1}, "C": {1, 3, 4}}
    for n in ("A", "B", "C"):
        want = []
        for i, c in enumerate(before[n]):
            if i in sel[n]:
                h, s, v = colorsys.rgb_to_hsv(*(np.array(c, np.float32) * np.float32(1 / 255)).tolist())  # as v3.5.3
                c = tuple(attrs.to_u8(colorsys.hsv_to_rgb((h + 0.25) % 1, s, max(0, v - 0.1))).tolist())
            want.append(c)
        assert face_rgb(obs[n]) == want, n
    check(obs, hidden={"Mask"})


def test_toggles_saved_in_the_file_and_kept_by_undo():
    obs = build()
    toggle("Mask")
    bpy.ops.ed.undo_push(message="base")
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.vertx_artist.set_color('EXEC_DEFAULT', color=(0.0, 0.0, 1.0))
    bpy.ops.ed.undo_push(message="set")
    bpy.ops.ed.undo()
    settle()
    assert table.hidden_layers() == {"Mask"}
    check(obs, hidden={"Mask"})
    os.makedirs(SCRATCH, exist_ok=True)
    path = os.path.join(SCRATCH, "layers_saved.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
    bpy.ops.wm.read_homefile(use_empty=True)
    assert table.hidden_layers() == frozenset()  # per file: a new file starts with every layer on
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    assert table.hidden_layers() == {"Mask"}
    t = table.get()
    assert t.hidden == {"Mask"} and BLACK not in {e.rgb for e in t.entries}
    check({o.name: o for o in bpy.data.objects}, hidden={"Mask"})


def test_stale_names_are_dropped():
    build()
    hidden = bpy.context.scene.vertx_hidden_layers
    hidden.add().name = "Gone"  # a layer switched off, then renamed / deleted
    settle()
    t = table.get()
    assert t.hidden == set() and len(t.entries) > 0, "a name no mesh uses must change nothing"
    toggle("Mask")
    assert [i.name for i in hidden] == ["Mask"], "toggling keeps only names some mesh of the file still has"
    bpy.data.objects["C"].data.color_attributes["Mask"].name = "Mask 2"  # renamed while off: listed again
    settle()
    t = table.get()
    assert t.hidden == set() and BLACK in {e.rgb for e in t.entries}


def test_first_run_buttons_fix_each_mesh_in_the_same_case():
    obs = build()
    for ob in obs.values():
        ob.select_set(ob.name in ("A", "D", "E"))
    bpy.context.view_layer.objects.active = obs["E"]
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.ops.object.mode_set(mode='EDIT')
    a_layers = [a.name for a in obs["A"].data.color_attributes]
    assert bpy.ops.vertx_artist.add_color_layer.poll() and bpy.ops.vertx_artist.convert_color_layer.poll()
    assert 'FINISHED' in bpy.ops.vertx_artist.add_color_layer()
    assert [a.name for a in obs["E"].data.color_attributes] == ["Color"]
    assert [a.name for a in obs["A"].data.color_attributes] == a_layers  # had a usable layer: untouched
    assert own_layer(obs["D"]) is None  # a float layer is Convert's case, not Add's
    assert not bpy.ops.vertx_artist.add_color_layer.poll()
    assert 'FINISHED' in bpy.ops.vertx_artist.convert_color_layer()  # E (active) is usable now: from the skip line
    assert own_layer(obs["D"]) == "Float" and face_rgb(obs["D"]) == [RED] * 6
    settle()
    t = check(obs)
    assert not t.skipped and t.layers == {"Color": 2, "Float": 1}


def test_skip_line_fixes_others_when_the_active_object_is_fine():
    """Active object usable, others not: the skip line's buttons (the operators' polls no longer need the active
    object in their case) fix exactly those objects."""
    obs = build()  # A (usable) active; D float, E none
    a_layers = [a.name for a in obs["A"].data.color_attributes]
    assert sorted(table.get().skipped) == ["D", "E"]
    assert bpy.ops.vertx_artist.add_color_layer.poll() and bpy.ops.vertx_artist.convert_color_layer.poll()
    assert 'FINISHED' in bpy.ops.vertx_artist.add_color_layer()
    assert 'FINISHED' in bpy.ops.vertx_artist.convert_color_layer()
    assert [a.name for a in obs["E"].data.color_attributes] == ["Color"] and own_layer(obs["D"]) == "Float"
    assert [a.name for a in obs["A"].data.color_attributes] == a_layers
    settle()
    assert not table.get().skipped
    assert not bpy.ops.vertx_artist.add_color_layer.poll() and not bpy.ops.vertx_artist.convert_color_layer.poll()


def test_skipped_objects_reported_only_when_their_selection_is_left_alone():
    """Select By Color (a swatch click) never repeats the panel's skip line. Set Color and HSV Adjust report an object
    without a usable layer only if something is selected on it (the owner set a colour on a mesh with a layer and was
    told about an unselected one that needed converting)."""
    ops = vx.mod("colors.ops")
    obs = build()  # A, B, C usable; D float, E no layer
    calls = []
    real = ops.warn_skipped
    ops.warn_skipped = lambda op: calls.append(op.bl_idname)
    try:
        bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=table.get().entries[0].key)
        assert calls == [], calls
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.vertx_artist.adjust_hsv('EXEC_DEFAULT', hue_change=10)
        bpy.ops.vertx_artist.set_color('EXEC_DEFAULT', color=(0.5, 0.5, 0.5))
        assert calls == ["VERTX_ARTIST_OT_adjust_hsv", "VERTX_ARTIST_OT_set_color"], calls
    finally:
        ops.warn_skipped = real
    assert sorted(ops.selected_skipped()) == ["D", "E"]  # everything selected
    select_faces(obs["D"], [])
    assert ops.selected_skipped() == ["E"]
    bpy.ops.mesh.select_all(action='DESELECT')
    select_faces(obs["A"], [0, 1])
    assert ops.selected_skipped() == []  # only a usable mesh is selected: nothing to report


def test_select_by_color_tolerance_reaches_objects_without_the_exact_color():
    """HSV Tolerance / Ignore flags select matching shades on every listed object, also one that lacks the exact
    clicked colour (v3.5.3 skipped such objects)."""
    bpy.ops.wm.read_homefile(use_empty=True)
    dark = (165, 30, 30)  # exactly RED's hue and saturation, three quarters of its value
    a = cube("A", 0, [("Color", 'BYTE_COLOR', [RED, BLUE, BLUE, BLUE, BLUE, BLUE])])
    b = cube("B", 3, [("Color", 'BYTE_COLOR', [dark, dark, GREEN, GREEN, GREEN, GREEN])])
    for ob in (a, b):
        ob.select_set(True)
    bpy.context.view_layer.objects.active = a
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.mesh.select_all(action='DESELECT')
    settle()
    count = lambda ob: sum(f.select for f in bmesh.from_edit_mesh(ob.data).faces)
    key = table.pack(*RED)
    bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=key)
    assert (count(a), count(b)) == (1, 0)  # exact colour: only A has it
    bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=key, ignore_value=True)
    assert (count(a), count(b)) == (1, 2)
    bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=key, hsv_tolerance=0.25)  # value differs by 0.22; blue and green are further off in hue
    assert (count(a), count(b)) == (1, 2)
