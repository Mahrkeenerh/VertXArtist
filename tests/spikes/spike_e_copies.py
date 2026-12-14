"""Spike e: copy / duplicate detection and repair for the stack data model.

Standalone. Registers its own minimal PropertyGroups (prefix vxspike_). Runs ONE scenario per
Blender process, inside a GUI session under xvfb (real operator and undo context):

  SCEN=<name> [VX_REPAIR=0|1|2] [VX_DUPNT=1] xvfb-run -a -s "-screen 0 1600x900x24" \
    /opt/games/steam_library/steamapps/common/Blender/blender --factory-startup \
    --enable-event-simulate --gpu-backend opengl --python tests/spikes/spike_e_copies.py

  SCEN=list prints the scenario names.  VX_REPAIR=0 observe only; 1 repair inside the
  depsgraph handler; 2 repair deferred to a timer.  VX_DUPNT=1 turns on Preferences > Editing >
  Duplicate Data > Node Tree.  Output lines start with "SNAP|", "UPD|", "RES|".
Run all scenarios: tests/spikes/run_spike_e.sh
"""
import os
import sys
import json
import uuid

sys.dont_write_bytecode = True

import bpy
from bpy.app.handlers import persistent

SCRATCH = "/tmp/claude-1000/s/654663248050/scratchpad/spike-copies"
REPAIR = int(os.environ.get("VX_REPAIR", "0"))
SCEN = os.environ.get("SCEN", "list")

# --------------------------------------------------------------------------- data model


class VXSpikeEntry(bpy.types.PropertyGroup):
    kind: bpy.props.StringProperty(default="GRADIENT")
    strength: bpy.props.FloatProperty(default=1.0)
    gradient: bpy.props.PointerProperty(type=bpy.types.Object)


class VXSpikeStack(bpy.types.PropertyGroup):
    base_name: bpy.props.StringProperty(default="Col")
    active_index: bpy.props.IntProperty()
    entries: bpy.props.CollectionProperty(type=VXSpikeEntry)
    # tie-break marker: NAME (string, drags nothing along on append / paste) of the collection this
    # stack belongs to. Only used when no registered gradient entry decides which collection is
    # the original.
    home_name: bpy.props.StringProperty()
    # experiment only (VX_HOME=1): a real pointer, to measure how much it drags along on paste
    home: bpy.props.PointerProperty(type=bpy.types.Collection)


def _is_node_tree(self, ntree):
    return ntree.bl_idname == "GeometryNodeTree"


CLASSES = (VXSpikeEntry, VXSpikeStack)


def register_model():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.NodeTree.vxspike = bpy.props.PointerProperty(type=VXSpikeStack)
    bpy.types.Collection.vxspike_stack = bpy.props.PointerProperty(
        type=bpy.types.NodeTree, poll=_is_node_tree)
    bpy.types.Object.vxspike_stack = bpy.props.PointerProperty(
        type=bpy.types.NodeTree, poll=_is_node_tree)
    # identity of a gradient object; copied verbatim by Blender, which is exactly what lets the
    # repair pair a copy with its original
    bpy.types.Object.vxspike_uid = bpy.props.StringProperty()


# --------------------------------------------------------------------------- build / observe


def make_stack(name="VX_Stack"):
    ng = bpy.data.node_groups.new(name, "GeometryNodeTree")
    ng.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    ng.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    i = ng.nodes.new("NodeGroupInput")
    o = ng.nodes.new("NodeGroupOutput")
    ng.links.new(i.outputs[0], o.inputs[0])
    return ng


