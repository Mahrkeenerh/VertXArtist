"""Real input on palettes, and Ctrl+Z / Ctrl+Shift+Z: a palette renamed by a double-click on its name, a colour's name typed, a
colour's channel dragged, and the palette operators (add a colour, move a palette, the check mark, create a palette),
with a Grab between them. In Edit Mode (Blender 5.2 records no file step there: core/undo.py) and in Object Mode, each
change is one step; undoing one never reverts another; redoing gives back exactly the states seen before (palettes,
colours, the mesh)."""
import os
import sys

import bmesh

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

# run_all: TOOLS only (the test panel sets its own place)
LAYER = "Main Color"
VIEW = (700, 450)
PNAME, CNAME, RED = 762, 718, 674  # window y of the test panel's rows (as gui_settings_undo, 1600 x 900)
LEFT, MIDDLE, RIGHT = 1060, 1155, 1250


def model():
    return vx.mod("palettes.model")


def other():
    """The palette that is not "Skin" (the one renamed by typing)."""
    return next(p for p in model().palettes() if p.name != "Skin")


class VXTEST_PT_palettes(bpy.types.Panel):
    bl_label = "Test"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "VXTEST"

    def draw(self, context):
        skin = model().get("Skin")
        col = self.layout.column()
        col.scale_y = 2.0
        col.operator("vertx_artist.rename_palette", text=other().name, emboss=False).palette = other().name
        col.prop(skin.vertx.colors[0], "name")
        col.prop(skin.vertx.colors[0], "color", index=0, slider=True, text="R")


def croc():
    return bpy.data.objects["Crocodile Ce 6/8"]


def state():
    """(palette names in order, Skin's colours, Skin's active row, z of the crocodile's first vertex, its colours)."""
    skin = model().get("Skin")
    me = croc().data
    z = bmesh.from_edit_mesh(me).verts[0].co.z if me.is_editmode else me.vertices[0].co.z
    return (tuple(p.name for p in model().palettes()),
            tuple((c.name, tuple(round(x, 4) for x in c.color)) for c in skin.vertx.colors), skin.vertx.index,
            round(z, 4), vx.read_u8(croc(), LAYER).tobytes())


def check(want, what):
    got = state()
    assert got[:4] == want[:4], f"{what}: {got[:4]} != {want[:4]}"
    assert got[4] == want[4], f"{what}: the mesh's colours differ"


def settle():
    yield from wait_settled()
    yield from drawn("viewport")


KEYS = {".": "PERIOD", " ": "SPACE", "0": "ZERO", "1": "ONE", "2": "TWO"}


def type_text(y, text):
    """Click a text field (it opens for typing, its text selected), replace the text, Enter, let it settle."""
    move(MIDDLE, y); yield PACE
    press(MIDDLE, y); yield PACE
    release(MIDDLE, y); yield 0.1
    key('A', MIDDLE, y, ctrl=True); yield PACE
    for ch in text:
        k = KEYS.get(ch, ch.upper())
        win().event_simulate(type=k, value='PRESS', unicode=ch, x=MIDDLE, y=y)
        win().event_simulate(type=k, value='RELEASE', x=MIDDLE, y=y)
        yield PACE
    key('RET', MIDDLE, y); yield PACE
    yield from settle()


def rename(name):
    """One click on the palette's name does nothing; a double-click opens the rename field, the name selected."""
    before = state()
    move(MIDDLE, PNAME); yield PACE
    for wait in (0.6, 0.05, 0.4):  # (a click alone, then two within the double-click time)
        press(MIDDLE, PNAME); yield 0.02
        release(MIDDLE, PNAME); yield wait
        if wait == 0.6:  # (opening the field forgets the click)
            assert vx.mod("palettes.ops").VERTX_OT_palette_rename.clicked[0], "one click opened the field"
    assert state() == before
    for ch in name:
        win().event_simulate(type=ch.upper(), value='PRESS', unicode=ch, x=MIDDLE, y=PNAME)
        win().event_simulate(type=ch.upper(), value='RELEASE', x=MIDDLE, y=PNAME)
        yield PACE
    key('RET', MIDDLE, PNAME); yield PACE
    yield from settle()


