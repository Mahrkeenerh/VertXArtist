"""Real input on copies of a gradient and of a stacked collection, each with Ctrl+Z and Ctrl+Shift+Z (stack/copies.py):
Ctrl+C / Ctrl+V of the gradient, and of the mesh with it (its joining a step of its own); Shift+D of the gradient;
Duplicate Collection (Outliner); Delete of the gradient (in the viewport, and in the Outliner); Remove Effects. After
every step every effect points at a live object, nothing of ours is left unused, and undo / redo give back exactly
the states seen before."""
import os
import shutil
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

# run_all: TOOLS only (the panel location only moves the colour tools)
LAYER = "Color"
VIEW = (700, 450)


def stacks():
    return [g for g in bpy.data.node_groups if g.vertx_stack.is_stack]


def world():
    """Everything the copies rules decide, by name: {collection: (stack, objects)}, {stack: [(effect title, blend,
    strength)]}, the gradient objects and their core groups, our node groups with their users, and the shown colours
    of every mesh that runs a stack."""
    members = vx.mod("stack.members")
    colls = {c.name: (c.vertx_stack.name if c.vertx_stack else None, sorted(o.name for o in c.objects))
             for c in bpy.data.collections}
    effects = {g.name: [(e.kind, e.gradient.name if e.gradient else None, e.blend, round(e.strength, 3))
                        for e in g.vertx_stack.effects] for g in stacks()}
    grads = {o.name: (o.vertx_gradient.core.name, bool(o.users_collection)) for o in bpy.data.objects
             if o.vertx_gradient.core}
    ours = sorted(g.name for g in bpy.data.node_groups if g.get("vertx_group") or g.vertx_stack.is_stack)
    shown = {o.name: (members.stack_of(o).name, vx.evaluated(o, LAYER).tobytes()) for o in bpy.data.objects
             if o.type == 'MESH' and not o.vertx_gradient.core and members.stack_of(o)}
    return dict(colls=colls, effects=effects, grads=grads, ours=ours, shown=shown)


def check(w, what):
    """Every effect's gradient is a live object (or none: the Outliner's Delete frees it); every stack and gradient
    group of ours is used (counted with user_map: user counts can be off after an undo). The shared sRGB groups may
    be unused (stack/copies.py)."""
    for g in stacks():
        for e in g.vertx_stack.effects:
            if e.kind == 'GRADIENT' and e.gradient is not None:
                assert e.gradient.name in bpy.data.objects, f"{what}: {g.name} {e.gradient}"
    ours = [g for g in bpy.data.node_groups if g.vertx_stack.is_stack or g.get("vertx_group", "").startswith("gradient")]
    unused = [g.name for g, users in bpy.data.user_map(subset=ours).items() if not users]
    assert not unused, f"{what}: unused groups of ours {unused}"


def settle():
    yield from drawn("viewport")
    yield from wait_settled()
    yield from drawn("viewport")


def same(a, b, what):
    for k in a:
        assert a[k] == b[k], f"{what}: {k}\n  {a[k]}\n  {b[k]}"


def undo_redo(before, after, what):
    """Ctrl+Z gives `before`, Ctrl+Shift+Z `after` again."""
    yield from ctrl_z(*VIEW)
    yield from settle()
    w = world()
    check(w, what + ", Ctrl+Z")
    same(before, w, what + ", Ctrl+Z")
    yield from ctrl_z(*VIEW, redo=True)
    yield from settle()
    w = world()
    check(w, what + ", Ctrl+Shift+Z")
    same(after, w, what + ", Ctrl+Shift+Z")


class VXTEST_OT_duplicate_collection(bpy.types.Operator):
    """The Outliner's Duplicate Collection, with an undo step pushed after it as a click on it does (a key bound in the
    Outliner's keymap from Python does not reach it under simulated input)."""
    bl_idname = "vxtest.duplicate_collection"
    bl_label = "Duplicate Collection (test)"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        area = next(a for a in context.window.screen.areas if a.type == 'OUTLINER')
        with context.temp_override(area=area, region=region(area, 'WINDOW')):
            return bpy.ops.outliner.collection_duplicate()


def grads():
    return sorted(o.name for o in bpy.data.objects if o.vertx_gradient.core)


def step(what, keys, done):
    """Press `keys` (a generator of input), wait for `done()`, settle; returns the world after it, checked."""
    yield from keys
    yield from wait_until(done, what)
    yield from settle()
    w = world()
    check(w, what)
    return w