def make_mesh_obj(name, coll, edges_only=False, x=0.0):
    me = bpy.data.meshes.new(name)
    if edges_only:
        me.from_pydata([(0, 0, 0), (1, 0, 1), (2, 0, 0)], [(0, 1), (1, 2)], [])
    else:
        me.from_pydata([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [], [(0, 1, 2, 3)])
    me.update()
    ob = bpy.data.objects.new(name, me)
    ob.location.x = x
    coll.objects.link(ob)
    return ob


def build(scene=None):
    scene = scene or bpy.context.scene
    coll = bpy.data.collections.new("Model")
    scene.collection.children.link(coll)
    ng = make_stack()
    ng.vxspike.home_name = coll.name
    if os.environ.get("VX_HOME", "0") == "1":
        ng.vxspike.home = coll
    coll.vxspike_stack = ng
    for n, x in (("MeshA", 0.0), ("MeshB", 3.0)):
        ob = make_mesh_obj(n, coll, x=x)
        md = ob.modifiers.new("VertX", "NODES")
        md.node_group = ng
    for n, x in (("GradA", 0.0), ("GradB", 3.0)):
        g = make_mesh_obj(n, coll, edges_only=True, x=x)
        g.location.y = 2.0
        g.vxspike_stack = ng
        g.vxspike_uid = uuid.uuid4().hex[:8]
        e = ng.vxspike.entries.add()
        e.gradient = g
        e.strength = 0.3 if n == "GradA" else 0.7
    for ob in coll.objects:
        ob.select_set(False)
    bpy.context.view_layer.update()
    return coll, ng


def nm(idb):
    return idb.name if idb else None


def snap(label):
    """Print the whole relevant pointer state."""
    out = {"label": label, "collections": {}, "objects": {}, "groups": {}}
    for c in bpy.data.collections:
        out["collections"][c.name] = {
            "stack": nm(c.vxspike_stack), "objs": sorted(o.name for o in c.objects),
            "lib": nm(c.library), "users": c.users,
            "in_scene": c.name in {x.name for x in bpy.context.scene.collection.children_recursive}}
    sc = bpy.context.scene.collection
    out["scene_coll"] = {"stack": nm(sc.vxspike_stack) if hasattr(sc, "vxspike_stack") else "n/a",
                         "objs": sorted(o.name for o in sc.objects)}
    for o in bpy.data.objects:
        d = {"uid": o.vxspike_uid, "data": nm(o.data), "colls": sorted(c.name for c in o.users_collection)}
        if o.vxspike_stack:
            d["grad_stack"] = o.vxspike_stack.name
        mods = [(m.name, nm(m.node_group)) for m in o.modifiers if m.type == "NODES"]
        if mods:
            d["mods"] = mods
        out["objects"][o.name] = d
    for g in bpy.data.node_groups:
        out["groups"][g.name] = {
            "users": g.users, "fake": g.use_fake_user, "home": g.vxspike.home_name,
            "entries": ["%s@%.1f" % (nm(e.gradient), e.strength) for e in g.vxspike.entries], "lib": nm(g.library)}
    if os.environ.get("VX_JSON") == "1":
        print("SNAP|" + json.dumps(out, sort_keys=True), flush=True)
    else:
        L = ["SNAP|== " + label]
        for k, v in sorted(out["groups"].items()):
            L.append("SNAP|  G %s users=%d home=%s entries=%s" % (k, v["users"], v["home"], v["entries"]))
        for k, v in sorted(out["collections"].items()):
            L.append("SNAP|  C %s stack=%s objs=%s%s" % (k, v["stack"], v["objs"], "" if v["in_scene"] else " (NOT IN SCENE)"))
        if out["scene_coll"]["objs"]:
            L.append("SNAP|  SC objs=%s" % out["scene_coll"]["objs"])
        for k, v in sorted(out["objects"].items()):
            L.append("SNAP|  O %s uid=%s %s%s%s" % (k, v["uid"] or "-", v["colls"], " grad->%s" % v["grad_stack"] if "grad_stack" in v else "",
                                           " mod->%s" % v["mods"][0][1] if "mods" in v else ""))
        print("\n".join(L), flush=True)
    return out


# --------------------------------------------------------------------------- handler log


LOG = []


@persistent
def log_post(scene, depsgraph):
    ups = []
    for u in depsgraph.updates:
        ups.append("%s:%s%s%s%s" % (
            type(u.id).__name__, u.id.name,
            "g" if u.is_updated_geometry else "", "t" if u.is_updated_transform else "",
            "s" if u.is_updated_shading else ""))
    flags = [t for t in ("OBJECT", "COLLECTION", "NODETREE", "MESH", "SCENE")
             if depsgraph.id_type_updated(t)]
    LOG.append((ups, flags))
    if os.environ.get("VX_LOGUPD", "1") == "1":
        print("UPD|%s|%s" % (",".join(flags), " ".join(ups)), flush=True)


# --------------------------------------------------------------------------- repair
# (filled in by the detection / repair section below)

REPAIR_LOG = []


def entry_for(stack, ob):
    for i, e in enumerate(stack.vxspike.entries):
        if e.gradient is ob:
            return i, e
    return None, None


def _copy_entry_settings(src, dst):
    dst.kind = src.kind
    dst.strength = src.strength


def _fresh_uid():
    return uuid.uuid4().hex[:8]


def _stack_of(o):
    if o.vxspike_stack:
        return o.vxspike_stack
    for m in o.modifiers:
        if m.type == "NODES" and m.node_group is not None and m.node_group.vxspike.home_name:
            return m.node_group
    return None


def _uses(o, s):
    return _stack_of(o) is s


def repair():
    """Detect copies from file data alone and repair. Returns list of action strings.

    Idempotent: a second call right after a repair does nothing.
    """
    actions = []

    # ---- (ii) duplicated collection --------------------------------------------------------
    claimants = {}
    # data collections first, scene master collections last (they are not in bpy.data.collections)
    all_claimants = list(bpy.data.collections) + [sc.collection for sc in bpy.data.scenes]
    for c in all_claimants:
        s = c.vxspike_stack
        if s is not None and s.library is None:
            claimants.setdefault(s.name, (s, []))[1].append(c)
    for s, colls in [v for v in claimants.values()]:
        registered = {e.gradient for e in s.vxspike.entries if e.gradient}

        def holds(c):                # entry inside c or any child collection
            return any(o in registered for o in c.all_objects)

        def holds_direct(c):         # entry directly in c (disambiguates nested claimants)
            return any(o in registered for o in c.objects)

        if len(colls) == 1:
            s.vxspike.home_name = colls[0].name      # follows renames
            continue
        holders = [c for c in colls if holds_direct(c)] or [c for c in colls if holds(c)]
        if len(holders) > 1:
            actions.append("AMBIGUOUS %s: %d collections hold its entries, left alone" % (s.name, len(holders)))
            continue
        if holders:
            original = holders[0]
        else:
            by_home = [c for c in colls if c.name == s.vxspike.home_name]
            original = by_home[0] if by_home else sorted(colls, key=lambda c: c.name)[0]
        s.vxspike.home_name = original.name
        for c in colls:
            if c is original or holds(c):    # a claimant that contains entries is not a disjoint copy
                continue
            objs = list(c.all_objects)
            if c.name not in bpy.data.collections:
                # scene master collection copied by "Scene > Full Copy": its sub-collections were
                # already handled above; a master that no longer references the stack is stale
                if not any(_uses(o, s) for o in objs):
                    alt = next((_stack_of(o) for o in objs if _stack_of(o)), None)
                    c.vxspike_stack = alt
                    actions.append("stale-master %s -> %s" % (c.name, nm(alt)))
                    continue
            new = s.copy()
            new.vxspike.home_name = c.name
            orph = [o for o in objs if o.vxspike_stack is s and entry_for(s, o)[0] is None]
            by_uid = {}
            for o in orph:
                if o.vxspike_uid:
                    by_uid.setdefault(o.vxspike_uid, o)
            ents = new.vxspike.entries
            for i in reversed(range(len(ents))):
                src_uid = ents[i].gradient.vxspike_uid if ents[i].gradient else ""
                twin = by_uid.pop(src_uid, None) if src_uid else None
                if twin is not None:
                    ents[i].gradient = twin
                else:
                    ents.remove(i)                    # that gradient lives outside this collection
            mapped = {e.gradient for e in ents}
            for o in orph:
                if o not in mapped:
                    ents.add().gradient = o           # copy without a twin (uid missing): new entry
            for o in objs:
                if o.vxspike_stack is s:
                    o.vxspike_stack = new
                    o.vxspike_uid = _fresh_uid()
                for m in o.modifiers:
                    if m.type == "NODES" and m.node_group is s:
                        m.node_group = new
            c.vxspike_stack = new
            actions.append("dup-collection %s: own stack %s (%d entries)" % (c.name, new.name, len(ents)))

    # ---- (i) orphan gradient: points at a stack that has no entry pointing back ---------------
    for ob in list(bpy.data.objects):
        s = ob.vxspike_stack
        if s is None or s.library is not None:
            continue
        if entry_for(s, ob)[0] is not None:
            continue
        src_i = None
        if ob.vxspike_uid:
            for i, e in enumerate(s.vxspike.entries):
                if e.gradient is not None and e.gradient.vxspike_uid == ob.vxspike_uid:
                    src_i = i
                    break
        e = s.vxspike.entries.add()
        e.gradient = ob
        if src_i is not None:
            _copy_entry_settings(s.vxspike.entries[src_i], e)
            s.vxspike.entries.move(len(s.vxspike.entries) - 1, src_i + 1)
        ob.vxspike_uid = _fresh_uid()
        actions.append("orphan-gradient %s -> new entry in %s (clone of #%s)" % (ob.name, s.name, src_i))
    return actions


def check():
    """Invariants that must hold after repair. Returns list of problems."""
    bad = []
    owners = {}
    for c in bpy.data.collections:
        if c.vxspike_stack:
            owners.setdefault(c.vxspike_stack.name, []).append(c.name)
    for k, v in owners.items():
        if len(v) > 1:
            bad.append("stack %s claimed by %s" % (k, v))
    for g in bpy.data.node_groups:
        for e in g.vxspike.entries:
            if e.gradient is None or e.gradient.vxspike_stack is not g:
                bad.append("entry in %s -> %s does not point back" % (g.name, nm(e.gradient)))
        seen = [nm(e.gradient) for e in g.vxspike.entries]
        if len(seen) != len(set(seen)):
            bad.append("duplicate entries in %s: %s" % (g.name, seen))
    for o in bpy.data.objects:
        if o.vxspike_stack and not any(e.gradient is o for e in o.vxspike_stack.vxspike.entries):
            bad.append("gradient %s has no entry in %s" % (o.name, o.vxspike_stack.name))
        for m in o.modifiers:
            if m.type == "NODES" and m.node_group and m.node_group.vxspike is not None:
                for c in o.users_collection:
                    if c.vxspike_stack and c.vxspike_stack is not m.node_group:
                        bad.append("mesh %s (in %s): modifier -> %s but collection stack %s"
                                   % (o.name, c.name, m.node_group.name, c.vxspike_stack.name))
    for g in bpy.data.node_groups:      # uids only need to be unique inside one stack
        uids = [e.gradient.vxspike_uid for e in g.vxspike.entries if e.gradient]
        if len(uids) != len(set(uids)):
            bad.append("duplicate gradient uids inside %s: %s" % (g.name, uids))
    return bad


_pending = [False]


def _deferred():
    _pending[0] = False
    a = repair()
    if a:
        REPAIR_LOG.extend(a)
        print("REPAIR|deferred|" + "; ".join(a), flush=True)
    return None


@persistent
def repair_load_post(*_a):
    """Detection must work from file data alone: also run once after every file load."""
    a = repair()
    if a:
        REPAIR_LOG.extend(a)
        print("REPAIR|load_post|" + "; ".join(a), flush=True)


@persistent
def repair_post(scene, depsgraph):
    if REPAIR == 1:
        a = repair()
        if a:
            REPAIR_LOG.extend(a)
            print("REPAIR|inline|" + "; ".join(a), flush=True)
    elif REPAIR == 2 and not _pending[0]:
        _pending[0] = True
        bpy.app.timers.register(_deferred, first_interval=0.05)


# --------------------------------------------------------------------------- GUI helpers


def win():
    return bpy.context.window_manager.windows[0]


def area_of(t):
    for a in win().screen.areas:
        if a.type == t:
            return a
    raise RuntimeError("no area " + t)


def override(t):
    a = area_of(t)
    r = next(r for r in a.regions if r.type == "WINDOW")
    return bpy.context.temp_override(window=win(), area=a, region=r)


MOUSE = [800, 450]


def mouse_to(t):
    a = area_of(t)
    MOUSE[:] = [a.x + a.width // 2, a.y + a.height // 2]
    win().event_simulate(type="MOUSEMOVE", value="NOTHING", x=MOUSE[0], y=MOUSE[1])


def key(k, release=True, **mods):
    """Press (+release) with explicit mouse coordinates, like the working gui_undo_test."""
    win().event_simulate(type=k, value="PRESS", x=MOUSE[0], y=MOUSE[1], **mods)
    if release:
        win().event_simulate(type=k, value="RELEASE", x=MOUSE[0], y=MOUSE[1], **mods)


def select_only(objs, active=None):
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for o in objs:
        o.select_set(True)
    if active or objs:
        bpy.context.view_layer.objects.active = active or objs[0]


# --------------------------------------------------------------------------- scenarios
# each is a generator: yield seconds to wait.  `S` is a dict shared state.


def sc_dup_grad_shiftd():
    snap("before")
    select_only([bpy.data.objects["GradA"]])
    yield 0.3
    mouse_to("VIEW_3D")
    yield 0.3
    key("D", shift=True)
    yield 0.6
    print("DBG modal", [o.bl_idname for o in win().modal_operators], bpy.context.view_layer.objects.active, [o.name for o in bpy.context.view_layer.objects if o.select_get()], flush=True)
    key("RET")
    yield 0.6
    snap("after")


def sc_dup_grad_alt_d():
    snap("before")
    select_only([bpy.data.objects["GradA"]])
    yield 0.3
    mouse_to("VIEW_3D")
    yield 0.3
    key("D", alt=True)
    yield 0.4
    key("RET")
    yield 0.6
    snap("after")


def sc_dup_grad_op():
    snap("before")
    select_only([bpy.data.objects["GradA"]])
    with override("VIEW_3D"):
        bpy.ops.object.duplicate()
    yield 0.6
    snap("after")


def sc_dup_collection():
    snap("before")
    with override("OUTLINER"):
        bpy.ops.outliner.select_all(action="SELECT")
        bpy.ops.outliner.collection_duplicate()
    yield 0.6
    snap("after")


def sc_dup_collection_linked():
    snap("before")
    with override("OUTLINER"):
        bpy.ops.outliner.select_all(action="SELECT")
        bpy.ops.outliner.collection_duplicate_linked()
    yield 0.6
    snap("after")


def sc_dup_all_objects_shiftd():
    snap("before")
    select_only(list(bpy.data.collections["Model"].objects))
    yield 0.3
    mouse_to("VIEW_3D")
    yield 0.3
    key("D", shift=True)
    yield 0.4
    key("RET")
    yield 0.6
    snap("after")


def sc_dup_all_objects_op():
    snap("before")
    select_only(list(bpy.data.collections["Model"].objects))
    with override("VIEW_3D"):
        bpy.ops.object.duplicate()
    yield 0.6
    snap("after")


def sc_copy_paste():
    snap("before")
    select_only(list(bpy.data.collections["Model"].objects))
    with override("VIEW_3D"):
        bpy.ops.view3d.copybuffer()
        bpy.ops.view3d.pastebuffer()
    yield 0.6
    snap("after")


def sc_copy_paste_grad():
    snap("before")
    select_only([bpy.data.objects["GradA"]])
    with override("VIEW_3D"):
        bpy.ops.view3d.copybuffer()
        bpy.ops.view3d.pastebuffer()
    yield 0.6
    snap("after")


def sc_append_same_file():
    path = os.path.join(SCRATCH, "src_%s.blend" % os.getpid())
    bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
    snap("before")
    bpy.ops.wm.append(
        filepath=os.path.join(path, "Collection", "Model"),
        directory=os.path.join(path, "Collection"), filename="Model")
    yield 0.6
    snap("after")


def sc_link_same_file_then_nothing():
    """Append with pref-independent bpy.data.libraries.load (no operator)."""
    path = os.path.join(SCRATCH, "src_%s.blend" % os.getpid())
    bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
    snap("before")
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        dst.collections = ["Model"]
    for c in dst.collections:
        bpy.context.scene.collection.children.link(c)
    yield 0.6
    snap("after")


def sc_append_new_file():
    """Save source; open a fresh empty file, append, observe."""
    path = os.path.join(SCRATCH, "src_%s.blend" % os.getpid())
    bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    register_handlers()
    yield 0.5
    bpy.ops.wm.append(
        filepath=os.path.join(path, "Collection", "Model"),
        directory=os.path.join(path, "Collection"), filename="Model")
    yield 0.6
    snap("after")


def sc_dup_mesh():
    snap("before")
    select_only([bpy.data.objects["MeshA"]])
    yield 0.3
    mouse_to("VIEW_3D")
    yield 0.3
    key("D", shift=True)
    yield 0.4
    key("RET")
    yield 0.6
    snap("after")


def sc_dup_mesh_op():
    snap("before")
    select_only([bpy.data.objects["MeshA"]])
    with override("VIEW_3D"):
        bpy.ops.object.duplicate()
    yield 0.6
    snap("after")


# --- false-positive scenarios (expect: NO repair action)

def sc_fp_move_mesh():
    c2 = bpy.data.collections.new("Other")
    bpy.context.scene.collection.children.link(c2)
    ob = bpy.data.objects["MeshA"]
    bpy.data.collections["Model"].objects.unlink(ob)
    c2.objects.link(ob)
    yield 0.6
    snap("after")


def sc_fp_link_two_colls():
    c2 = bpy.data.collections.new("Other")
    bpy.context.scene.collection.children.link(c2)
    c2.objects.link(bpy.data.objects["GradA"])
    c2.objects.link(bpy.data.objects["MeshA"])
    yield 0.6
    snap("after")


def sc_fp_rename():
    bpy.data.collections["Model"].name = "Renamed"
    bpy.data.node_groups["VX_Stack"].name = "VX_Renamed"
    bpy.data.objects["GradA"].name = "GradRenamed"
    yield 0.6
    snap("after")


def sc_fp_save_reload():
    path = os.path.join(SCRATCH, "rt_%s.blend" % os.getpid())
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    yield 0.8
    snap("after")


def chk(label):
    bad = check()
    print("CHK|%s|%s" % (label, "ok" if not bad else "FAIL " + "; ".join(bad)), flush=True)


def brief(label):
    g = bpy.data.node_groups
    print("BRIEF|%s|groups=%s colls=%s objs=%d" % (
        label,
        {x.name: [nm(e.gradient) for e in x.vxspike.entries] for x in g},
        {c.name: nm(c.vxspike_stack) for c in bpy.data.collections},
        len(bpy.data.objects)), flush=True)


def undo_chain(do_op, push=True):
    """setup push -> operator -> push -> (repair runs) -> move + push -> Ctrl+Z x2 -> Ctrl+Shift+Z x2."""
    bpy.ops.ed.undo_push(message="setup")
    yield 0.4
    brief("start")
    r = do_op()
    if r is not None:             # generator: simulated input, Blender pushes the undo step itself
        yield from r
    if push:
        bpy.ops.ed.undo_push(message="dup")
    yield 0.8
    brief("after-dup+repair")
    chk("after-dup+repair")
    bpy.data.objects["MeshB"].location.z += 1.0
    bpy.ops.ed.undo_push(message="move")
    yield 0.4
    mouse_to("VIEW_3D")
    yield 0.3
    for lab, k, kw in (("undo1(to dup, unrepaired memfile)", "Z", {"ctrl": True}),
                       ("undo2(to setup)", "Z", {"ctrl": True}),
                       ("redo1(to dup)", "Z", {"ctrl": True, "shift": True}),
                       ("redo2(to move)", "Z", {"ctrl": True, "shift": True})):
        key(k, **kw)
        yield 0.9
        brief(lab)
        chk(lab)


def sc_undo_dup_grad():
    def op():
        select_only([bpy.data.objects["GradA"]])
        with override("VIEW_3D"):
            bpy.ops.object.duplicate()
    yield from undo_chain(op)


def sc_undo_dup_grad_sim():
    def op():
        select_only([bpy.data.objects["GradA"]])
        yield 0.3
        mouse_to("VIEW_3D")
        yield 0.3
        key("D", shift=True)
        yield 0.5
        key("RET")
        yield 0.3
    yield from undo_chain(op, push=False)


def sc_undo_dup_all_sim():
    def op():
        select_only(list(bpy.data.collections["Model"].objects))
        yield 0.3
        mouse_to("VIEW_3D")
        yield 0.3
        key("D", shift=True)
        yield 0.5
        key("RET")
        yield 0.3
    yield from undo_chain(op, push=False)


def sc_undo_dup_coll():
    def op():
        with override("OUTLINER"):
            bpy.ops.outliner.select_all(action="SELECT")
            bpy.ops.outliner.collection_duplicate()
    yield from undo_chain(op)


def sc_unrepaired_load_coll():
    """VX_REPAIR=3: repair only on load. Duplicate collection, save, reload: load_post must fix it."""
    with override("OUTLINER"):
        bpy.ops.outliner.select_all(action="SELECT")
        bpy.ops.outliner.collection_duplicate()
    yield 0.5
    brief("dup, no repair yet")
    path = os.path.join(SCRATCH, "unrep_%s.blend" % os.getpid())
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    yield 0.8
    brief("after reload")
    chk("after reload")


def sc_unrepaired_load_grad():
    select_only([bpy.data.objects["GradA"]])
    with override("VIEW_3D"):
        bpy.ops.object.duplicate()
    yield 0.5
    brief("dup, no repair yet")
    path = os.path.join(SCRATCH, "unrep_%s.blend" % os.getpid())
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path)
    yield 0.8
    brief("after reload")
    chk("after reload")


SCENARIOS = {k[3:]: v for k, v in dict(globals()).items() if k.startswith("sc_")}

# --------------------------------------------------------------------------- driver


def register_handlers():
    for lst, fn in ((bpy.app.handlers.depsgraph_update_post, log_post),
                    (bpy.app.handlers.depsgraph_update_post, repair_post),
                    (bpy.app.handlers.load_post, repair_load_post)):
        if fn not in lst:
            lst.append(fn)


def main():
    if SCEN == "list":
        print("SCENARIOS", " ".join(SCENARIOS))
        bpy.ops.wm.quit_blender()
        return
    if os.environ.get("VX_DUPNT") == "1":
        bpy.context.preferences.edit.use_duplicate_node_tree = True
    register_model()
    bpy.ops.wm.read_factory_settings(use_empty=True) if False else None
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    for c in list(bpy.data.collections):
        bpy.data.collections.remove(c)
    build()
    register_handlers()
    gen = SCENARIOS[SCEN]()

    state = {"t": 0, "started": False}

    def tick():
        state["t"] += 1
        if state["t"] == 1:
            mouse_to("VIEW_3D")
            key("ESC")
            return 1.0
        try:
            w = next(gen)
            return max(w, 0.1)
        except StopIteration:
            print("RES|done", SCEN, "repair=%d" % REPAIR, "actions=%s" % REPAIR_LOG, flush=True)
            if REPAIR:
                bad = check()
                print("CHECK|" + ("ok" if not bad else "FAIL " + "; ".join(bad)), flush=True)

            bpy.ops.wm.quit_blender()
            return None
        except Exception:
            import traceback
            traceback.print_exc()
            print("RES|error", SCEN, flush=True)
            bpy.ops.wm.quit_blender()
            return None

    bpy.app.timers.register(tick, first_interval=1.5, persistent=True)


if __name__ == "__main__":
    main()
