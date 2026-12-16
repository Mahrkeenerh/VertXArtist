"""Real Ctrl+Z in Edit Mode for the effect operators without a mask (Selection Only off: only the stack changes, no
mesh): add, eye, move and remove are one Ctrl+Z each, and Ctrl+Shift+Z brings each back. A setting changed by hand in
Edit Mode that Blender records no step for (the "VertX Effects" modifier's Edit Mode display) is left alone by Ctrl+Z of
a mesh edit or of Set Color, as without the add-on."""
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

# run_all: TOOLS only (the panel location only moves the colour tools; the Effects panel is in Properties)


def stack():
    ob = bpy.context.view_layer.objects.active
    return ob, vx.mod("stack.members").stack_of(ob)


def effects():
    return [(e.kind, e.visible) for e in stack()[1].vertx_stack.effects]


def display():
    ob = stack()[0]
    return vx.mod("stack.members").modifier(ob).show_in_editmode


def scenario():
    yield from setup_panel()
    bind_keys({'F5': ("vertx_artist.effect_add", {"kind": 'SOLID', "selection_only": False}),
               'F6': ("vertx_artist.effect_eye", {"index": 0}),
               'F7': ("vertx_artist.effect_remove", {}),
               'F8': ("vertx_artist.effect_move", {"direction": 'UP'})})
    bpy.ops.vertx_artist.stack_create()  # from Python: no undo step of its own, hence the push below
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.mesh.select_all(action='DESELECT')
    bpy.ops.mesh.select_random(ratio=0.2, seed=4)
    bpy.ops.ed.undo_push(message="stack, selection")
    yield from wait_settled()
    assert effects() == []

    steps = [('F5', "add", [('SOLID', True)]), ('F5', "add a second", [('SOLID', True), ('SOLID', True)]),
             ('F6', "eye", [('SOLID', False), ('SOLID', True)]), ('F8', "move", [('SOLID', True), ('SOLID', False)]),
             ('F7', "remove", [('SOLID', False)])]
    for k, what, after in steps:  # one after another (no undo in between: no datablock comes or goes)
        yield from run_key(k, what)
        yield from wait_settled()
        assert effects() == after, (what, effects())
    for _, what, after in reversed(steps):  # back through all of them, one Ctrl+Z each
        assert effects() == after, f"Ctrl+Z before {what}: {effects()}"
        yield from ctrl_z()
        yield from wait_settled()
    assert effects() == [], effects()
    for _, what, after in steps:
        yield from ctrl_z(redo=True)
        yield from wait_settled()
        assert effects() == after, f"Ctrl+Shift+Z of {what}: {effects()}"
    yield from ctrl_z()  # undo, redo, then the next step again
    yield from ctrl_z(redo=True)
    assert effects() == steps[-1][2]

    # the Edit Mode display switched off by hand: Ctrl+Z of a selection or of Set Color keeps it off
    yield from run_key('F6', "eye: shown again")
    assert effects() == [('SOLID', True)] and display()
    stack()[0].modifiers["VertX Effects"].show_in_editmode = False
    bpy.context.view_layer.update()
    yield from wait_settled()
    def click_set():
        x, y = button_xy('set')
        move(x, y); press(x, y); release(x, y)
    for name, act in (("select all", lambda: key('A', 700, 450)), ("Set Color", click_set)):
        op = last_op()
        act()
        yield from op_ran(op, name)
        yield from wait_settled()
        yield from ctrl_z()
        yield from wait_settled()
        assert not display(), f"Ctrl+Z of {name} switched the Edit Mode display back on"
    print("Edit Mode undo: add / second add / eye / move / remove one step each; hand setting kept: ok")


start(scenario)
