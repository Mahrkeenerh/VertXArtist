"""Automatic undo push after live property edits stop: Blender 5.2 records no undo step for a property edited in Edit
Mode, so a swatch drag would otherwise be undone together with the step before it."""

# Blender 5.3+ records these edits natively; delete this when the minimum version is raised.
import bpy

from . import watch

DELAY = 0.4
_message = "VertX Edit"
_mode = None  # context mode of the edits; leaving it pushes its own step (which holds the edits)
_last_op = 0  # last registered operator when the edits were made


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
    if bpy.context.mode != _mode or _op_marker() != _last_op:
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


def touch(message):
    """(Re)arm the push; call after every live edit."""
    global _message, _mode, _last_op
    _message, _mode, _last_op = message, bpy.context.mode, _op_marker()
    cancel()
    bpy.app.timers.register(_push, first_interval=DELAY)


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
