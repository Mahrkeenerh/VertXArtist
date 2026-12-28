"""The single handler hub: one registration per Blender event, many subscribers, plus a debounce helper."""
import time
from contextlib import contextmanager

import bpy
from bpy.app.handlers import persistent

EVENTS = ("depsgraph_update_post", "undo_pre", "undo_post", "redo_pre", "redo_post", "load_post", "save_pre")
_subs = {e: [] for e in EVENTS}
_hooks = {}
_registered = False
_paused = [False]


@contextmanager
def paused():
    """No subscriber is called meanwhile (Bake evaluates temporary objects the handlers would take for new meshes)."""
    _paused[0] = True
    try:
        yield
    finally:
        _paused[0] = False


def subscribe(event, fn, first=False):
    """Call fn(*handler_args) on event; `first`: before the subscribers so far. Adding the same fn twice is a no-op."""
    if fn not in _subs[event]:
        _subs[event].insert(0 if first else len(_subs[event]), fn)


def unsubscribe(event, fn):
    if fn in _subs[event]:
        _subs[event].remove(fn)


def _make_hook(event):
    @persistent
    def hook(*args):
        if _paused[0]:
            return
        for fn in list(_subs[event]):
            try:
                fn(*args)
            except Exception:
                import traceback
                traceback.print_exc()
    hook.__name__ = f"vertx_{event}"
    return hook


def register():
    global _registered
    if _registered:
        return
    for e in EVENTS:
        lst = getattr(bpy.app.handlers, e)
        for old in [f for f in lst if getattr(f, "__name__", "") == f"vertx_{e}"]:
            lst.remove(old)  # left behind by a module reload without unregister
        _hooks[e] = _make_hook(e)
        getattr(bpy.app.handlers, e).append(_hooks[e])
    _registered = True


def unregister():
    global _registered
    for e, hook in _hooks.items():
        lst = getattr(bpy.app.handlers, e)
        if hook in lst:
            lst.remove(hook)
    _hooks.clear()
    for lst in _subs.values():
        lst.clear()
    _registered = False


def dragging():
    """An operator like a Grab is running: a modal one that will push an undo step of its own when it ends. Modal
    operators without one do not count: some add-ons keep such an operator running for good (key displays, say)."""
    return any('UNDO' in op.bl_options for w in bpy.context.window_manager.windows for op in w.modal_operators)


class Debounce:
    """Run fn once, `delay` seconds after the last call(). Re-arming restarts the wait."""

    def __init__(self, fn, delay=0.2):
        self.fn, self.delay = fn, delay
        self._deadline = None
        self._timer = self._tick  # one stable bound method: timers match callbacks by identity

    def _tick(self):
        if self._deadline is None:
            return None
        left = self._deadline - time.monotonic()
        if left > 0:
            return left
        self._deadline = None
        self.fn()
        if self._deadline is not None:  # fn re-armed us
            return max(0.0, self._deadline - time.monotonic())
        return None

    def call(self, delay=None):
        """(Re)arm: run fn `delay` seconds from now (default: the delay given at creation)."""
        delay = self.delay if delay is None else delay
        self._deadline = time.monotonic() + delay
        # Always check: a file load drops timers while the deadline stays set.
        if not bpy.app.timers.is_registered(self._timer):
            bpy.app.timers.register(self._timer, first_interval=delay)

    def cancel(self):
        self._deadline = None
        if bpy.app.timers.is_registered(self._timer):
            bpy.app.timers.unregister(self._timer)
