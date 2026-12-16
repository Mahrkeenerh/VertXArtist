"""Object Mode panel, drawn for real: nothing selected (the header alone, no swatches), one mesh (its swatches, no
Active Color row), two objects sharing one mesh (the same swatches, its corners counted once). No draw errors."""
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *


def scenario():
    yield from setup_panel()
    table = vx.mod("core.table")
    draws, errors = watch_draws()
    bpy.ops.object.mode_set(mode='OBJECT')
    croc = bpy.context.view_layer.objects.active
    rgbs = [e.rgb for e in table.get().entries]
    n_loops = len(croc.data.loops)

    def shows(img):
        return [rgb for rgb in rgbs if find_swatch(rgb, img) is not None]

    # --- nothing selected (the crocodile stays the active object)
    bpy.ops.object.select_all(action='DESELECT')  # (operators: select_set from Python sends no update)
    yield from wait_settled()
    yield from drawn()
    img = yield from fresh_screen()
    shot("object_mode_nothing_selected")
    assert not bpy.ops.vertx_artist.set_color.poll() and not bpy.ops.vertx_artist.adjust_hsv.poll()
    assert shows(img) == [] and not vx.shown_swatches(), "swatches with nothing selected"
    assert not errors, errors[0]

    # --- one mesh
    bpy.ops.object.select_pattern(pattern=croc.name)
    yield from wait_settled()
    yield from drawn()
    img = yield from fresh_screen()
    shot("object_mode_one_mesh")
    assert bpy.ops.vertx_artist.set_color.poll()
    assert shows(img) == rgbs, f"{len(shows(img))} of {len(rgbs)} swatches on screen"
    assert sum(e.count for e in table.peek().entries) == n_loops

    # --- two objects sharing the mesh
    twin = bpy.data.objects.new("Twin", croc.data)
    bpy.context.scene.collection.objects.link(twin)
    twin.location.x += 3
    bpy.ops.object.select_pattern(pattern="Twin")
    yield from wait_settled()
    yield from drawn()
    img = yield from fresh_screen()
    shot("object_mode_shared_mesh")
    assert shows(img) == rgbs
    assert sum(e.count for e in table.peek().entries) == n_loops, "a shared mesh was counted twice"
    assert not errors, errors[0]


start(scenario)
