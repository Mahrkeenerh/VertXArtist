"""A picker open on the LAST swatch, set through its Hex field to another swatch's colour: the rescan merges the two
and the list gets shorter, yet the same open picker keeps editing every corner of the merged colour and nothing else.
(The slot is pinned; spare slots keep its item in the collection: Blender closes a picker whose item is removed.)
In the grid (crocodile, 7 colours), then in the scrolling list box (80 colours). Run in both panel locations."""
import os
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

WHEEL = [(-30, -30), (-15, -10), (15, 10), (35, -5)]


def colours():
    ob = bpy.context.view_layer.objects.active
    return vx.read_u8(ob, ob.data.color_attributes.active_color.name)


def picker_at(img, near_y):
    """A picker is open near window y `near_y` (hex_field finds its tab)."""
    try:
        hex_field(img, near_y)
        return True
    except ValueError:
        return False


def merge_and_drag(at, rgb_k, rgb_j):
    """Open the picker of the swatch at `at`, type `rgb_j` into its Hex field, wait for the rescan, drag again."""
    table = vx.mod("core.table")
    draws, errors = watch_draws()
    original = colours()
    mine = (original[:, :3] == rgb_k).all(1) | (original[:, :3] == rgb_j).all(1)
    n = len(table.peek().entries)
    move(*at); yield PACE
    press(*at); yield PACE; release(*at)
    img = yield from screen_shows(lambda im: picker_at(im, at[1]), "the picker")
    hx, wc = hex_field(img, at[1]), wheel_centre(img, at[1])
    t = time.monotonic()
    yield from type_hex(*hx, rgb_j)
    yield from wait_until(lambda: written_since(t), "the Hex edit written")
    got = colours()
    assert (got[mine][:, :3] == rgb_j).all() and (got[~mine] == original[~mine]).all(), "the hex edit"
    yield from wait_settled()  # the quiet period passes: the table rescans and merges the two colours
    assert not table.is_dirty() and len(table.peek().entries) == n - 1
    yield 0.3  # must NOT happen: Blender closing the picker after the rescan (redraws in between; then a fresh frame)
    assert hex_field((yield from fresh_screen()), at[1]) == hx, "the picker closed"
    yield from drag([(wc[0] + dx, wc[1] + dy) for dx, dy in WHEEL])
    yield from wait_until(push_done, "the drag's undo push")
    got = colours()
    moved = got[mine][:, :3]
    assert (moved == moved[0]).all() and (moved[0] != rgb_j).any(), "the drag did not move the merged colour"
    assert (got[~mine] == original[~mine]).all(), "another colour changed"
    yield from close_picker()
    yield from wait_settled()  # the rescan after the drag
    yield from drawn()
    assert len(vx.shown_swatches()) == n - 1 and not errors, errors[:1]


def scenario():
    yield from setup_panel()
    rgb = [tuple(round(c * 255) for c in s.color) for s in vx.shown_swatches()]
    yield from merge_and_drag(swatch_xy(len(rgb) - 1), rgb[-1], rgb[0])
    vx.mod("prefs").get().list_threshold = 40  # a list box of 10 rows (15 no longer fit 900 px below Reduce Colors)
    many_colours(80)
    yield from wait_settled()
    rgb = [tuple(round(c * 255) for c in s.color) for s in vx.shown_swatches()]
    x, y = find_swatch(rgb[1], (yield from fresh_screen()))
    for _ in range(40):  # scroll the list box to its end
        win().event_simulate(type='WHEELDOWNMOUSE', value='PRESS', x=x, y=y)
        yield PACE
    yield from merge_and_drag(find_swatch(rgb[-1], (yield from fresh_screen())), rgb[-1], rgb[-2])
    print("merged under an open picker: it stayed open and kept editing the merged colour")
start(scenario)
