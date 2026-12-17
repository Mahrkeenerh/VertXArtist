"""A long swatch list scrolls in its own box: the mouse wheel scrolls the list, never the region (also past either
end); a real picker drag on a swatch inside the list recolours exactly its colour, live, and one Ctrl+Z restores the
mesh. Run in both panel locations (VX_LOCATION=TOOLS / NPANEL)."""
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import *

N = 300
WHEEL = [(-30, -30), (-15, -10), (15, 10), (35, -5)]


def colours():
    return vx.read_u8(bpy.context.view_layer.objects.active, "Color")


def wheel(kind, x, y, times):
    for _ in range(times):
        win().event_simulate(type=kind, value='PRESS', x=x, y=y)
        yield PACE


def scenario():
    yield from setup_panel()
    table, ui = vx.mod("core.table"), vx.mod("ui")
    vx.mod("prefs").get().list_threshold = 40  # a list box of 10 rows (15 no longer fit 900 px below Reduce Colors)
    many_colours(N)
    yield from wait_settled()
    yield from drawn()
    draws, errors = watch_draws()
    sws = [s for s in vx.shown_swatches()]
    rows = ui.list_rows(bpy.context.window_manager.vertx_swatches)
    assert len(sws) == N > vx.mod("prefs").get().list_threshold and rows == 10  # 40 colours / 4 columns
    rgb = [tuple(round(c * 255) for c in s.color) for s in sws]
    r = region(view3d(), 'TOOLS' if LOCATION == 'TOOLS' else 'UI')
    move(700, 400)
    img = yield from fresh_screen()
    top = img[900 - r.y - r.height:900 - r.y - r.height + 200, r.x:r.x + r.width]  # header box: moves if the region scrolls
    first, row3, last = find_swatch(rgb[1], img), find_swatch(rgb[9], img), find_swatch(rgb[-1], img)
    assert first and row3 and not last, (first, row3, last)
    assert find_swatch(rgb[4 * (rows - 1) + 1], img) and find_swatch(rgb[4 * rows + 1], img) is None, \
        "the list box is not 10 rows tall"
    shot("list_start")

    # --- wheel: scrolls the list only
    yield from wheel('WHEELDOWNMOUSE', *row3, 2)
    img = yield from fresh_screen()
    assert find_swatch(rgb[1], img) is None and find_swatch(rgb[4 * rows + 1], img), "the list did not scroll"
    assert (img[900 - r.y - r.height:900 - r.y - r.height + 200, r.x:r.x + r.width] == top).all(), "region scrolled"
    yield from wheel('WHEELDOWNMOUSE', *row3, N // 4 + 20)  # far past the end
    img = yield from fresh_screen()
    assert find_swatch(rgb[-1], img), "the list did not reach its end"
    assert (img[900 - r.y - r.height:900 - r.y - r.height + 200, r.x:r.x + r.width] == top).all(), "region scrolled"
    shot("list_end")
    yield from wheel('WHEELUPMOUSE', *row3, N // 4 + 20)  # back past the start
    img = yield from fresh_screen()
    assert find_swatch(rgb[1], img) and (img[900 - r.y - r.height:900 - r.y - r.height + 200,
                                              r.x:r.x + r.width] == top).all()

    # --- the handle under the box shrinks it below its default height (it is the minimum height otherwise)
    x0, y0 = find_swatch(rgb[1], img)
    _, y_last = find_swatch(rgb[4 * (rows - 1) + 1], img)
    grip = (r.x + r.width // 2, y_last - 13)  # the ::: handle, just under the last visible row
    yield from drag([grip, (grip[0], grip[1] + 40), (grip[0], grip[1] + 90), (grip[0], grip[1] + 115)])
    move(700, 400)
    img = yield from fresh_screen()
    shot("list_shrunk")
    assert find_swatch(rgb[1], img) and find_swatch(rgb[4 * (rows - 1) + 1], img) is None, "the handle did not shrink it"
    assert find_swatch(rgb[4 * (rows - 4) + 1], img) is None and find_swatch(rgb[4 * (rows - 7) + 1], img)  # 5 rows less
    last = max(k for k in range(rows) if find_swatch(rgb[4 * k + 1], img))
    moved = (grip[0], find_swatch(rgb[4 * last + 1], img)[1] - 13)
    yield from drag([moved, (grip[0], moved[1] - 50), grip, (grip[0], grip[1] - 1)])
    move(700, 400)
    img = yield from fresh_screen()
    assert find_swatch(rgb[4 * (rows - 1) + 1], img), "the handle did not grow it back"

    # --- picker drag on a swatch inside the list, then Ctrl+Z
    bpy.ops.ed.undo_push(message="base")
    original = colours()
    gen = table.generation()
    k = 6
    c = yield from open_picker(at=find_swatch(rgb[k], img))
    shot("list_picker_open")
    yield from drag([(c[0] + dx, c[1] + dy) for dx, dy in WHEEL])
    yield from wait_until(push_done, "the drag's undo push")
    changed = colours()
    mine = (original[:, :3] == rgb[k]).all(axis=1)
    assert (changed[mine] != original[mine]).any(), "the drag did not recolour the mesh"
    assert (changed[~mine] == original[~mine]).all(), "the drag touched other colours"
    assert (changed[mine] == changed[mine][0]).all() and table.generation() == gen
    yield from close_picker()
    yield from ctrl_z()
    assert bpy.context.mode == 'EDIT_MESH' and (colours() == original).all(), "one Ctrl+Z did not restore the mesh"

    # --- a click on the select button of a swatch in the list
    yield from wait_settled()
    yield from drawn()
    sws = [s for s in vx.shown_swatches()]
    k = 5
    want = tuple(round(c * 255) for c in sws[k].color)
    x, y = select_button_xy(want, (yield from fresh_screen()))
    before = last_op()
    move(x, y); yield PACE
    press(x, y); yield PACE; release(x, y)
    yield from op_ran(before, "the select button (Select By Color)")
    import bmesh
    bm = bmesh.from_edit_mesh(bpy.context.view_layer.objects.active.data)
    lay = bm.loops.layers.color["Color"]
    picked = [f.index for f in bm.faces if f.select]
    assert picked and all(tuple(round(v * 255) for v in f.loops[0][lay][:3]) == want for f in bm.faces if f.select)
    assert len(picked) == sum(tuple(round(v * 255) for v in f.loops[0][lay][:3]) == want for f in bm.faces)
    assert draws[0] > 0 and not errors, errors[:1]
    print("list box: wheel, drag + Ctrl+Z, select button ok")
start(scenario)
