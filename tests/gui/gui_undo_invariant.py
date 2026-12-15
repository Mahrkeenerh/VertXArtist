"""Real input and real Ctrl+Z past the point where something the handlers point at was made (stack/copies.py, Undo):
a mesh moved into a stacked collection (it does not join by itself: the panel's Join button), a new mesh in one (it
joins at once, as a step of its own), Duplicate Linked and Duplicate Collection of a collection named after its
copy ("Part.005" duplicated is "Part.001"), with a mask on a gradient outside it. After every step no pointer of ours
points at a freed datablock, every mesh evaluates, the Effects panel draws for every object, and the states match."""
import os
import shutil
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

# run_all: TOOLS only (the panel location only moves the colour tools)
VIEW = (700, 450)


def live(coll):
    return {x.as_pointer() for x in coll}


def dangling():
    """Pointers of ours (modifiers, collections, effects, gradients, group and object nodes) to no live datablock."""
    obs, ngs = live(bpy.data.objects), live(bpy.data.node_groups)
    bad = [(o.name, md.name) for o in bpy.data.objects for md in o.modifiers
           if md.type == 'NODES' and md.node_group is not None and md.node_group.as_pointer() not in ngs]
    bad += [(o.name, "core") for o in bpy.data.objects
            if o.vertx_gradient.core is not None and o.vertx_gradient.core.as_pointer() not in ngs]
    bad += [(c.name, "stack") for c in [*bpy.data.collections, *(s.collection for s in bpy.data.scenes)]
            if c.vertx_stack is not None and c.vertx_stack.as_pointer() not in ngs]
    for g in bpy.data.node_groups:
        bad += [(g.name, "effect") for e in g.vertx_stack.effects
                if e.gradient is not None and e.gradient.as_pointer() not in obs]
        bad += [(g.name, n.name) for n in g.nodes if n.type == 'GROUP' and n.node_tree is not None
                and n.node_tree.as_pointer() not in ngs]
        bad += [(g.name, n.name) for n in g.nodes if n.type == 'OBJECT_INFO' and n.inputs[0].default_value is not None
                and n.inputs[0].default_value.as_pointer() not in obs]
    return bad


def world():
    """{mesh: (collections, stack it runs)}, {stack: (effects' gradients and masks, collections claiming it)}."""
    members = vx.mod("stack.members")
    meshes = {o.name: (sorted(c.name for c in o.users_collection), getattr(members.stack_of(o), "name", None))
              for o in bpy.data.objects if o.type == 'MESH' and not o.vertx_gradient.core}
    stacks = {g.name: ([(e.gradient.name if e.gradient else None, e.mask) for e in g.vertx_stack.effects],
                       sorted(c.name for c in members.collections_of(g))) for g in members.stacks()}
    masks = {o.name: sorted(a.name for a in o.data.attributes if a.name.startswith("Mask"))
             for o in bpy.data.objects if o.type == 'MESH'}
    return dict(meshes=meshes, stacks=stacks, masks=masks)


def touch(what, panel):
    """Every mesh evaluated, the Effects panel drawn for every object, no dangling pointer."""
    bad = dangling()
    assert not bad, f"{what}: dangling {bad}"
    draws, errors = panel
    props = next(a for a in win().screen.areas if a.type == 'PROPERTIES')
    active = bpy.context.view_layer.objects.active
    for o in [o for o in bpy.data.objects if o.type == 'MESH' and o.users_collection]:
        ev = o.evaluated_get(bpy.context.evaluated_depsgraph_get())
        ev.to_mesh()
        ev.to_mesh_clear()
        bpy.context.view_layer.objects.active = o  # (no selection change: the Outliner keeps its selected row)
        n = draws[0]
        props.tag_redraw()
        yield from wait_until(lambda: draws[0] > n, "the Effects panel drawn")
    assert not errors, f"{what}: {errors[:1]}"
    bpy.context.view_layer.objects.active = active
    yield from settle()


def settle():
    yield from drawn("viewport")
    yield from wait_settled()
    yield from drawn("viewport")


def undo(states, what, panel):
    """Ctrl+Z from the last of `states` back to the first, then Ctrl+Shift+Z forward again: each step gives the state
    recorded there, and touch() holds."""
    for i in range(len(states) - 2, -1, -1):
        yield from ctrl_z(*VIEW)
        yield from settle()
        yield from touch(f"{what}: Ctrl+Z to {i}", panel)
        assert world() == states[i], f"{what}: Ctrl+Z to {i}\n  {world()}\n  {states[i]}"
    for i in range(1, len(states)):
        yield from ctrl_z(*VIEW, redo=True)
        yield from settle()
        yield from touch(f"{what}: Ctrl+Shift+Z to {i}", panel)
        assert world() == states[i], f"{what}: Ctrl+Shift+Z to {i}\n  {world()}\n  {states[i]}"


def mesh(name, coll, x):
    me = bpy.data.meshes.new(name)
    me.from_pydata([(x, 0, 0), (x + 1, 0, 0), (x + 1, 1, 1), (x, 1, 1)], [], [(0, 1, 2, 3)])
    me.color_attributes.active_color = me.color_attributes.new("Color", 'BYTE_COLOR', 'CORNER')
    ob = bpy.data.objects.new(name, me)
    coll.objects.link(ob)
    return ob


def new_collection(name):
    c = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(c)
    return c


class VXTEST_OT_call(bpy.types.Operator):
    """Runs CALLS[name] as one undo step (a key bound to it acts as a click on a button would)."""
    bl_idname = "vxtest.call"
    bl_label = "Test Call"
    bl_options = {'REGISTER', 'UNDO'}
    name: bpy.props.StringProperty()

    def execute(self, context):
        return CALLS[self.name](context) or {'FINISHED'}


