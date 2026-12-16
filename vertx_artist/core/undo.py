"""Undo of live edits. Automatic undo push after live property edits stop: Blender 5.2 records no undo step for a
property edited in Edit Mode, nor in any mode for a WindowManager property (a swatch; measured in Object Mode too), so a
swatch drag or a setting of an effect would otherwise be undone together with the step before it. And `store_file()`
for steps that change more than the edited meshes (an effect, a stack, a gradient): operators call it, and so does a
push for such an edit (`edited()`).

The add-on's handlers use the same push for a change they make outside any operator (a new mesh joining its stack, a
duplicated gradient joining its original's): see stack/copies.py. So does a layer name picked in a search field, for
which Blender records no step in any mode."""

# Blender 5.3+ records Edit Mode property edits natively; delete this when the minimum version is raised (check a
# swatch drag in Object Mode first: a WindowManager property).
import bpy

from . import watch

DELAY = 0.4
_message = "VertX Edit"
_mode = None  # context mode of the edits; leaving it pushes its own step (which holds the edits)
_last_op = 0  # last registered operator when the edits were made
_file = False  # some edit since the last push changed more than the edited meshes


def _view3d_override():
    """A window / 3D View / region context: timers have none, and ed.undo_push needs one."""
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                region = next((r for r in area.regions if r.type == 'WINDOW'), None)
                if region:
                    return dict(window=win, area=area, region=region)
    return None


def _op_marker():
    """Identity of the last registered operator: it changes when any operator (and its undo step) runs."""
    ops = bpy.context.window_manager.operators
    return ops[-1].as_pointer() if len(ops) else 0


def _push():
    # Skip when the edits already sit in another step: the mode was left (that pushes a step), or an operator ran
    # since (its step holds the mesh with our edits; a second, empty step would make the next Ctrl+Z do nothing).
    # Ctrl+Z empties the operator list before undo_pre (marker 0): push then.
    if bpy.context.mode != _mode or _op_marker() not in (_last_op, 0):
        return None
    if any(w.modal_operators for w in bpy.context.window_manager.windows):
        return DELAY  # e.g. a grab: a step now would record its half-done state; it pushes its own when it ends
    ov = _view3d_override()
    try:
        if ov:
            with bpy.context.temp_override(**ov):
                bpy.ops.ed.undo_push(message=_message)
        else:
            bpy.ops.ed.undo_push(message=_message)
    except RuntimeError:
        return DELAY  # context refused the push: retry until it works or another step makes it unnecessary
    return None


def flush(*_):
    """Push a pending step now. Our operators call this first, so a drag and the operator stay separate steps; so
    does Ctrl+Z (undo_pre), so that it undoes the drag itself, not the step before it."""
    if bpy.app.timers.is_registered(_push):
        bpy.app.timers.unregister(_push)
        _push()


def store_file():
    """Call at the end of an operator that changed more than the edited meshes (an effect, a stack, a gradient): its
    undo step also stores the whole file, so that one Ctrl+Z takes the change back. Its step holds the settings it set
    too, so the push their update callbacks armed is dropped."""
    _flag_file()
    cancel()


def _flag_file():
    """In Edit Mode Blender stores only the edited meshes with a step, plus the whole file once a datablock was added
    or removed since it last stored it: one is made and removed here."""
    if bpy.context.mode.startswith('EDIT'):
        bpy.data.meshes.remove(bpy.data.meshes.new("VertX Undo"))


def touch(message, file=False):
    """(Re)arm the push; call after every live edit. `file`: the edit changed more than the edited meshes, so the step
    stores the whole file; flagged at once, so that an operator's step that comes first stores it too."""
    global _message, _mode, _last_op, _file
    pending = bpy.app.timers.is_registered(_push)
    if file and not (pending and _file):
        _flag_file()
    _file = file or (pending and _file)
    _message, _mode, _last_op = message, bpy.context.mode, _op_marker()
    cancel()
    bpy.app.timers.register(_push, first_interval=DELAY)


def edited(message, search=False):
    """A setting the user changed in the panel (an effect's, a stack's, a gradient's): in Edit Mode it gets its own
    undo step this way; in Object Mode Blender records one itself, except for a `search` field (a layer name)."""
    if search or bpy.context.mode.startswith('EDIT'):
        touch(message, file=True)


def cancel(*_):
    if bpy.app.timers.is_registered(_push):
        bpy.app.timers.unregister(_push)


def register():
    watch.subscribe("undo_pre", flush)
    # A push that fires after Ctrl+Z would add a bogus step and wipe the redo history.
    for e in ("undo_post", "redo_post", "load_post"):
        watch.subscribe(e, cancel)


def unregister():
    cancel()
