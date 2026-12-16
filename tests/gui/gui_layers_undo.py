"""Real input on every Color Layers setting, then Ctrl+Z / Ctrl+Shift+Z through all of them, in Edit Mode and in Object
Mode: a channel tag, the view toggle, a Grab between them (a native step), a rename typed in the active layer's name
field (on the crocodile alone: the rails, in the same stack, and the stack's base keep the old name), the one-click Add,
Remove, the tag-editing lock (its warning dialog confirmed with Enter) and the render toggle. Each is one step: undoing
one never reverts another, redoing gives back exactly the states seen before (layers, tags, the stack's base, the lock,
the view modifier, the mesh, the colours shown). Operators run from test shortcuts, as a button click runs them."""
import os
import sys

import bmesh

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

# run_all: TOOLS only (the test panel sets its own place)
VIEW = (700, 450)
NAME = 762  # window y of the test panel's name field (as gui_settings_undo.py, 1600 x 900)
MIDDLE = 1155


class VXTEST_PT_name(bpy.types.Panel):
    bl_label = "Test"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "VXTEST"

    def draw(self, context):
        col = self.layout.column()
        col.scale_y = 2.0
        col.prop(croc().data, "vertx_layer_name")


def croc():
    return bpy.data.objects["Crocodile Ce 6/8"]


def rails():
    return bpy.data.objects["Rails"]


def tags(me):
    return tuple((t.name, t.tag, t.view) for t in me.vertx_tags)


def state():
    """(croc layers, active, render index, tags; rails layers, tags; stack base, lock, view modifier; z of the first
    vertex) and the colours the crocodile shows of its active layer."""
    c, r = croc().data, rails().data
    cas = c.color_attributes
    md = vx.mod("layers.views").modifier(croc())
    z = bmesh.from_edit_mesh(c).verts[0].co.z if c.is_editmode else croc().location.z
    return ((tuple(cas.keys()), cas.active_color_name, cas.render_color_index, tags(c),
             tuple(r.color_attributes.keys()), tags(r), vx.mod("stack.members").stack_of(croc()).vertx_stack.base,
             bpy.context.scene.vertx_edit_tags, md is not None and md.show_viewport, round(z, 4)),
            vx.evaluated(croc(), cas.active_color_name).tobytes())


def check(want, what):
    got = state()
    assert got[0] == want[0], f"{what}: {got[0]} != {want[0]}"
    assert got[1] == want[1], f"{what}: the colours shown differ"


def settle():
    yield from wait_settled()
    yield from drawn("viewport")


def bind(layer, tag):
    """F5 tag `tag`, F6 view toggle, F7 add, F8 remove, F9 lock (on `layer`), F10 render ("parts")."""
    keys = {'F5': ("vertx_artist.layer_tag", {"layer": layer, "tag": tag}),
            'F6': ("vertx_artist.layer_view", {"layer": layer}),
            'F7': ("vertx_artist.layer_add", {}),
            'F8': ("vertx_artist.layer_remove", {}),
            'F9': ("vertx_artist.toggle_tag_editing", {}),
            'F10': ("vertx_artist.layer_render", {"layer": "parts"})}
    km = bpy.context.window_manager.keyconfigs.addon.keymaps.get("Window")
    for kmi in [k for k in km.keymap_items if k.idname.startswith("vertx_artist.")] if km else ():
        km.keymap_items.remove(kmi)
    bind_keys(keys)


def press_key(k, what, dialog=None):
    yield from run_key(k, what, dialog)
    yield from settle()


def rename(text):
    move(MIDDLE, NAME); yield PACE
    press(MIDDLE, NAME); yield PACE
    release(MIDDLE, NAME); yield 0.3
    key('A', MIDDLE, NAME, ctrl=True); yield PACE
    for ch in text:
        win().event_simulate(type=ch.upper(), value='PRESS', unicode=ch, x=MIDDLE, y=NAME)
        win().event_simulate(type=ch.upper(), value='RELEASE', x=MIDDLE, y=NAME)
        yield PACE
    yield 0.2
    key('RET', MIDDLE, NAME); yield PACE
    yield from wait_until(lambda: croc().data.color_attributes.active_color_name == text, f"the name {text}")
    yield from settle()


def grab_up():
    """G Z 1 Enter in the viewport: a native step (Object Mode: moves the object, not a vertex)."""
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


def changes(layer, tag, new_name, grab):
    states = [state()]

    def step(gen, assertion, message):
        yield from gen
        states.append(state())
        assert assertion(states[-2], states[-1]), f"{message}: {states[-1][0]}"
    yield from step(press_key('F5', f"tag {tag}"), lambda a, b: dict((t[0], t[1]) for t in b[0][3])[layer] == tag
                    and (layer not in b[0][4] or b[0][5] == b[0][3]), f"tag {tag} on every mesh with the layer")
    yield from step(press_key('F6', "view toggle"), lambda a, b: b[0][3] != a[0][3] and b[1] != a[1] and b[0][8],
                    "the view toggled (an R layer is viewed either way: its red alone, or as grey)")
    if grab:
        yield from step(grab_up(), lambda a, b: b[0][9] != a[0][9], "the Grab moved")
    yield from step(rename(new_name), lambda a, b: new_name in b[0][0] and b[0][4] == a[0][4] and b[0][6] == a[0][6],
                    "renamed on the crocodile alone")
    yield from step(press_key('F7', "add"), lambda a, b: len(b[0][0]) == len(a[0][0]) + 1, "a layer added")
    yield from step(press_key('F8', "remove"), lambda a, b: b[0][0] == states[-3][0][0], "the new layer removed")
    yield from step(press_key('F9', "lock", dialog=None), lambda a, b: b[0][7] != a[0][7], "the lock toggled")
    return states


def scenario():
    yield from setup_panel('NPANEL')
    bpy.utils.register_class(VXTEST_PT_name)
    vx.activate(croc())
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.ops.vertx_artist.stack_create()
    vx.activate(croc())
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')  # (for the Grab)
    bpy.ops.ed.undo_push(message="setup")  # (operators called from Python push no step)
    bind("Main Color", 'R')
    yield from drawn("viewport")
    region(view3d(), 'UI').active_panel_category = "VXTEST"
    yield from settle()
    assert bpy.context.mode == 'EDIT_MESH'

    states = yield from changes("Main Color", 'R', "Hull", True)
    yield from walk(states, "Edit Mode")
    print("Edit Mode: one step per Color Layers setting: ok", flush=True)

    key('TAB', *VIEW)
    yield from wait_until(lambda: bpy.context.mode == 'OBJECT', "Object Mode")
    yield from settle()
    cas = croc().data.color_attributes
    cas.active_color_index = cas.find("Hull")  # (Remove left the last layer active)
    bpy.ops.ed.undo_push(message="Hull active")
    yield from settle()
    bind("Hull", 'B')
    states = yield from changes("Hull", 'B', "Body", True)
    before = state()
    yield from press_key('F10', "render toggle")
    states.append(state())
    assert states[-1][0][2] != before[0][2], "the render layer did not change"
    yield from walk(states, "Object Mode")
    print("Object Mode: one step per Color Layers setting: ok", flush=True)


start(scenario)
