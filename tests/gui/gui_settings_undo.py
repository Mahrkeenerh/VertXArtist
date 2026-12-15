"""Real input on effect and gradient settings, and Ctrl+Z / Ctrl+Shift+Z around a native edit (core/undo.py `edited`):
in Edit Mode a slider drag is one undo step, a typed value is one, the stack's switch one, a Grab between them its
own; undoing one never reverts another, redoing gives back exactly the states seen before (the settings, the mesh, the
colours shown). A Ctrl+Z pressed before a typed value's step is recorded takes back that value only. In Object Mode
Blender records the steps itself, except for the base layer's search field (the add-on records that one): still one
per change, none doubled."""
import os
import sys

import bmesh

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

# run_all: TOOLS only (the test panel sets its own place)
LAYER = "Main Color"
VIEW = (700, 450)
STRENGTH, SOFTEN, SWITCH, BASE = 762, 718, 674, 630  # window y of the test panel's rows (measured, 1600 x 900)
LEFT, MIDDLE, RIGHT = 1060, 1155, 1250  # x inside both fields (a number field's ends are its arrows)


class VXTEST_PT_settings(bpy.types.Panel):
    bl_label = "Test"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "VXTEST"

    def draw(self, context):
        ng = croc_stack()
        col = self.layout.column()
        col.scale_y = 2.0
        col.prop(ng.vertx_stack.effects[0], "strength", slider=True)
        col.prop(ng.vertx_stack.effects[1].gradient.vertx_gradient, "soften")
        col.prop(ng.vertx_stack, "enabled", text="Effects")
        col.prop(ng.vertx_stack, "base")


def croc():
    return bpy.data.objects["Crocodile Ce 6/8"]


def croc_stack():
    return vx.mod("stack.members").stack_of(croc())


def state():
    """(strength, soften, stack switch, z of the crocodile's first vertex, colours shown, base layer)."""
    st = croc_stack().vertx_stack
    me = croc().data
    z = bmesh.from_edit_mesh(me).verts[0].co.z if me.is_editmode else me.vertices[0].co.z
    return (round(st.effects[0].strength, 4), round(st.effects[1].gradient.vertx_gradient.soften, 4), st.enabled,
            round(z, 4), vx.evaluated(croc(), LAYER).tobytes(), st.base)


def check(want, what):
    got = state()
    assert got[:4] == want[:4], f"{what}: (strength, soften, switch, z) {got[:4]} != {want[:4]}"
    assert got[4] == want[4], f"{what}: the colours shown differ"
    assert got[5] == want[5], f"{what}: base layer {got[5]} != {want[5]}"


def settle():
    yield from wait_settled()
    yield from drawn("viewport")


def drag_slider(y, x0, x1):
    yield from drag([(x0, y)] + [(x0 + (x1 - x0) * k / 8, y) for k in range(1, 9)])
    yield from settle()


def type_value(y, text, wait=True):
    """Click a number field (no drag: it opens for typing), replace its text, Enter; then (`wait`) let it settle."""
    move(MIDDLE, y); yield PACE
    press(MIDDLE, y); yield PACE
    release(MIDDLE, y); yield 0.1
    key('A', MIDDLE, y, ctrl=True); yield PACE
    names = {"0": "ZERO", "1": "ONE", "2": "TWO", "3": "THREE", "4": "FOUR", "5": "FIVE", "6": "SIX", ".": "PERIOD"}
    for ch in text:
        win().event_simulate(type=names[ch], value='PRESS', unicode=ch, x=MIDDLE, y=y)
        win().event_simulate(type=names[ch], value='RELEASE', x=MIDDLE, y=y)
        yield PACE
    key('RET', MIDDLE, y); yield PACE
    if wait:
        yield from settle()


