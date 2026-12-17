"""Palettes: storage on Palette datablocks (ours only, local only), panel order and moves, the colour operators, the
files (.ccb, .gpl, .colors: fixtures in tests/fixtures; round trips; v3.5.3's file defects not copied), the check mark
(Set Color's work in Edit Mode, Object Mode, on gradient stops) and the panel drawing in both display modes.

References are written out here (bytes by hand), never taken from the add-on's own conversion."""
import os
import tempfile
from types import SimpleNamespace

import bmesh
import bpy
import numpy as np
import vx
from test_gradients import _middle_point, _select, gradient_scene, stop_op

model = vx.mod("palettes.model")
formats = vx.mod("palettes.formats")
pops = vx.mod("palettes.ops")
ui_palettes = vx.mod("ui.palettes")
FIX = os.path.join(vx.ROOT, "tests", "fixtures")


def fresh():
    vx.reset_file()
    for p in list(bpy.data.palettes):
        bpy.data.palettes.remove(p)


def names():
    return [p.name for p in model.palettes()]


def colours(p):
    return [(c.name, tuple(round(x, 6) for x in c.color)) for c in p.vertx.colors]


def tmp(name):
    return os.path.join(tempfile.mkdtemp(prefix="vx_pal_"), name)


# --- storage and order ------------------------------------------------------------------------------------------------

def test_create_makes_ours_with_a_fake_user_at_the_end():
    fresh()
    assert bpy.ops.vertx_artist.create_palette() == {'FINISHED'}
    assert bpy.ops.vertx_artist.create_palette() == {'FINISHED'}
    assert bpy.ops.vertx_artist.create_palette(name="Skin") == {'FINISHED'}
    assert names() == ["New Palette", "New Palette.001", "Skin"], names()
    for k, p in enumerate(model.palettes()):
        assert p.vertx.is_vertx and p.use_fake_user and p.vertx.order == k and len(p.colors) == 0


def test_paint_and_linked_palettes_are_not_shown():
    """A palette made by a paint mode (not ours) and a linked one of ours are left out; get() finds only the local
    palette even when a linked one has the same name."""
    fresh()
    lib = model.new("Shared")
    lib.vertx.colors.add().color = (1, 0, 0)
    path = tmp("lib.blend")
    bpy.data.libraries.write(path, {lib})
    bpy.data.palettes.remove(lib)
    with bpy.data.libraries.load(path, link=True) as (src, dst):
        dst.palettes = ["Shared"]
    linked = dst.palettes[0]
    assert linked.library is not None and linked.vertx.is_vertx
    bpy.data.palettes.new("Paint Palette")
    assert names() == [] and model.get("Shared") is None
    local = model.new("Shared")
    assert names() == ["Shared"] and model.get("Shared") == local and local.library is None
    assert bpy.ops.vertx_artist.remove_palette(palette="Shared") == {'FINISHED'}
    assert linked.name == "Shared" and linked.library is not None and names() == []


def test_move_swaps_neighbours_and_renumbers():
    fresh()
    a, b, c = (model.new(n) for n in "ABC")
    assert bpy.ops.vertx_artist.move_palette(palette="C", direction=-1) == {'FINISHED'}
    assert names() == ["A", "C", "B"]
    assert bpy.ops.vertx_artist.move_palette(palette="A", direction=-1) == {'CANCELLED'}  # first already
    assert bpy.ops.vertx_artist.move_palette(palette="B", direction=1) == {'CANCELLED'}  # last already
    assert [p.vertx.order for p in model.palettes()] == [0, 1, 2]


def test_duplicate_orders_after_append_still_move():
    """Palettes appended from another file can bring orders the file already has: sorted by name among equals, and a
    move numbers them all again, so it is never stuck."""
    fresh()
    for n in "ABC":
        model.new(n).vertx.order = 0
    assert names() == ["A", "B", "C"]
    assert bpy.ops.vertx_artist.move_palette(palette="B", direction=-1) == {'FINISHED'}
    assert names() == ["B", "A", "C"] and [p.vertx.order for p in model.palettes()] == [0, 1, 2]
    p = model.new("D")
    assert p.vertx.order == 3 and names()[-1] == "D"