CALLS = {}


def outliner(op):
    area = next(a for a in bpy.context.window.screen.areas if a.type == 'OUTLINER')
    with bpy.context.temp_override(area=area, region=region(area, 'WINDOW')):
        return op()


def click_row(name):
    """Click the Outliner's rows from the second down until the collection `name` is the active one (a selected
    collection row is what the Outliner's Duplicate acts on)."""
    outl = region(next(a for a in win().screen.areas if a.type == 'OUTLINER'), 'WINDOW')
    for row in range(5):
        x, y = outl.x + 90, outl.y + outl.height - 33 - 21 * row  # (rows 21 px apart, factory layout)
        move(x, y); yield PACE
        press(x, y); yield PACE
        release(x, y)
        yield from settle()
        if bpy.context.view_layer.active_layer_collection.name == name:
            return
    raise AssertionError(f"no Outliner row for {name}")


def step(k, what):
    yield from run_key(k, what)
    yield from settle()
    return world()


def scenario():
    load_addon()
    path = os.path.join(SCRATCH, "invariant.blend")
    shutil.copy(os.path.join(vx.ROOT, "tests", "manual", "m2", "m2_g_copies.blend"), path)
    bpy.ops.wm.open_mainfile(filepath=path)  # (for its window layout: Properties on Object Data, an Outliner)
    yield from drawn("viewport")
    vx.clear_scene()
    for c in list(bpy.data.collections):
        bpy.data.collections.remove(c)
    for g in list(bpy.data.node_groups):
        bpy.data.node_groups.remove(g)
    part, a, b = new_collection("Part.005"), new_collection("Q"), new_collection("R")  # Part.005: 2nd row
    p = mesh("P", part, 0)
    mesh("S", a, 3)
    mesh("M", b, 6)
    bpy.context.view_layer.update()
    vx.activate(p)  # Part.005: a stack with a masked gradient that lies outside the collection
    bpy.ops.vertx_artist.stack_create()
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.vertx_artist.effect_add(kind='GRADIENT')
    bpy.ops.object.mode_set(mode='OBJECT')
    gob = part.vertx_stack.vertx_stack.effects[0].gradient
    bpy.context.scene.collection.objects.link(gob)
    part.objects.unlink(gob)
    bpy.ops.ed.undo_push(message="setup")  # (operators called from Python push no step)
    yield from settle()
    panel = show_effects_panel()
    bpy.utils.register_class(VXTEST_OT_call)

    def coll(name):  # (by name: an undo reloads them)
        return bpy.data.collections[name]
    CALLS.update(move=lambda ctx: (coll("Q").objects.link(bpy.data.objects["M"]),
                                   coll("R").objects.unlink(bpy.data.objects["M"])) and None,
                 add=lambda ctx: mesh("Cube", coll("Q"), 9) and None,
                 linked=lambda ctx: outliner(bpy.ops.outliner.collection_duplicate_linked),
                 duplicate=lambda ctx: outliner(bpy.ops.outliner.collection_duplicate))
    bind_keys({'F5': ("vertx_artist.stack_create", {}), **{k: ("vxtest.call", {"name": n}) for k, n in
               (('F6', "move"), ('F7', "add"), ('F8', "linked"), ('F9', "duplicate"))}})
    yield from touch("start", panel)

    # Duplicate Linked, then Duplicate Collection of Part.005 (copies named Part.001, Part.002 sort before it)
    for k, what in (('F8', "Duplicate Linked"), ('F9', "Duplicate Collection")):
        yield from click_row("Part.005")
        states = [world()]
        w = yield from step(k, what)
        states.append(w)
        copy = next(c for c in w["stacks"] if c not in states[0]["stacks"])
        assert w["meshes"]["P"] == states[0]["meshes"]["P"] and w["stacks"]["VertX Part.005"] == \
            states[0]["stacks"]["VertX Part.005"], f"{what}: the original changed"
        assert w["masks"]["P"] == states[0]["masks"]["P"], f"{what}: the original's mask changed"
        assert w["stacks"][copy][0] == [] and w["stacks"][copy][1][0] < "Part.005", w["stacks"][copy]
        yield from undo(states, what, panel)
    vx.activate(bpy.data.objects["S"])

    # A mesh moved into a stacked collection keeps what it ran (nothing) until Join; Ctrl+Z past the stack's creation
    states = [world()]
    states.append((yield from step('F5', "Create Effects on Q")))
    assert states[-1]["meshes"]["S"][1] == "VertX Q"
    states.append((yield from step('F6', "M moved into Q")))
    assert states[-1]["meshes"]["M"] == (["Q"], None), states[-1]["meshes"]
    vx.activate(bpy.data.objects["M"])
    yield from settle()
    assert bpy.ops.vertx_artist.stack_create.poll(), "no Join button for the moved mesh"
    states.append((yield from step('F5', "Join")))
    assert states[-1]["meshes"]["M"] == (["Q"], "VertX Q")
    yield from undo(states, "move and Join", panel)

    # A new mesh in a stacked collection joins at once, as a step of its own (Ctrl+Z of a later step keeps it joined)
    states = [world()]
    yield from run_key('F7', "a new mesh in Q")
    yield from settle()
    assert world()["meshes"]["Cube"] == (["Q"], "VertX Q"), world()["meshes"]
    cube = world()
    cube["meshes"]["Cube"] = (["Q"], None)
    states += [cube, world()]  # the add itself, then its joining
    yield from undo(states, "new mesh", panel)
    print("undo invariant: move + Join, new mesh, Duplicate Linked, Duplicate Collection; each undone and redone, "
          "nothing dangling: ok", flush=True)


start(scenario)