def pick_layer(name):
    """The base layer's search field: click, type the name, Enter (the first match)."""
    move(MIDDLE, BASE); yield PACE
    press(MIDDLE, BASE); yield PACE
    release(MIDDLE, BASE); yield 0.3
    for ch in name:
        win().event_simulate(type=ch.upper(), value='PRESS', unicode=ch, x=MIDDLE, y=BASE)
        win().event_simulate(type=ch.upper(), value='RELEASE', x=MIDDLE, y=BASE)
        yield PACE
    yield 0.2
    key('RET', MIDDLE, BASE); yield PACE
    yield from wait_until(lambda: croc_stack().vertx_stack.base == name, f"the base layer {name}")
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
    """From the last state, Ctrl+Z back to the first one step at a time, then Ctrl+Shift+Z forward again; each step
    must give exactly the state recorded there."""
    for i in range(len(states) - 2, -1, -1):
        yield from ctrl_z(*VIEW)
        yield from settle()
        check(states[i], f"{what}: Ctrl+Z to state {i}")
    for i in range(1, len(states)):
        yield from ctrl_z(*VIEW, redo=True)
        yield from settle()
        check(states[i], f"{what}: Ctrl+Shift+Z to state {i}")


def scenario():
    yield from setup_panel('NPANEL')
    bpy.utils.register_class(VXTEST_PT_settings)
    vx.activate(croc())
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.ops.vertx_artist.stack_create()
    bpy.ops.vertx_artist.effect_add(kind='SOLID')
    bpy.ops.vertx_artist.effect_add(kind='GRADIENT')
    vx.activate(croc())
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.ed.undo_push(message="setup")  # (operators called from Python push no step)
    bind_keys({'F5': ("vertx_artist.effect_mask", {"mode": 'REPLACE'})})
    yield from drawn("viewport")
    region(view3d(), 'UI').active_panel_category = "VXTEST"
    yield from settle()
    assert bpy.context.mode == 'EDIT_MESH'

    # Edit Mode: drag, Grab, typed value
    states = [state()]
    yield from drag_slider(STRENGTH, RIGHT, LEFT + 60)
    states.append(state())
    assert states[1][0] < 0.9 and states[1][4] != states[0][4], states[1][:4]
    yield from grab_up()
    states.append(state())
    assert states[2][3] != states[1][3] and states[2][:3] == states[1][:3], states[2][:4]
    yield from type_value(SOFTEN, "0.3")
    states.append(state())
    assert states[3][1] == 0.3, states[3][:4]
    move(MIDDLE, SWITCH); yield PACE  # the stack switch off: the stored colours shown
    press(MIDDLE, SWITCH); yield PACE
    release(MIDDLE, SWITCH); yield PACE
    yield from settle()
    states.append(state())
    assert not states[4][2] and states[4][4] == vx.read_u8(croc(), LAYER).tobytes(), states[4][:4]
    yield from walk(states, "Edit Mode")
    yield from walk(states[1:], "Edit Mode, again")  # (the tester's case: two undos and two redos in a row)

    # A typed value, then Ctrl+Z before its step is recorded (0.4 s), with an operator before it: Ctrl+Z takes back
    # the typed value only, Ctrl+Shift+Z brings it back (Ctrl+Z empties Blender's operator list before undo_pre)
    yield from drag_slider(STRENGTH, LEFT + 60, MIDDLE)
    yield from run_key('F5', "a mask from the selection")
    yield from settle()
    before = state()
    yield from type_value(STRENGTH, "0.2", wait=False)
    typed = state()
    assert typed[0] == 0.2 and not push_done(), "the typed value's step was recorded already"
    yield from ctrl_z(*VIEW)
    yield from settle()
    check(before, "Ctrl+Z at once after a typed value")
    yield from ctrl_z(*VIEW, redo=True)
    yield from settle()
    check(typed, "Ctrl+Shift+Z of it")

    # Object Mode: Blender's own steps, one per change
    key('TAB', *VIEW)
    yield from wait_until(lambda: bpy.context.mode == 'OBJECT', "Object Mode")
    yield from settle()
    states = [state()]
    yield from drag_slider(STRENGTH, LEFT + 60, RIGHT)
    states.append(state())
    assert states[1][0] > states[0][0], states[1][:4]
    yield from type_value(SOFTEN, "0.6")
    states.append(state())
    assert states[2][1] == 0.6, states[2][:4]
    yield from pick_layer("parts")  # a search field: Blender records no step for it, the add-on does
    states.append(state())
    yield from drag_slider(STRENGTH, RIGHT, LEFT + 60)
    states.append(state())
    yield from walk(states, "Object Mode")
    assert bpy.context.mode == 'OBJECT'
    print("settings undo: Edit Mode and Object Mode, one step per change: ok", flush=True)


start(scenario)
