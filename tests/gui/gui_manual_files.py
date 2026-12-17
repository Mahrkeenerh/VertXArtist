"""Every manual test file (tests/manual/m*/*.blend) opens with its own UI: attribute colours shown, the tool region wide;
the M1 files in Edit Mode with the colour panel drawing without errors, the M2 files (m2_*) in their README's mode with
the Properties editor on the Object Data tab and the Effects panel drawing without errors. Also: mixed-corner counts in
the README = what the operator selects. The M3 and M4 files (m3_*, m4_*) as the M2 files, with the Color Layers panel
drawing too. The M5 files (m5_*) hold palettes (no other file does), drawn without errors, in Edit Mode or Object Mode;
m5_c as the M4 gradient file. The M6 files (m6_*): m6_b in Edit Mode, the others in Object Mode; the README numbers
of m6_a = what Clean Up and Flatten leave. The M7 files (m7_*) as the M2 files, m7_d in Edit Mode. One screenshot per
file."""
import importlib.util
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

# run_all: TOOLS only (the manual files are saved with the tool region layout)

MANUAL = os.path.join(vx.ROOT, "tests", "manual")
spec = importlib.util.spec_from_file_location("vx_manual_make", os.path.join(MANUAL, "make.py"))
make = importlib.util.module_from_spec(spec)
spec.loader.exec_module(make)  # (its generator only runs as __main__)


def scenario():
    load_addon()
    vx.mod("prefs").get().panel_location = 'TOOLS'
    draws, errors = watch_draws()
    effect_draws, effect_errors = show_effects_panel()
    panel = vx.mod("ui.layers").VERTX_PT_color_layers
    layer_draws, layer_errors, draw = [0], [], panel.draw

    def counted(self, context):
        layer_draws[0] += 1
        try:
            draw(self, context)
        except Exception:
            layer_errors.append(traceback.format_exc())
            raise
    panel.draw = counted
    for name, _ in make.SCENARIOS:
        bpy.ops.wm.open_mainfile(filepath=os.path.join(MANUAL, make.folder(name), name + ".blend"))  # with its UI
        yield from drawn("viewport", f"{name} drawn")
        yield from wait_settled()
        m2 = name.startswith(("m2_", "m3_", "m4_", "m7_")) or name == "m5_c_gradient_stops"
        edit = (not m2 and name not in ("m5_b_object_mode", "m5_e_two_scenes", "m6_a_presets", "m6_c_color_space",
                                         "m6_d_channels_and_meshes")) or name in (
            "m2_f_selection_masks", "m2_h_tools_with_effects", "m2_i_heavy_effects", "m3_b_channel_tags",
            "m3_f_mask_channels", "m3_h_two_channels", "m4_f_gradient_set_color", "m5_c_gradient_stops",
            "m7_d_edit_mode")
        draws[0] = effect_draws[0] = layer_draws[0] = 0
        if edit:
            yield from drawn()  # (redraws every area)
        area = view3d()
        t = region(area, 'TOOLS')
        sh = area.spaces.active.shading
        assert bpy.context.mode == ('EDIT_MESH' if edit else 'OBJECT'), name
        assert sh.type == 'SOLID' and sh.color_type == ('MATERIAL' if name == "d_bare_mesh" else 'VERTEX'), name
        assert abs(t.width - TOOLS_WIDTH) <= 2, (name, t.width)  # the width harness.LAYOUT was measured at
        stats = name in ("c_mixed_corners", "m2_f_selection_masks", "m3_f_mask_channels")
        assert sh.type == 'SOLID' and area.spaces.active.overlay.show_stats == stats, name
        assert (draws[0] > 0 or not edit) and not errors, (name, draws[0], errors[:1])
        assert bool(vx.mod("palettes.model").palettes()) == name.startswith("m5_"), name
        if m2:
            props = next(a for a in win().screen.areas if a.type == 'PROPERTIES')
            assert props.spaces.active.context == 'DATA', name
            props.tag_redraw()
            yield from wait_until(lambda: effect_draws[0] > 0, f"{name}: the Effects panel drawn")
            assert not effect_errors, (name, effect_errors[:1])
            if name.startswith(("m3_", "m4_")) and name != "m4_f_gradient_set_color":  # (no Color Layers on a path)
                yield from wait_until(lambda: layer_draws[0] > 0, f"{name}: the Color Layers panel drawn")
                assert not layer_errors, (name, layer_errors[:1])
        print(name, "ok:", shot("manual_" + name), flush=True)
        if name == "c_mixed_corners":
            check_mixed()
            yield from wait_settled()
        if name == "b_shade_families":
            check_families()
            yield from wait_settled()
        if name == "f_multi_object":
            check_multi()
            yield from wait_settled()
        if name == "e_wrong_types":
            check_wrong_types()
            yield from wait_settled()
        if name == "m6_a_presets":
            check_presets()
            yield from wait_settled()