def scenario():
    load_addon()
    path = os.path.join(SCRATCH, "copies.blend")
    shutil.copy(os.path.join(vx.ROOT, "tests", "manual", "m2", "m2_g_copies.blend"), path)
    bpy.ops.wm.open_mainfile(filepath=path)
    yield from settle()
    draws, errors = show_effects_panel()
    bpy.utils.register_class(VXTEST_OT_duplicate_collection)
    bind_keys({'F5': ("vxtest.duplicate_collection", {}), 'F6': ("vertx_artist.stack_remove", {})})
    gname = grads()[0]
    w0 = world()
    check(w0, "start")

    def tap(k, **mods):
        key(k, *VIEW, **mods)
        yield PACE

    # Ctrl+C / Ctrl+V of the gradient: the copy is in no stack (nothing else changes); Ctrl+Z, Ctrl+Shift+Z
    vx.activate(bpy.data.objects[gname])
    yield from settle()
    yield from tap('C', ctrl=True)
    w = yield from step("paste", tap('V', ctrl=True), lambda: len(grads()) == 2)
    assert w["effects"] == w0["effects"] and w["shown"] == w0["shown"], "the pasted gradient joined a stack"
    yield from undo_redo(w0, w, "paste")
    yield from ctrl_z(*VIEW)
    yield from settle()
    same(w0, world(), "paste undone")

    # Shift+D of the gradient, moved and confirmed: a second row right after the original's
    vx.activate(bpy.data.objects[gname])
    yield from settle()
    before = world()
    keys = (k for ks in (tap('D', shift=True), tap('LEFT_SHIFT'), tap('X'), tap('TWO'), tap('RET')) for k in ks)
    w = yield from step("Shift+D", keys, lambda: len(grads()) == 2 and not win().modal_operators)
    stack = w0["colls"]["Original"][0]
    assert [e[1] for e in w["effects"][stack]] == [gname, grads()[1]], w["effects"]
    assert bpy.data.node_groups[stack].vertx_stack.active_index == 1, "the copy (active object) has the active row"
    assert len({core for core, _ in w["grads"].values()}) == 2, "the copy shares its original's node groups"
    yield from undo_redo(before, w, "Shift+D")
    yield from ctrl_z(*VIEW)
    yield from settle()
    same(w0, world(), "Shift+D undone")

    # Duplicate Collection (Outliner): the copy gets its own stack and gradient
    outliner = region(next(a for a in win().screen.areas if a.type == 'OUTLINER'), 'WINDOW')
    x, y = outliner.x + 90, outliner.y + outliner.height - 33  # the "Original" row (second row, file's layout)
    move(x, y); yield PACE
    press(x, y); yield PACE
    release(x, y)
    yield from wait_until(lambda: bpy.context.view_layer.active_layer_collection.name == "Original",
                          "a click on the Original row")
    yield from settle()
    w = yield from step("Duplicate Collection", tap('F5'), lambda: len(bpy.data.collections) == 2)
    copy = next(c for c in w["colls"] if c != "Original")
    assert w["colls"][copy][0] not in (None, stack), w["colls"]
    assert [e[1] for e in w["effects"][w["colls"][copy][0]]] == [g for g in grads() if g != gname]
    yield from undo_redo(w0, w, "Duplicate Collection")
    yield from ctrl_z(*VIEW)
    yield from settle()
    same(w0, world(), "Duplicate Collection undone")

    # Delete (the viewport's Delete key): the row stays, marked deleted, out of the colours
    vx.activate(bpy.data.objects[gname])
    yield from settle()
    w = yield from step("Delete", tap('DEL'), lambda: not bpy.data.objects[gname].users_collection)
    e = bpy.data.node_groups[stack].vertx_stack.effects[0]
    assert e.gone() and w["shown"] != w0["shown"]
    yield from undo_redo(w0, w, "Delete")
    yield from ctrl_z(*VIEW)
    yield from settle()
    same(w0, world(), "Delete undone")

    # the same from the Outliner: click the gradient's row, Delete over it
    x, y = outliner.x + 90, outliner.y + outliner.height - 54  # the "Gradient" row (third row)
    move(x, y); yield PACE
    press(x, y); yield PACE
    release(x, y)
    yield from wait_until(lambda: bpy.context.view_layer.objects.active.name == gname, "a click on the Gradient row")
    yield from settle()
    w = yield from step("Outliner Delete", (k for k in [key('DEL', x, y), PACE] if k is not None),
                        lambda: gname not in bpy.data.objects or not bpy.data.objects[gname].users_collection)
    assert bpy.data.node_groups[stack].vertx_stack.effects[0].gone() and w["shown"] != w0["shown"]
    yield from undo_redo(w0, w, "Outliner Delete")
    yield from ctrl_z(*VIEW)
    yield from settle()
    same(w0, world(), "Outliner Delete undone")

    # Ctrl+C / Ctrl+V of the mesh with its gradient: the mesh joins the stack it lands in, as a step of its own (one
    # Ctrl+Z gives the paste, the mesh on the copy of the stack it brought along), the gradient is in none
    vx.activate(bpy.data.objects[gname])
    bpy.data.objects["Pillar"].select_set(True)
    yield from settle()
    yield from tap('C', ctrl=True)
    w = yield from step("paste of both", tap('V', ctrl=True), lambda: len(grads()) == 2)
    assert w["effects"] == w0["effects"] and len(w["shown"]) == 2, w["shown"].keys()
    assert w["shown"]["Pillar.001"][0] == stack
    yield from ctrl_z(*VIEW)
    yield from settle()
    pasted = world()
    check(pasted, "paste of both, before joining")
    assert pasted["shown"]["Pillar.001"][0] not in (None, stack), pasted["shown"]
    yield from undo_redo(w0, pasted, "paste of both")
    yield from ctrl_z(*VIEW, redo=True)
    yield from settle()
    same(w, world(), "paste of both, joined again")
    for _ in range(2):
        yield from ctrl_z(*VIEW)
        yield from settle()
    same(w0, world(), "paste of both undone")

    # Remove Effects (the panel's trash button, confirmed with Enter): everything of the stack goes; one Ctrl+Z
    # brings it all back
    vx.activate(bpy.data.objects["Pillar"])
    yield from settle()

    def remove_confirmed():
        yield from tap('F6')
        yield from tap('RET')
    w = yield from step("Remove Effects", remove_confirmed(), lambda: not grads())
    assert w["effects"] == {} and w["colls"]["Original"][0] is None and w["shown"] == {}
    assert all(n.startswith("VertX sRGB") for n in w["ours"]), w["ours"]
    yield from undo_redo(w0, w, "Remove Effects")

    props = next(a for a in win().screen.areas if a.type == 'PROPERTIES')
    n = draws[0]
    props.tag_redraw()
    yield from wait_until(lambda: draws[0] > n, "the Effects panel drawn")
    assert not errors, errors[:1]
    print("copies: paste, Shift+D, Duplicate Collection, Delete (twice), paste of both, Remove Effects; each undone "
          "and redone: ok", flush=True)


start(scenario)
