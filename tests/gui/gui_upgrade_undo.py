"""Real input on Upgrade v3.5 File: the v3.5.3 fixture is opened, the button is drawn in the header box (nothing
needs to be active); the upgrade brings the tags and palettes over and removes the old data (the button goes); one
Ctrl+Z gives the old data and the button back, Ctrl+Shift+Z the upgrade again."""
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

FIXTURE = vx.ROOT + "/tests/fixtures/v353_fixture.blend"


def state():
    """(old data present, the mesh's tags, our palette names)."""
    me = bpy.data.objects["FixtureCube"].data
    return (vx.mod("migrate").has_old(), {t.name: t.tag for t in me.vertx_tags},
            [p.name for p in vx.mod("palettes.model").palettes()])


def scenario():
    yield from setup_panel()
    bind_keys({'F9': ("vertx_artist.upgrade", {})})
    bpy.ops.wm.open_mainfile(filepath=FIXTURE, load_ui=False)
    yield from drawn("viewport", "the fixture drawn")
    bpy.context.view_layer.objects.active = None
    ui = vx.mod("ui")
    calls, draw = [0], ui.draw_header

    def counted(layout, context):  # the header box is drawn with the button while old data is there
        draw(layout, context)
        calls[0] += vx.mod("migrate").has_old()
    ui.draw_header = counted
    yield from wait_until(lambda: calls[0] > 0, "the header drawn with Upgrade v3.5 File")
    assert state() == (True, {}, [])
    yield from drawn()
    shot("upgrade_button")

    yield from run_key('F9', "Upgrade v3.5 File")
    old, tags, pals = state()
    assert not old and tags == {"Paint": 'RGB', "Paint_alpha": 'A'} and pals == ["PaletteOne", "PaletteTwo"]
    yield from drawn()
    shot("upgraded")
    yield from ctrl_z()
    assert state() == (True, {}, []), f"Ctrl+Z of the upgrade: {state()}"
    yield from ctrl_z(redo=True)
    old, tags, pals = state()
    assert not old and tags == {"Paint": 'RGB', "Paint_alpha": 'A'} and pals == ["PaletteOne", "PaletteTwo"], "redo"
    ui.draw_header = draw

    # in Edit Mode, with greys in the 'A' layer: the bytes and the old data come back with one Ctrl+Z too
    bpy.ops.wm.open_mainfile(filepath=FIXTURE, load_ui=False)
    yield from drawn("viewport", "the fixture drawn again")
    ob = bpy.data.objects["FixtureCube"]
    data = ob.data.color_attributes["Paint_alpha"].data
    for i, c in enumerate(data):
        c.color_srgb = (*[i / len(data)] * 3, 1.0)
    grey = vx.read_u8(ob, "Paint_alpha")
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.ed.undo_push(message="greys")
    yield from wait_settled()
    yield from run_key('F9', "Upgrade v3.5 File (Edit Mode)")
    got = vx.read_u8(bpy.data.objects["FixtureCube"], "Paint_alpha")
    assert (got[:, 3] == grey[:, 0]).all() and (got[:, :3] == 255).all() and not state()[0]
    yield from ctrl_z()
    assert state() == (True, {}, []) and bpy.context.mode == 'EDIT_MESH', f"Ctrl+Z in Edit Mode: {state()}"
    assert (vx.read_u8(bpy.data.objects["FixtureCube"], "Paint_alpha") == grey).all()
    yield from ctrl_z(redo=True)
    assert (vx.read_u8(bpy.data.objects["FixtureCube"], "Paint_alpha") == got).all() and not state()[0]
    print("upgrade: one Ctrl+Z, redo: ok")


start(scenario)
