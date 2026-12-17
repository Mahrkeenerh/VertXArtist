import os
import tempfile
import time

import bpy
import vx

watch = vx.mod("core.watch")
undo = vx.mod("core.undo")


def _hook_count(event):
    return sum(1 for f in getattr(bpy.app.handlers, event) if f.__name__ == "vertx_" + event)


def test_one_hook_per_event_and_persistent():
    for e in watch.EVENTS:
        assert _hook_count(e) == 1, e
        assert "_bpy_persistent" in watch._hooks[e].__dict__
    watch.register()  # idempotent
    for e in watch.EVENTS:
        assert _hook_count(e) == 1


def test_subscribers_receive_events():
    vx.clear_scene()
    got = {e: 0 for e in watch.EVENTS}
    fns = {e: (lambda *a, e=e: got.__setitem__(e, got[e] + 1)) for e in watch.EVENTS}
    for e, f in fns.items():
        watch.subscribe(e, f)
    try:
        ob = bpy.data.objects.new("o", bpy.data.meshes.new("m"))
        bpy.context.scene.collection.objects.link(ob)
        bpy.context.view_layer.update()
        ob.location.x = 1
        bpy.context.view_layer.update()
        assert got["depsgraph_update_post"] >= 1, got
        path = os.path.join(tempfile.mkdtemp(), "w.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
        assert got["save_pre"] == 1, got
        bpy.ops.ed.undo_push(message="a")
        ob.location.x = 2
        bpy.ops.ed.undo_push(message="b")
        bpy.ops.ed.undo()
        assert got["undo_post"] >= 1, got
        bpy.ops.ed.redo()
        assert got["redo_post"] >= 1, got
        bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
        assert got["load_post"] == 1, got  # handler survived the file load (persistent)
    finally:
        for e, f in fns.items():
            watch.unsubscribe(e, f)


def test_subscriber_exception_does_not_stop_others():
    seen = []
    def bad(*a): raise RuntimeError("boom")
    def good(*a): seen.append(1)
    watch.subscribe("depsgraph_update_post", bad)
    watch.subscribe("depsgraph_update_post", good)
    try:
        bpy.context.view_layer.update()
        bpy.context.scene.frame_current += 1
        bpy.context.view_layer.update()
        assert seen
    finally:
        watch.unsubscribe("depsgraph_update_post", bad)
        watch.unsubscribe("depsgraph_update_post", good)


def test_debounce():
    # Timers do not run in background mode, so the timer callback is driven by hand.
    calls = []
    d = watch.Debounce(lambda: calls.append(1), delay=0.05)
    d.call()
    assert bpy.app.timers.is_registered(d._timer)
    d.call()
    assert d._tick() > 0 and not calls
    time.sleep(0.06)
    assert d._tick() is None and calls == [1]
    assert d._deadline is None
    d.call()
    d.cancel()
    assert not bpy.app.timers.is_registered(d._timer) and d._deadline is None


def test_unregister_and_register_clean():
    watch.unregister()
    try:
        for e in watch.EVENTS:
            assert _hook_count(e) == 0
    finally:
        watch.register()  # unregister dropped every subscriber: restore them all
        undo.register()
        vx.mod("core.table").register()
        watch.subscribe("save_pre", vx.mod("palettes")._keep)
    for e in watch.EVENTS:
        assert _hook_count(e) == 1


def test_debounce_recovers_and_rearms():
    calls = []
    d = watch.Debounce(lambda: calls.append(1), delay=0.01)
    # A file load drops timers but leaves the deadline set: the next call must register again.
    d.call()
    bpy.app.timers.unregister(d._timer)
    d.call()
    assert bpy.app.timers.is_registered(d._timer)
    d.cancel()
    # fn calling call() again keeps the timer alive instead of ending it.
    again = watch.Debounce(lambda: (calls.append(2), len(calls) < 2 and again.call()), delay=0.01)
    again.call()
    time.sleep(0.02)
    assert again._tick() is not None and again._deadline is not None
    again.cancel()


def test_undo_push_cancelled_by_undo():
    undo.touch("x")
    assert bpy.app.timers.is_registered(undo._push)
    for fn in list(watch._subs["undo_post"]):
        fn(bpy.context.scene)
    assert not bpy.app.timers.is_registered(undo._push)


def test_undo_touch_rearms_single_timer():
    undo.touch("one")
    assert bpy.app.timers.is_registered(undo._push)
    undo.touch("two")
    assert undo._message == "two" and bpy.app.timers.is_registered(undo._push)
    undo.cancel()
    assert not bpy.app.timers.is_registered(undo._push)
    undo._push()  # runs without a window in background mode
