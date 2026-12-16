"""A rename typed in Blender's own Color Attributes list (Properties > Object Data) is followed as one in the Color
Layers list: the layer's tag follows on that mesh; the stack's other mesh (the rails share "Main Color" with the
crocodile) and the stack's base keep the old name. Blender records the rename's own step before the add-on sees it,
so the tag's follow-up is a second step (Ctrl+Z twice back to the start, Ctrl+Shift+Z twice forward), in Object and in
Edit Mode."""
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

# run_all: TOOLS only (the Properties editor is the same in both)
VIEW = (700, 450)
HEADER = (1420, 900 - 639)  # the Color Attributes panel's header (collapsed, factory layout)
NAME = (1405, 900 - 421)  # its list's first row's name, once open alone


def croc():
    return bpy.data.objects["Crocodile Ce 6/8"]


def rails():
    return bpy.data.objects["Rails"]


def state():
    """(croc's first layer, rails' first layer, the stack's base, croc's tag of its first layer)."""
    first = croc().data.color_attributes.keys()[0]
    st = vx.mod("stack.members").stack_of(croc()).vertx_stack
    return first, rails().data.color_attributes.keys()[0], st.base, vx.mod("core.channels").get(croc().data, first)


def settle():
    yield from wait_settled()
    yield from drawn("viewport")


def rename_natively(text):
    move(*NAME); yield PACE
    press(*NAME, ctrl=True); yield PACE
    release(*NAME, ctrl=True); yield 0.2
    for ch in text:
        win().event_simulate(type=ch.upper(), value='PRESS', unicode=ch, x=NAME[0], y=NAME[1])
        win().event_simulate(type=ch.upper(), value='RELEASE', x=NAME[0], y=NAME[1])
        yield PACE
    key('RET', *NAME)
    yield from wait_until(lambda: state()[0] == text, "the rename typed")
    yield from wait_until(lambda: state()[3] == 'R', "the tag following")
    yield from settle()


def scenario():
    yield from setup_panel()
    props = next(a for a in win().screen.areas if a.type == 'PROPERTIES')
    props.spaces[0].context = 'DATA'
    vx.activate(croc())
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.ops.vertx_artist.stack_create()
    vx.activate(croc())
    bpy.ops.vertx_artist.layer_tag(layer="Main Color", tag='R')
    bpy.ops.ed.undo_push(message="setup")
    yield from settle()
    move(*HEADER); yield PACE
    press(*HEADER, ctrl=True); yield PACE
    release(*HEADER, ctrl=True)
    yield 0.3
    yield from settle()
    start_state = state()
    assert start_state == ("Main Color", "Main Color", "Main Color", 'R'), start_state

    # Object Mode: the rename's own step, then the tag's
    yield from rename_natively("hull")
    after = state()
    assert after == ("hull", "Main Color", "Main Color", 'R'), after
    shot("native_rename_object")
    yield from ctrl_z(*VIEW)
    yield from settle()
    assert state() == ("hull", "Main Color", "Main Color", 'RGBA'), state()  # the rename alone (no tag on "hull")
    yield from ctrl_z(*VIEW)
    yield from settle()
    assert state() == start_state, state()
    yield from ctrl_z(*VIEW, redo=True)
    yield from settle()
    yield from ctrl_z(*VIEW, redo=True)
    yield from settle()
    assert state() == after, state()

    # Edit Mode: the same two steps
    key('TAB', *VIEW)
    yield from wait_until(lambda: bpy.context.mode == 'EDIT_MESH', "Edit Mode")
    yield from settle()
    yield from rename_natively("body")
    renamed = state()
    assert renamed == ("body", "Main Color", "Main Color", 'R'), renamed
    yield from ctrl_z(*VIEW)
    yield from settle()
    assert state() == ("body", "Main Color", "Main Color", 'RGBA'), state()
    yield from ctrl_z(*VIEW)
    yield from settle()
    assert state() == after, state()
    yield from ctrl_z(*VIEW, redo=True)
    yield from settle()
    yield from ctrl_z(*VIEW, redo=True)
    yield from settle()
    assert state() == renamed, state()
    print("native rename: the tag follows, the rails and the stack's base keep the old name; Ctrl+Z / Ctrl+Shift+Z: ok",
          flush=True)


start(scenario)
