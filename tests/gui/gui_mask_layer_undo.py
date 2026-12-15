"""Real input on the settings added after the first review: an effect's name (a text field), its mask picked as a colour
layer (a search field: "window mask", then "lights mask", black and white in RGB, so the panel warns) and Convert to
Alpha (a shortcut runs it as the warning's button does). In Edit Mode and in Object Mode each change is one Ctrl+Z, a
Grab between them its own; Ctrl+Shift+Z gives back exactly the states seen before (the settings, the mesh, the colours
shown)."""
import os
import sys

import bmesh

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

# run_all: TOOLS only (the test panel sets its own place)
LAYER = "Main Color"
VIEW = (700, 450)
NAME, MASK = 762, 718  # window y of the test panel's rows (as gui_settings_undo.py, 1600 x 900)
MIDDLE = 1155


class VXTEST_PT_mask(bpy.types.Panel):
    bl_label = "Test"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "VXTEST"

    def draw(self, context):
        e = effect()
        col = self.layout.column()
        col.scale_y = 2.0
        col.prop(e, "name")
        col.prop(e, "mask")


def croc():
    return bpy.data.objects["Crocodile Ce 6/8"]


def effect():
    return vx.mod("stack.members").stack_of(croc()).vertx_stack.effects[0]


def state():
    """(name, mask, warning, z of the crocodile's first vertex, colours shown)."""
    e = effect()
    me = croc().data
    z = bmesh.from_edit_mesh(me).verts[0].co.z if me.is_editmode else me.vertices[0].co.z
    warning = bool(e.mask) and vx.mod("stack.masks").in_rgb(e.id_data, e.mask)
    return e.name, e.mask, warning, round(z, 4), vx.evaluated(croc(), LAYER).tobytes()


def check(want, what):
    got = state()
    assert got[:4] == want[:4], f"{what}: (name, mask, warning, z) {got[:4]} != {want[:4]}"
    assert got[4] == want[4], f"{what}: the colours shown differ"


def settle():
    yield from wait_settled()
    yield from drawn("viewport")


def type_text(y, text, select_all=True):
    """Click a text or search field, (replace its text,) type `text` (letters), Enter."""
    move(MIDDLE, y); yield PACE
    press(MIDDLE, y); yield PACE
    release(MIDDLE, y); yield 0.3
    if select_all:
        key('A', MIDDLE, y, ctrl=True); yield PACE
    for ch in text:
        win().event_simulate(type=ch.upper(), value='PRESS', unicode=ch, x=MIDDLE, y=y)
        win().event_simulate(type=ch.upper(), value='RELEASE', x=MIDDLE, y=y)
        yield PACE
    yield 0.2
    key('RET', MIDDLE, y); yield PACE


def rename(text):
    yield from type_text(NAME, text)
    yield from wait_until(lambda: effect().name == text, f"the name {text}")
    yield from settle()


def pick_mask(name):
    yield from type_text(MASK, name.split()[0], select_all=False)  # (the first match)
    yield from wait_until(lambda: effect().mask == name, f"the mask layer {name}")
    yield from settle()


def convert():
    yield from run_key('F5', "Convert to Alpha")
    yield from settle()


def grab_up():
    """G Z 1 Enter in the viewport: a native step."""
    move(*VIEW); yield PACE
    for k, ch in (('G', 'g'), ('Z', 'z'), ('ONE', '1'), ('RET', None)):
        win().event_simulate(type=k, value='PRESS', unicode=ch, x=VIEW[0], y=VIEW[1]) if ch else \
            win().event_simulate(type=k, value='PRESS', x=VIEW[0], y=VIEW[1])
        win().event_simulate(type=k, value='RELEASE', x=VIEW[0], y=VIEW[1])
        yield PACE
    yield from wait_until(lambda: not win().modal_operators, "the Grab confirmed")
    yield from settle()


def walk(states, what):
    for i in range(len(states) - 2, -1, -1):
        yield from ctrl_z(*VIEW)
        yield from settle()
        check(states[i], f"{what}: Ctrl+Z to state {i}")
    for i in range(1, len(states)):
        yield from ctrl_z(*VIEW, redo=True)
        yield from settle()
        check(states[i], f"{what}: Ctrl+Shift+Z to state {i}")


def changes(grab, mask):
    """Rename, (Grab,) pick the mask, Convert to Alpha; returns the states before and after each."""
    states = [state()]
    yield from rename("Dirt" if not grab else "Wear")
    states.append(state())
    if grab:
        yield from grab_up()
        states.append(state())
        assert states[-1][3] != states[-2][3], "the Grab moved nothing"
    yield from pick_mask(mask)
    states.append(state())
    assert states[-1][2] and states[-1][4] == states[-2][4], "no warning, or a flat alpha changed what is shown"
    yield from convert()
    states.append(state())
    assert not states[-1][2] and states[-1][4] != states[-2][4], "the conversion changed nothing shown"
    return states


def scenario():
    yield from setup_panel('NPANEL')
    bpy.utils.register_class(VXTEST_PT_mask)
    vx.activate(croc())
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.ops.vertx_artist.stack_create()
    bpy.ops.vertx_artist.effect_add(kind='SOLID', selection_only=False)
    effect().color = (1.0, 0.0, 0.0)
    vx.activate(croc())
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')  # (for the Grab)
    bpy.ops.ed.undo_push(message="setup")  # (operators called from Python push no step)
    bind_keys({'F5': ("vertx_artist.mask_to_alpha", {})})
    yield from drawn("viewport")
    region(view3d(), 'UI').active_panel_category = "VXTEST"
    yield from settle()
    assert bpy.context.mode == 'EDIT_MESH'

    states = yield from changes(True, "window mask")
    yield from walk(states, "Edit Mode")

    effect().mask = ""  # back to no mask for the Object Mode round
    yield from settle()
    key('TAB', *VIEW)
    yield from wait_until(lambda: bpy.context.mode == 'OBJECT', "Object Mode")
    yield from settle()
    states = yield from changes(False, "lights mask")
    yield from walk(states, "Object Mode")
    print("name, mask layer and Convert to Alpha: one undo step each in Edit Mode and Object Mode: ok", flush=True)


start(scenario)
