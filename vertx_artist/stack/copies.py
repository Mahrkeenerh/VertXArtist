"""Copies of gradients and of stacked collections, and what a paste or append leaves behind.

Rules (the handlers in stack/__init__.py apply them):
- Shift+D / Alt+D of a gradient: Blender's duplicate shares the original's node groups. The copy gets its own and an
  effect right after its original's, with the same settings (`adopt`).
- Duplicate Collection (or Linked, or a scene's Full Copy) leaves two collections claiming one stack: the newer one
  (by session uid: the order of creation, kept by undo) gets its own copy of the stack, run by its own meshes (those
  that are not in the original's collection too), with its effects pointing at its own gradients (`split`). A copy
  without objects of its own (a scene's Linked Copy) lets go of the stack instead.
- A deleted gradient object (X in the viewport only takes it out of its collections while its effect points at it)
  keeps its effect, shown as deleted and left out of the colours; Ctrl+Z brings it back, "-" removes the effect.
- A pasted or appended gradient has node groups of its own and is in no stack until the user adds it (the Effects
  panel offers that). Pasted meshes join the stack of the collection they land in (stack/members.py), or keep the
  copy of their stack that came with them.
- Of ours, nothing stays that nothing uses: a stack no collection claims and no mesh runs, a gradient object in no
  collection that no effect points at, a gradient's node group nothing points at (`tidy`). The shared sRGB groups
  stay (made again when needed; unused, Blender does not save them).
Undo: Blender pushes an operator's undo step before the handlers see its result, and its undo keeps a datablock that
did not change between two steps as it is in memory. So a handler must never make data that existed before the step
point at something new: Ctrl+Z would keep the first and free the second. What the handlers write:
- `split` and `tidy` change only what the step itself made (the newer collection, its objects, new groups) and remove
  only what nothing points at; they run again after undo and redo, so a restored step looks as it did.
- `adopt` (and members.follow) act only on what is new since the last look, so never after undo or redo; `adopt`
  changes the original's stack, so the caller records it as an undo step of its own (Shift+D's move records it
  already), and so does a new mesh joining (so that Ctrl+Z of a later step brings back the joined mesh).
Removing: `tidy` runs from a timer, not inside the depsgraph handler, and leaves the sRGB groups alone. Measured on ten
Outliner Deletes of a gradient with Ctrl+Z after each: Blender crashed in about half of the runs when node groups were
removed inside the handler, and still now and then from the timer while the sRGB groups were removed too; never
(6 runs of 15) as it is.
"""
import bpy

from ..core.nodes import MARKER
from ..gradients import objects
from ..gradients.sync import is_gradient
from . import build, masks, members

SETTINGS = ("blend", "strength", "visible", "target")
GRADIENT_GROUPS = (objects.CORE, objects.DISPLAY)


def _claims():
    """{stack: the collections (Scene Collections included) pointing at it}."""
    out = {}
    for c in [*bpy.data.collections, *(s.collection for s in bpy.data.scenes)]:
        if members.is_stack(c.vertx_stack):
            out.setdefault(c.vertx_stack, []).append(c)
    return out


def _gradients():
    return [o for o in bpy.data.objects if is_gradient(o) and o.library is None]


def split():
    """Every collection claiming a stack an older one claims too gets its own copy of it (see the module docstring)."""
    for ng, colls in _claims().items():
        original = min(colls, key=lambda c: c.session_uid)
        theirs = set(original.all_objects)
        for c in colls:
            if c == original:
                continue
            own = [o for o in c.all_objects if o not in theirs]
            if not own:
                c.vertx_stack = None
                continue
            new = ng.copy()
            nst = new.vertx_stack
            for o in own:
                md = members.modifier(o) if o.type == 'MESH' else None
                if md is not None and md.node_group == ng:
                    md.node_group = new
            twins = {o.vertx_gradient.core: o for o in own if is_gradient(o)}  # copies share it
            for i in reversed(range(len(nst.effects))):
                e = nst.effects[i]
                if e.kind != 'GRADIENT':
                    continue
                twin = twins.get(e.gradient.vertx_gradient.core) if is_gradient(e.gradient) else None
                if twin is None:  # that gradient was not in the copy (its mask stays on the meshes, unused)
                    nst.effects.remove(i)
                else:
                    e.gradient = twin
                    objects.own_groups(twin)
            nst.active_index = min(nst.active_index, max(len(nst.effects) - 1, 0))
            c.vertx_stack = new
            build.rebuild(new)


def adopt(new):
    """New gradients (`new`: session uids of what is new since the last look) sharing their core group with an older
    one (Blender's duplicate) get their own groups; when that one is in a stack, the copy joins it right after it,
    with its settings. Returns True on a change: the caller records it as an undo step."""
    place = {e.gradient for ng in members.stacks() for e in ng.vertx_stack.effects if e.kind == 'GRADIENT'}
    keeper = {}  # core group -> the gradient keeping it (an older one first)
    changed = False
    for ob in sorted(_gradients(), key=lambda o: o.session_uid):
        orig = keeper.setdefault(ob.vertx_gradient.core, ob)
        if orig == ob or ob.session_uid not in new:
            continue
        objects.own_groups(ob)
        changed = True
        ng = members.stack_of(orig)
        if ng is None or ob in place:
            continue
        st = ng.vertx_stack
        i = next(k for k, e in enumerate(st.effects) if e.gradient == orig)
        e = st.effects.add()
        e.kind, e.gradient = 'GRADIENT', ob
        for a in SETTINGS:
            setattr(e, a, getattr(st.effects[i], a))
        masks.set_mask(e, st.effects[i].mask, st.effects[i].mask_made)
        st.effects.move(len(st.effects) - 1, i + 1)  # (the active row follows the active object: stack/__init__.py)
        build.rebuild(ng)
    return changed


def tidy():
    """Remove what of ours nothing uses (see the module docstring). Run from a timer (stack/__init__.py)."""
    used = set(_claims()) | {md.node_group for o in bpy.data.objects if o.type == 'MESH' for md in o.modifiers
                             if md.type == 'NODES'}
    for ng in [g for g in members.stacks() if g not in used]:
        bpy.data.node_groups.remove(ng)
    pointed = {e.gradient for ng in members.stacks() for e in ng.vertx_stack.effects}
    for ob in [o for o in _gradients() if not o.users_collection and o not in pointed]:
        objects.remove(ob)
    objects.drop_unused([g for g in bpy.data.node_groups if g.library is None and g.get(MARKER) in GRADIENT_GROUPS])


def refresh():
    """Rebuild the stacks whose nodes no longer show what their model says."""
    for ng in members.stacks():
        if build.stale(ng):
            build.rebuild(ng)
