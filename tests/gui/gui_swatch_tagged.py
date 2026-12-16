"""A swatch edited through its picker on an 'R' layer: only red is written, and the swatch (the open picker's colour)
shows what the layer shows, (r, 0, 0), right after a Hex edit and during a wheel drag, not the colour typed."""
import os
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

WHEEL = [(-30, -30), (-15, -10), (15, 10), (35, -5)]


def picker_at(img, near_y):
    try:
        hex_field(img, near_y)
        return True
    except ValueError:
        return False


def scenario():
    yield from setup_panel()
    ob = bpy.context.view_layer.objects.active
    layer = ob.data.color_attributes.active_color.name
    vx.mod("core.channels").put(ob.data, layer, tag='R')
    vx.mod("core.table").rescan(invalidate=True)
    yield from wait_settled()
    yield from drawn()
    attrs = vx.mod("core.attrs")
    sw = vx.shown_swatches()[0]
    red = int(attrs.to_u8(sw.color)[0])
    before = vx.read_u8(ob, layer)
    mine = before[:, 0] == red
    at = swatch_xy(0)
    move(*at); yield PACE
    press(*at); yield PACE; release(*at)
    img = yield from screen_shows(lambda im: picker_at(im, at[1]), "the picker")
    hx, wc = hex_field(img, at[1]), wheel_centre(img, at[1])
    t = time.monotonic()
    yield from type_hex(*hx, (255, 128, 64))
    yield from wait_until(lambda: written_since(t), "the Hex edit written")
    yield 0.3
    got = vx.read_u8(ob, layer)
    assert (got[mine, 0] == 255).all() and (got[mine, 1:] == before[mine, 1:]).all() and (got[~mine] == before[~mine]).all()
    assert tuple(attrs.to_u8(sw.color)) == (255, 0, 0), tuple(attrs.to_u8(sw.color))
    shot("swatch_tagged_hex")
    yield from drag([(wc[0] + dx, wc[1] + dy) for dx, dy in WHEEL])
    yield from wait_until(push_done, "the drag's undo push")
    got = vx.read_u8(ob, layer)
    shown = tuple(attrs.to_u8(sw.color))
    assert shown[1:] == (0, 0) and (got[mine, 0] == shown[0]).all() and (got[mine, 1:] == before[mine, 1:]).all(), shown
    shot("swatch_tagged_drag")
    yield from close_picker()
    yield from wait_settled()
    yield from drawn()
    assert (shown[0], 0, 0) in {tuple(attrs.to_u8(s.color)) for s in vx.shown_swatches()}
    print("R layer: Hex and wheel edits write red only; the swatch shows (r, 0, 0)")


start(scenario)