def test_appended_palettes_keep_their_colours():
    fresh()
    p = model.new("Appended")
    model.fill(p, [("Red", (1, 0, 0)), ("", (0.2, 0.4, 0.6))])
    path = tmp("src.blend")
    bpy.data.libraries.write(path, {p})
    bpy.data.palettes.remove(p)
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        dst.palettes = ["Appended"]
    assert names() == ["Appended"] and colours(model.get("Appended")) == [("Red", (1, 0, 0)), ("", (0.2, 0.4, 0.6))]


def test_an_appended_palette_survives_a_save():
    """File > Append clears the fake user; the save puts it back, or the palette (no users) would be dropped."""
    fresh()
    p = model.new("Appended")
    model.fill(p, [("Red", (1, 0, 0))])
    src = tmp("src.blend")
    bpy.data.libraries.write(src, {p}, fake_user=True)
    bpy.data.palettes.remove(p)
    bpy.ops.wm.append(directory=os.path.join(src, "Palette") + os.sep, filename="Appended")
    assert names() == ["Appended"] and not model.get("Appended").use_fake_user
    path = tmp("saved.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    assert names() == ["Appended"] and colours(model.get("Appended")) == [("Red", (1, 0, 0))]


def test_survive_save_and_reload_in_every_scene():
    """File-wide: every scene lists the same palettes; a reload keeps them (fake user)."""
    fresh()
    bpy.ops.vertx_artist.create_palette(name="Kept")
    bpy.ops.scene.new(type='NEW')
    assert names() == ["Kept"]
    path = tmp("saved.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    assert names() == ["Kept"] and len(bpy.data.scenes) == 2


# --- colour operators -------------------------------------------------------------------------------------------------

def test_colour_add_remove_move():
    """Add: a white "Color" below the active row, made active (v3.5.3); remove clamps the active row; move moves the
    active row and follows it."""
    fresh()
    p = model.new("P")
    model.fill(p, [("a", (1, 0, 0)), ("b", (0, 1, 0))])
    op = bpy.ops.vertx_artist
    assert op.add_palette_color(palette="P") == {'FINISHED'}
    assert [c.name for c in p.vertx.colors] == ["a", "Color", "b"] and p.vertx.index == 1
    assert tuple(p.vertx.colors[1].color) == (1, 1, 1)
    assert op.move_palette_color(palette="P", direction=1) == {'FINISHED'}
    assert [c.name for c in p.vertx.colors] == ["a", "b", "Color"] and p.vertx.index == 2
    assert op.move_palette_color(palette="P", direction=1) == {'CANCELLED'}
    assert op.remove_palette_color(palette="P") == {'FINISHED'}
    assert [c.name for c in p.vertx.colors] == ["a", "b"] and p.vertx.index == 1
    op.remove_palette_color(palette="P")
    op.remove_palette_color(palette="P")
    assert len(p.vertx.colors) == 0 and p.vertx.index == 0
    assert op.remove_palette_color(palette="P") == {'CANCELLED'}
    assert op.add_palette_color(palette="P") == {'FINISHED'} and p.vertx.index == 0
    assert op.add_palette_color(palette="Gone") == {'CANCELLED'}


def test_move_keeps_every_property_of_a_colour():
    """A property another add-on registers on the colour class travels with a move."""
    fresh()
    cls = model.VertXPaletteColor
    cls.extra = bpy.props.IntProperty()
    try:
        p = model.new("P")
        model.fill(p, [("a", (1, 0, 0)), ("b", (0, 1, 0))])
        p.vertx.colors[0].extra = 7
        bpy.ops.vertx_artist.move_palette_color(palette="P", direction=1)
        assert [(c.name, c.extra) for c in p.vertx.colors] == [("b", 0), ("a", 7)]
    finally:
        del cls.extra


def test_names_are_free_text():
    """Colour names are kept as typed: duplicates, a palette's name, empty (v3.5.3 made them unique)."""
    fresh()
    p = model.new("P")
    for n in ("Red", "Red", "P", ""):
        p.vertx.colors.add().name = n
    assert [c.name for c in p.vertx.colors] == ["Red", "Red", "P", ""]


# --- files ------------------------------------------------------------------------------------------------------------

CCB = [("Sky Blue", (0.2, 0.4, 0.6)), ("Red", (1.0, 0.0, 0.0)), ("", (0.0, 0.0, 0.0)),
       ("Light grey 70 %", (0.7, 0.7, 0.7))]
GPL = [("Red", (1.0, 0.0, 0.0)), ("Sky blue two", (0.0, round(128 / 255, 6), 1.0)),
       ("", (0.2, 0.4, 0.6)), ("Grey 200", (round(200 / 255, 6),) * 3)]
COLORS = [("Brick red", (0.8, 0.2, 0.1)), ("", (0.0, 0.5, 1.0)), ("Žltá", (1.0, 0.9, 0.0))]


def imported(path):
    before = set(bpy.data.palettes)
    assert bpy.ops.vertx_artist.import_palette(filepath=path) == {'FINISHED'}
    return (set(bpy.data.palettes) - before).pop()


def test_import_ccb_names_with_spaces_empty_and_blank_lines():
    fresh()
    p = imported(os.path.join(FIX, "palette_sample.ccb"))
    assert p.name == "palette sample" and colours(p) == CCB, colours(p)


def test_import_gpl():
    fresh()
    p = imported(os.path.join(FIX, "palette_sample.gpl"))
    assert colours(p) == GPL, colours(p)


def test_import_colors_utf8_after_the_first_nine():
    """Unity's preset library: the presets after the first nine (the owner's verification samples, skipped as in
    v3.5.3), a name with non-ASCII letters, an empty name. A file of nine presets imports empty."""
    fresh()
    p = imported(os.path.join(FIX, "palette_sample.colors"))
    assert colours(p) == COLORS, colours(p)
    text = open(os.path.join(FIX, "palette_sample.colors"), encoding="utf-8").read()
    nine = tmp("nine.colors")
    with open(nine, "w", encoding="utf-8") as f:
        f.write(text[:text.index("  - m_Name: Brick red")])
    assert colours(imported(nine)) == []


def test_import_adds_at_the_end_and_dots_in_the_file_name():
    fresh()
    model.new("First")
    path = tmp("my.cool_palette.gpl")
    with open(path, "w") as f:
        f.write("GIMP Palette\n1 2 3 x\n")
    p = imported(path)
    assert names() == ["First", "my.cool palette"] and p.vertx.order == 1


def test_unreadable_files_report_an_error():
    """A file that cannot be read: an error report (bpy.ops raises it as RuntimeError), no traceback, no palette."""
    fresh()
    bad = {"bad.gpl": "GIMP Palette\n12 x 3 name\n", "short.gpl": "GIMP Palette\n12\n", "bad.colors": None,
           "bad.ccb": None, "missing.gpl": None, "plain.txt": "1 2 3\n"}
    d = tempfile.mkdtemp(prefix="vx_pal_")
    for name, text in bad.items():
        path = os.path.join(d, name)
        if name == "bad.colors":
            open(path, "wb").write(b"- m_Name: \xff\xfe\n")  # not UTF-8
        elif name == "bad.ccb":
            open(path, "wb").write(b"\x00\xd8 not utf-16")
        elif text is not None:
            open(path, "w").write(text)
        try:
            bpy.ops.vertx_artist.import_palette(filepath=path)
        except RuntimeError as e:
            assert "Cannot read" in str(e), (name, e)
        else:
            raise AssertionError(f"{name}: no error")
    assert names() == []


def test_replace_in_place_keeps_the_datablock_and_its_place():
    fresh()
    a, b, c = (model.new(n) for n in "ABC")
    b.vertx.colors.add()
    uid = b.session_uid
    assert bpy.ops.vertx_artist.import_palette(filepath=os.path.join(FIX, "palette_sample.gpl"), palette="B") == {
        'FINISHED'}
    assert names() == ["A", "palette sample", "C"], names()
    p = model.get("palette sample")
    assert p.session_uid == uid and p.vertx.order == 1 and colours(p) == GPL and p.vertx.index == 0
    assert len(bpy.data.palettes) == 3


def export(p, fmt, path):
    assert bpy.ops.vertx_artist.export_palette(palette=p.name, format=fmt, filepath=path) == {'FINISHED'}
    return path


def test_round_trips():
    """Export then import gives the same colours and names: .ccb exactly (6 decimals), .gpl as bytes."""
    fresh()
    src = model.new("Trip")
    model.fill(src, CCB + [("tab\tin name", (0.5, 0.25, 1.0))])
    back = imported(export(src, 'CCB', tmp("trip.ccb")))
    assert colours(back) == colours(src), colours(back)
    back = imported(export(src, 'GPL', tmp("trip.gpl")))
    assert [c.name for c in back.vertx.colors] == [c.name for c in src.vertx.colors]
    got = np.rint(np.array([c.color for c in back.vertx.colors]) * 255).astype(int)
    want = [(51, 102, 153), (255, 0, 0), (0, 0, 0), (179, 179, 179), (128, 64, 255)]
    assert got.tolist() == [list(w) for w in want], got.tolist()


def test_gpl_export_rounds_bytes_as_blender():
    """0.7 -> 179 (Blender's byte; v3.5.3 truncated to 178), and the file's lines."""
    fresh()
    p = model.new("Grey")
    model.fill(p, [("Light grey", (0.7, 0.7, 0.7)), ("", (0.9, 0.0, 1.0))])
    text = open(export(p, 'GPL', tmp("grey.gpl")), encoding="utf-8").read()
    assert text == "GIMP Palette\nName: Grey\nColumns: 0\n179 179 179 Light grey\n230 0 255 \n", repr(text)


def test_ccb_export_layout():
    fresh()
    p = model.new("C")
    model.fill(p, [("Sky Blue", (0.2, 0.4, 0.6))])
    lines = open(export(p, 'CCB', tmp("c.ccb")), encoding="utf-16").read().splitlines()
    assert len(lines) == 26 and lines[24] == "1" and lines[25] == "0.200000 0.400000 0.600000 1.000000 Sky Blue"
    assert lines[:24] == open(formats.CCB_HEADER, encoding="utf-8").read().splitlines()


def test_export_keeps_a_typed_file_name():
    """The file browser's check only puts the format's extension on a typed name (v3.5.3 put the palette's name back
    on every change); the popup and the export push no undo step."""
    op = SimpleNamespace(format='GPL', filepath="/somewhere/mine", check_extension=True)
    pops.VERTX_OT_palette_export.check(op, bpy.context)
    assert op.filepath == "/somewhere/mine.gpl", op.filepath
    for cls in (pops.VERTX_OT_palette_export, pops.VERTX_OT_palette_export_menu):
        assert 'UNDO' not in getattr(cls, "bl_options", set()), cls


def test_the_offered_file_name_is_the_palettes_name():
    """Spaces, dots and accents stay; only what a file name cannot hold is replaced."""
    for name, want in (("Export Me", "Export Me"), ("Žltá farba.001", "Žltá farba.001"), ("Skin/Warm", "Skin_Warm")):
        assert formats.file_name(name) == want, formats.file_name(name)


def test_import_gpl_with_a_byte_order_mark():
    fresh()
    path = tmp("bom.gpl")
    with open(path, "w", encoding="utf-8-sig") as f:
        f.write("GIMP Palette\n255 0 0 Red\n")
    assert colours(imported(path)) == [("Red", (1, 0, 0))]


# --- the check mark ---------------------------------------------------------------------------------------------------

BASE = np.repeat(np.array([(10, 20, 30, 40), (200, 100, 50, 77)], np.uint8), 128, axis=0)


def palette_of(*rgbs):
    p = model.new("Apply")
    model.fill(p, [(str(k), c) for k, c in enumerate(rgbs)])
    return p


def test_apply_in_edit_mode_on_the_selection():
    fresh()
    p = palette_of((0.2, 0.4, 0.6), (1.0, 0.0, 0.0))
    ob = vx.strip("S", {"Paint": BASE})
    vx.activate(ob)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bm = bmesh.from_edit_mesh(ob.data)
    for f in bm.faces:
        f.select_set(f.index < 10)
    bmesh.update_edit_mesh(ob.data)
    assert bpy.ops.vertx_artist.palette_apply(palette="Apply", index=1) == {'FINISHED'}
    bpy.ops.object.mode_set(mode='OBJECT')
    got = vx.read_u8(ob, "Paint")
    want = BASE.copy()
    want[:40, :3] = (255, 0, 0)  # 10 faces, 4 corners each; alpha kept
    assert (got == want).all()
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='DESELECT')
    assert bpy.ops.vertx_artist.palette_apply(palette="Apply", index=0) == {'CANCELLED'}  # "Nothing selected"
    assert bpy.ops.vertx_artist.palette_apply(palette="Apply", index=5) == {'CANCELLED'}
    assert bpy.ops.vertx_artist.palette_apply(palette="Nope", index=0) == {'CANCELLED'}


def test_apply_in_object_mode_on_whole_objects():
    fresh()
    p = palette_of((0.2, 0.4, 0.6))
    a = vx.strip("A", {"Paint": BASE})
    b = vx.strip("B", {"Paint": BASE})
    vx.activate(a)
    bpy.context.view_layer.update()
    assert bpy.ops.vertx_artist.palette_apply(palette="Apply", index=0) == {'FINISHED'}
    want = BASE.copy()
    want[:, :3] = (51, 102, 153)
    assert (vx.read_u8(a, "Paint") == want).all() and (vx.read_u8(b, "Paint") == BASE).all()
    for o in (a, b):
        o.select_set(False)
    assert not bpy.ops.vertx_artist.set_color.poll()  # nothing selected: the panel greys the check marks by this


def test_apply_on_selected_pinned_stops():
    ob, ng, gob = gradient_scene()
    for p in list(bpy.data.palettes):
        bpy.data.palettes.remove(p)
    palette_of((0.2, 0.4, 0.6))
    g = gob.vertx_gradient
    mid = _middle_point(gob)
    _select(gob, {mid})
    assert stop_op("stop_pin", gob) == {'FINISHED'}
    before = [tuple(s.color) for s in g.stops]
    _select(gob, {mid})
    assert bpy.ops.vertx_artist.palette_apply(palette="Apply", index=0) == {'FINISHED'}
    after = [tuple(s.color) for s in g.stops]
    assert np.allclose(after[1], (0.2, 0.4, 0.6)) and after[0] == before[0] and after[2] == before[2], after
    _select(gob, set())
    assert bpy.ops.vertx_artist.palette_apply(palette="Apply", index=0) == {'CANCELLED'}  # "No pinned stop selected"


# --- the panel --------------------------------------------------------------------------------------------------------

class Layout:
    """Records the operators and properties a draw function asks for (no UI in background mode)."""

    def __init__(self, log):
        self.log = log
        self.enabled = True

    def __getattr__(self, name):
        def call(*args, **kw):
            if name == "operator":
                self.log.append(args[0])
                return SimpleNamespace()
            if name == "prop":
                self.log.append(f"prop {args[1]}")
            if name == "template_list":
                self.log.append(f"list {args[1]}")
            return Layout(self.log)
        return call


def test_panel_draws_in_both_display_modes():
    """List view (Color Grid Columns 1): a list per palette with its own list id; grid: a colour and a tick per colour.
    Both: name, Import, Export, Remove, the arrows; Import Palette and Create Palette below."""
    fresh()
    a, b = palette_of((1, 0, 0), (0, 1, 0)), model.new("Other")
    pr = vx.mod("prefs").get()
    for cols in (1, 3):
        pr.color_grid_columns = cols
        log = []
        ui_palettes.draw_palettes(Layout(log), bpy.context)
        assert log.count("vertx_artist.rename_palette") == 2 and log[-2:] == ["vertx_artist.import_palette",
                                                                              "vertx_artist.create_palette"], log
        for idname in ("import_palette", "export_palettes", "remove_palette", "move_palette"):
            assert log.count("vertx_artist." + idname) == (3 if idname == "import_palette" else
                                                           4 if idname == "move_palette" else 2), (idname, log)
        if cols == 1:
            assert [x for x in log if x.startswith("list")] == [f"list {a.session_uid}", f"list {b.session_uid}"]
            assert log.count("vertx_artist.add_palette_color") == 2
        else:
            assert log.count("vertx_artist.palette_apply") == 2 and log.count("prop color") == 2
    pr.color_grid_columns = 1