def drag_slider(y, x0, x1):
    yield from drag([(x0, y)] + [(x0 + (x1 - x0) * k / 8, y) for k in range(1, 9)])
    yield from settle()


def grab_up():
    """G Z 1 Enter in the viewport: a native step."""
    move(*VIEW); yield PACE
    for k, ch in (('G', 'g'), ('Z', 'z'), ('ONE', '1'), ('RET', None)):
        if ch:
            win().event_simulate(type=k, value='PRESS', unicode=ch, x=VIEW[0], y=VIEW[1])
        else:
            win().event_simulate(type=k, value='PRESS', x=VIEW[0], y=VIEW[1])
        win().event_simulate(type=k, value='RELEASE', x=VIEW[0], y=VIEW[1])
        yield PACE
    yield from wait_until(lambda: not win().modal_operators, "the Grab confirmed")
    yield from settle()


def walk(states, what):
    """From the last state, Ctrl+Z back to the first one step at a time, then Ctrl+Shift+Z forward again."""
    for i in range(len(states) - 2, -1, -1):
        yield from ctrl_z(*VIEW)
        yield from settle()
        check(states[i], f"{what}: Ctrl+Z to state {i}")
    for i in range(1, len(states)):
        yield from ctrl_z(*VIEW, redo=True)
        yield from settle()
        check(states[i], f"{what}: Ctrl+Shift+Z to state {i}")


def edits(what, name):
    """Every kind of change once, a Grab among them; returns the states seen."""
    states = [state()]
    yield from rename(name)
    states.append(state())
    assert states[-1][0] != states[-2][0] and name in states[-1][0], (what, states[-1][0])
    yield from grab_up()
    states.append(state())
    yield from type_text(CNAME, name + " red")
    states.append(state())
    assert states[-1][1][0][0] == name + " red", (what, states[-1][1])
    yield from drag_slider(RED, RIGHT, LEFT + 60)
    states.append(state())
    assert states[-1][1][0][1][0] < 0.9, (what, states[-1][1])
    for k, op in (('F5', "add a colour"), ('F6', "move a palette"), ('F7', "the check mark"),
                  ('F8', "create a palette")):
        yield from run_key(k, op)
        yield from settle()
        states.append(state())
        assert states[-1] != states[-2], (what, op)
    yield from walk(states, what)
    return states


def scenario():
    yield from setup_panel('NPANEL')
    bpy.utils.register_class(VXTEST_PT_palettes)
    m = model()
    skin = m.new("Skin")
    m.fill(skin, [("Red", (1.0, 0.0, 0.0)), ("Sky", (0.2, 0.4, 0.6))])
    m.new("Other")
    vx.activate(croc())
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.ed.undo_push(message="setup")  # (operators called from Python push no step)
    bind_keys({'F5': ("vertx_artist.add_palette_color", {"palette": "Skin"}),
               'F6': ("vertx_artist.move_palette", {"palette": "Skin", "direction": 1}),
               'F7': ("vertx_artist.palette_apply", {"palette": "Skin", "index": 0}),
               'F8': ("vertx_artist.create_palette", {})})
    yield from drawn("viewport")
    region(view3d(), 'UI').active_panel_category = "VXTEST"
    yield from settle()
    shot("palettes_undo_panel")
    assert bpy.context.mode == 'EDIT_MESH'
    yield from edits("Edit Mode", "body")

    key('TAB', *VIEW)
    yield from wait_until(lambda: bpy.context.mode == 'OBJECT', "Object Mode")
    yield from settle()
    yield from edits("Object Mode", "hull")
    assert bpy.context.mode == 'OBJECT'
    print("palettes undo: Edit Mode and Object Mode, one step per change: ok", flush=True)


start(scenario)