def check_presets():
    """README numbers of m6_a_presets = the colours Clean Up and Flatten leave."""
    import re
    text = open(os.path.join(MANUAL, "m6", "README.md")).read().split("## m6_a_presets")[1].split("## m6_b")[0]
    before = int(re.search(r"(\d+) distinct colours", text).group(1))
    clean = int(re.search(r"Clean Up: Object Colors shows (\d+) colours", text).group(1))
    flat = int(re.search(r"Flatten: (\d+) colours", text).group(1))
    table = vx.mod("core.table")
    ob = bpy.data.objects["Walls"]
    base = vx.read_u8(ob, "Color")
    n = lambda: len(np.unique(vx.read_u8(ob, "Color")[:, :3], axis=0))
    assert n() == before
    for op, want in ((bpy.ops.vertx_artist.reduce_clean_up, clean), (bpy.ops.vertx_artist.reduce_flatten, flat)):
        op()
        assert n() == want, (op, n(), want)
        vx.mod("core.attrs").write_all(ob, "Color", base)
        table.mark_dirty(invalidate=True)
    print("m6_a_presets: README numbers match Clean Up and Flatten", flush=True)


def check_families():
    """README numbers of b_shade_families = the operator's selections from the first swatch."""
    import re
    import bmesh
    text = open(os.path.join(MANUAL, "m1", "README.md")).read().split("## b_shade_families")[1].split("## c_")[0]
    text = text[text.index("1. Click"):]
    nums = [int(n) for n in re.findall(r"(\d+) faces", text)]
    cases = [dict(), dict(hsv_tolerance=0.3), dict(hsv_tolerance=0.15),
             dict(ignore_saturation=True, ignore_value=True), dict(ignore_hue=True)]
    table = vx.mod("core.table")
    ob = bpy.context.view_layer.objects.active
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    first = table.get().entries[0].key
    for kw, want in zip(cases, nums):
        bpy.ops.mesh.select_all(action='DESELECT')
        bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=first, **kw)
        got = sum(f.select for f in bmesh.from_edit_mesh(ob.data).faces)
        assert got == want, (kw, got, want)
    print("b_shade_families: README numbers match the operator", flush=True)


def check_multi():
    """README numbers of f_multi_object = what the panel lists and the operator selects, Mask on and off."""
    import re
    import bmesh
    text = open(os.path.join(MANUAL, "m1", "README.md")).read().split("## f_multi_object")[1].split("## g_")[0]
    swatches_on, white_on, swatches_off, white_off = (int(re.search(p, text).group(1)) for p in (
        r"Swatches: (\d+)", r"(\d+) faces selected", r"\((\d+) swatches\)", r"selects\s+(\d+) faces"))
    table = vx.mod("core.table")
    t = table.get()
    assert t.layers == {"Color": 2, "Mask": 1, "Paint": 1} and len(t.skipped) == 1 and t.show_layers()
    assert "Color (2), Mask (1), Paint (1)" in text and "1 skipped, no usable layer" in text

    def white_faces():
        bpy.ops.mesh.select_all(action='DESELECT')
        bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=table.pack(255, 255, 255))
        return sum(f.select for o in table.edit_objects().values() for f in bmesh.from_edit_mesh(o.data).faces)
    assert (len(t.entries), white_faces()) == (swatches_on, white_on), (len(t.entries), swatches_on, white_on)
    bpy.ops.vertx_artist.toggle_layer(name="Mask")
    assert (len(table.get().entries), white_faces()) == (swatches_off, white_off)
    bpy.ops.vertx_artist.toggle_layer(name="Mask")
    print("f_multi_object: README numbers match the panel and the operator", flush=True)


def check_wrong_types():
    """README number of e_wrong_types = the swatches after Convert."""
    import re
    text = open(os.path.join(MANUAL, "m1", "README.md")).read().split("## e_wrong_types")[1].split("## f_")[0]
    n = int(re.search(r"(\d+) swatches", text).group(1))
    bpy.ops.vertx_artist.convert_color_layer()
    t = vx.mod("core.table").get()
    assert len(t.scans) == 3 and len(t.entries) == n, (len(t.entries), n)
    print("e_wrong_types: README swatch count matches Convert", flush=True)


def check_mixed():
    """README table of c_mixed_corners = the operator's selections (reference read in Object Mode by the test)."""
    import bmesh
    ob = bpy.context.view_layer.objects.active
    table = vx.mod("core.table")
    bpy.ops.object.mode_set(mode='OBJECT')
    want = {(m, t, c): len(make.reference_selection(ob, "Color", c, m, t))
            for m in ("face", "vert") for t in (0.0, 0.25, 0.5, 0.75, 1.0) for c in ((220, 30, 30), (30, 60, 220))}
    bpy.ops.object.mode_set(mode='EDIT')
    readme = open(os.path.join(MANUAL, "m1", "README.md")).read()
    for (m, t, c), n in want.items():
        bpy.context.tool_settings.mesh_select_mode = (False, False, True) if m == "face" else (True, False, False)
        bpy.ops.mesh.select_all(action='DESELECT')
        bpy.context.view_layer.update()
        bpy.ops.vertx_artist.select_by_color('EXEC_DEFAULT', key=table.pack(*c), tolerance=t)
        bm = bmesh.from_edit_mesh(ob.data)
        got = sum(x.select for x in (bm.faces if m == "face" else bm.verts))
        assert got == n, (m, t, c, got, n)
    for t in (0.0, 0.25, 0.5, 0.75, 1.0):
        row = f"| {t} | {want[('face', t, (220, 30, 30))]} | {want[('face', t, (30, 60, 220))]} |"
        assert row in readme, row
    line = f"({want[('vert', 0.0, (220, 30, 30))]} vertices for red, {want[('vert', 0.0, (30, 60, 220))]} for blue)"
    assert line in readme, line
    print("c_mixed_corners: README table matches the operator", flush=True)
start(scenario)
