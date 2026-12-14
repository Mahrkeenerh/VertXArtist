"""Spike g: properties on the Scene Collection (scene.collection) and on ordinary collections.

Headless:  blender -b --factory-startup --python tests/spikes/spike_g_scene_collection.py
GUI undo part (xvfb):  VX_G_GUI=1 xvfb-run -a -s "-screen 0 1600x900x24" blender --factory-startup \
    --enable-event-simulate --gpu-backend opengl --python tests/spikes/spike_g_scene_collection.py
Writes only to the scratch directory.
"""
import os
import sys

sys.dont_write_bytecode = True
import bpy

SCRATCH = "/tmp/claude-1000/s/654663248050/scratchpad/spike-copies"
GUI = os.environ.get("VX_G_GUI") == "1"


def out(*a):
    print("G|", *a, flush=True)


def register(on_scene=False):
    host = bpy.types.Scene if on_scene else bpy.types.Collection
    host.vxg_stack = bpy.props.PointerProperty(type=bpy.types.NodeTree)
    host.vxg_text = bpy.props.StringProperty()
    host.vxg_num = bpy.props.IntProperty()


def make_group(name):
    ng = bpy.data.node_groups.new(name, "GeometryNodeTree")
    ng.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    return ng


def groups():
    return {g.name: (g.users, g.use_fake_user) for g in bpy.data.node_groups}


def phase1():
    register()
    sc = bpy.context.scene
    sc2 = bpy.data.scenes.new("Scene2")
    sc3 = sc.copy() if False else bpy.data.scenes.new("Scene3")
    out("scene.collection type", type(sc.collection).__name__, "in bpy.data.collections:",
        sc.collection.name in bpy.data.collections, "name:", sc.collection.name)
    # set on master collections
    g1, g2, gc = make_group("G_scene1"), make_group("G_scene2"), make_group("G_coll")
    g_orphan = make_group("G_nobody")
    sc.collection.vxg_stack = g1
    sc.collection.vxg_text = "s1"
    sc.collection.vxg_num = 11
    sc2.collection.vxg_stack = g2
    sc2.collection.vxg_text = "s2"
    sc2.collection.vxg_num = 22
    out("set ok; scene1:", sc.collection.vxg_stack.name, sc.collection.vxg_text,
        "| scene2:", sc2.collection.vxg_stack.name, sc2.collection.vxg_text,
        "| scene3 (unset):", sc3.collection.vxg_stack, repr(sc3.collection.vxg_text))
    out("master collection ids differ:", sc.collection.as_pointer() != sc2.collection.as_pointer())
    out("users after set:", groups())
    # ordinary collection
    c = bpy.data.collections.new("Ordinary")
    sc.collection.children.link(c)
    c.vxg_stack = gc
    # LINK_COPY scene: does it share the master collection?
    sc4 = sc.copy()
    out("scene.copy() master collection same pointer as original:",
        sc4.collection.as_pointer() == sc.collection.as_pointer(),
        "| copied values:", sc4.collection.vxg_stack.name if sc4.collection.vxg_stack else None, sc4.collection.vxg_text)
    bpy.data.scenes.remove(sc4)
    out("users after ordinary + after removing the copied scene:", groups())
    # purge test: orphans_purge must keep pointed-to groups and remove G_nobody
    bpy.data.orphans_purge(do_recursive=True)
    out("after orphans_purge:", groups())
    path = os.path.join(SCRATCH, "g_roundtrip.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    return path


def phase2(path):
    bpy.ops.wm.open_mainfile(filepath=path)
    sc = bpy.data.scenes["Scene"]
    sc2 = bpy.data.scenes["Scene2"]
    out("after reload: groups", groups())
    out("scene1 master:", sc.collection.vxg_stack.name if sc.collection.vxg_stack else None,
        sc.collection.vxg_text, sc.collection.vxg_num)
    out("scene2 master:", sc2.collection.vxg_stack.name if sc2.collection.vxg_stack else None,
        sc2.collection.vxg_text, sc2.collection.vxg_num)
    c = bpy.data.collections["Ordinary"]
    out("ordinary collection:", c.vxg_stack.name if c.vxg_stack else None)
    # Does the pointer alone keep a group alive across save/reload when it has no other user?
    # (G_scene1 / G_scene2 / G_coll had only the pointer as user -> they survived above if listed.)
    # Delete + undo-less check: remove the collection pointer's target group -> pointer cleared?
    gc = bpy.data.node_groups["G_coll"]
    bpy.data.node_groups.remove(gc)
    out("after removing G_coll, ordinary.vxg_stack =", bpy.data.collections["Ordinary"].vxg_stack)


def phase_undo():
    """GUI: set a property on the master collection, push, change, Ctrl+Z."""
    import traceback
    register()
    sc = bpy.context.scene
    g1 = make_group("G_undo")
    win = bpy.context.window_manager.windows[0]
    area = next(a for a in win.screen.areas if a.type == "VIEW_3D")
    mx, my = area.x + area.width // 2, area.y + area.height // 2
    st = {"i": 0}

    def key(k, **m):
        win.event_simulate(type=k, value="PRESS", x=mx, y=my, **m)
        win.event_simulate(type=k, value="RELEASE", x=mx, y=my, **m)

    def val():
        s = bpy.context.scene.collection
        return (s.vxg_stack.name if s.vxg_stack else None, s.vxg_text, s.vxg_num)

    def tick():
        st["i"] += 1
        i = st["i"]
        try:
            if i == 1:
                win.event_simulate(type="MOUSEMOVE", value="NOTHING", x=mx, y=my)
                key("ESC")
                return 1.0
            if i == 2:
                bpy.ops.ed.undo_push(message="base")
                return 0.4
            if i == 3:
                s = bpy.context.scene.collection
                s.vxg_stack = g1
                s.vxg_text = "A"
                s.vxg_num = 1
                bpy.ops.ed.undo_push(message="set A")
                out("undo: set A ->", val(), "users", groups())
                return 0.4
            if i == 4:
                s = bpy.context.scene.collection
                s.vxg_text = "B"
                s.vxg_stack = None
                bpy.ops.ed.undo_push(message="set B")
                out("undo: set B ->", val(), "users", groups())
                return 0.4
            if i == 5:
                key("Z", ctrl=True)
                return 0.8
            if i == 6:
                out("undo: after ctrl+z (expect A) ->", val(), "users", groups())
                key("Z", ctrl=True)
                return 0.8
            if i == 7:
                out("undo: after 2nd ctrl+z (expect base: None,'',0) ->", val(), "users", groups())
                key("Z", ctrl=True, shift=True)
                return 0.8
            if i == 8:
                out("undo: after redo (expect A) ->", val(), "users", groups())
                bpy.ops.wm.quit_blender()
        except Exception:
            traceback.print_exc()
            bpy.ops.wm.quit_blender()
        return None

    bpy.app.timers.register(tick, first_interval=1.5, persistent=True)


def phase3_scene_fallback():
    """Same checks with the properties on bpy.types.Scene (only needed if the master collection failed)."""
    register(on_scene=True)
    sc = bpy.context.scene
    g = make_group("G_on_scene")
    sc.vxg_stack = g
    sc.vxg_text = "x"
    out("scene-host: users", groups())
    path = os.path.join(SCRATCH, "g_scene_host.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    sc = bpy.context.scene
    out("scene-host after reload:", sc.vxg_stack.name if sc.vxg_stack else None, sc.vxg_text, groups())


if GUI:
    phase_undo()
else:
    p = phase1()
    phase2(p)
    if os.environ.get("VX_G_FALLBACK") == "1":
        phase3_scene_fallback()
