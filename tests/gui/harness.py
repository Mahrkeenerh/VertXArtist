"""Drive a real Blender window under xvfb with simulated input (see OVERHAUL_PLAN.md section 3).

Run:  tests/gui/run.sh tests/gui/gui_<name>.py        (xvfb, 1600x900, exit code 0 = pass)
      tests/gui/run_all.sh [-j N] [filter]            (every scenario in every panel location, in parallel)
A scenario is a generator: each `yield seconds` waits that long on the Blender timer. Blender runs its timers, then
handles the queued events, evaluates and redraws, once per main-loop pass; so any `yield` (even of 0 s) lets the events
sent before it be handled and drawn before the scenario goes on.

Waiting: wait for the state the next step needs with `yield from wait_until(condition, "what")`, which fails naming
"what" when it does not come. A fixed `yield seconds` is for time itself: PACE between simulated input events, or a
test that something does NOT happen within some time (say why next to it). Pixels: fresh_screen() returns a screenshot
that shows the latest frame.
VX_TRACE=1 prints the time and the scenario line of every step (where a run spends its time).
"""
import os
import struct
import subprocess
import sys
import tempfile
import time
import traceback

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import bpy
import numpy as np
import vx

SCRATCH = os.environ.get("VX_SCRATCH", os.path.join(tempfile.gettempdir(), "vx_gui"))
PACE = 0.02  # between simulated input events (at least one main-loop pass: each is handled and drawn before the next)
TIMEOUT = 5.0  # wait_until's default; generous: a state that comes at all comes within a second, also under load

bpy.context.preferences.view.show_splash = False  # (factory startup) set before the splash opens: none to dismiss


def wait_until(condition, what, timeout=TIMEOUT, every=0.02):
    """Generator: wait until condition() is true, checked every `every` s on the Blender timer (the first check after
    one wait, so events sent before are handled first); on timeout fail with "timed out ... waiting for <what>"."""
    t0 = time.monotonic()
    while True:
        yield every
        if condition():
            return
        if time.monotonic() - t0 > timeout:
            raise AssertionError(f"timed out after {timeout:g} s waiting for: {what}")


_draws = {"ui": 0, "viewport": 0}  # calls of the colour UI's draw_header (drawn first in every state, in both
                                    # locations) and draws of the 3D viewport's main region


def _count_draws():
    ui = vx.mod("ui")
    draw = ui.draw_header

    def counted(*args, **kw):
        _draws["ui"] += 1
        return draw(*args, **kw)
    ui.draw_header = counted
    bpy.types.SpaceView3D.draw_handler_add(_draw_marker, (), 'WINDOW', 'POST_PIXEL')


def _marker_xy():
    """Window coordinates of the frame marker's first bit: bottom middle of the viewport, clear of every region and
    probe (black and white, so it is never taken for a swatch, the picker's wheel or its tab)."""
    r = region(view3d(), 'WINDOW')
    return r.x + r.width // 2, r.y


def _draw_marker():
    """Count viewport draws and draw the count's low 8 bits as black / white 3x3 squares: fresh_screen() reads them
    back to know the screenshot shows the latest frame."""
    import gpu
    from gpu_extras.batch import batch_for_shader
    _draws["viewport"] += 1
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    x = bpy.context.region.width // 2
    gpu.state.blend_set('NONE')
    shader.bind()
    for i in range(8):
        v = float(_draws["viewport"] >> i & 1)
        shader.uniform_float("color", (v, v, v, 1.0))
        x0 = x + 3 * i
        batch_for_shader(shader, 'TRI_FAN', {"pos": ((x0, 0), (x0 + 3, 0), (x0 + 3, 3), (x0, 3))}).draw(shader)


def draw_count(which="ui"):
    """How often `which` was drawn so far (see drawn())."""
    return _draws[which]


def drawn(which="ui", what=None, since=None):
    """Generator: redraw every area and wait until `which` ("ui": the colour UI, "viewport": the 3D viewport, and with
    it every region of the window: one pass draws them all) has been drawn again. After it the UI's layout is current
    (safe to click by LAYOUT coordinates). For its pixels use fresh_screen().
    `since`: a draw_count() taken earlier; then nothing is redrawn on request, the wait is for a draw after it that
    Blender or the add-on started on its own."""
    n = _draws[which] if since is None else since
    if since is None:
        for a in win().screen.areas:
            a.tag_redraw()
    yield from wait_until(lambda: _draws[which] > n, what or f"the {'colour UI' if which == 'ui' else which} redrawn")


def fresh_screen(what="a screenshot of a frame drawn from now on"):
    """Generator: redraw, then return screen() once it shows the latest frame (its marker = the viewport draw count),
    so pixel checks see everything handled before the call."""
    n = _draws["viewport"]
    for a in win().screen.areas:
        a.tag_redraw()
    img = [None]

    def shows_latest():
        img[0] = screen()
        x, y = _marker_xy()
        bits = img[0][900 - 2 - y, x + 1:x + 24:3, 0] > 128
        return _draws["viewport"] > n and sum(int(b) << i for i, b in enumerate(bits)) == _draws["viewport"] % 256
    yield from wait_until(shows_latest, what)
    return img[0]


_restores = [0]  # undo and redo steps loaded (undo_post / redo_post handlers)


@bpy.app.handlers.persistent
def _count_restores(*_):
    _restores[0] += 1


def restores():
    """How many undo / redo steps were loaded so far: take it before Ctrl+Z, wait until it grows."""
    return _restores[0]


def ctrl_z(x=700, y=450, redo=False):
    """Generator: Ctrl+Z (Ctrl+Shift+Z: redo) at (x, y), and wait until the step is loaded."""
    n = restores()
    key('Z', x, y, ctrl=True, shift=redo)
    yield from wait_until(lambda: restores() > n, "Ctrl+Shift+Z to load a step" if redo else "Ctrl+Z to load a step")


def written_since(t):
    """The add-on made a live write (a picker drag or Hex edit on a swatch) after time.monotonic() was `t`."""
    return vx.mod("core.table")._own_at >= t


def push_done():
    """No undo push pending: the one a live write arms has fired (core.undo.DELAY after the last write)."""
    return not bpy.app.timers.is_registered(vx.mod("core.undo")._push)


def last_op():
    """Identity of the last registered operator (it changes whenever one with REGISTER runs)."""
    ops = bpy.context.window_manager.operators
    return ops[-1].as_pointer() if len(ops) else 0


def op_ran(before, what):
    """Generator: wait until an operator registered after `before` (a last_op() value) has run."""
    yield from wait_until(lambda: last_op() != before, what)


def settled():
    """Nothing of the add-on's is pending: the table is current, no rescan and no undo push waits on a timer."""
    table, undo = vx.mod("core.table"), vx.mod("core.undo")
    return not (table._dirty or table._sel_dirty or bpy.app.timers.is_registered(table._debounce._timer)
                or bpy.app.timers.is_registered(undo._push))


def wait_settled(what="the add-on settled (table rescanned, no undo push pending)"):
    yield from wait_until(settled, what)


def win():
    return bpy.context.window_manager.windows[0]


def view3d():
    for a in win().screen.areas:
        if a.type == 'VIEW_3D':
            return a


def region(area, kind):
    return next(r for r in area.regions if r.type == kind)


def move(x, y):
    win().event_simulate(type='MOUSEMOVE', value='NOTHING', x=int(x), y=int(y))


def press(x, y, button='LEFTMOUSE', **mods):
    win().event_simulate(type=button, value='PRESS', x=int(x), y=int(y), **mods)


def release(x, y, button='LEFTMOUSE', **mods):
    win().event_simulate(type=button, value='RELEASE', x=int(x), y=int(y), **mods)


def key(k, x, y, **mods):
    """A key tap. Note: shift=True leaves Shift held for later events until a LEFT_SHIFT tap (see shift_click)."""
    win().event_simulate(type=k, value='PRESS', x=int(x), y=int(y), **mods)
    win().event_simulate(type=k, value='RELEASE', x=int(x), y=int(y), **mods)


def shift_click(x, y):
    """A click with Shift held: event_simulate keeps the modifier of a shift-modified key press (here a no-op key)
    until a LEFT_SHIFT tap releases it."""
    key('F24', x, y, shift=True)
    move(x, y); yield PACE
    press(x, y, shift=True); yield PACE
    release(x, y, shift=True); yield PACE
    key('LEFT_SHIFT', x, y); yield PACE


def shot(name):
    """Whole-screen screenshot saved as SCRATCH/name.png (bpy.ops.screen.screenshot is black under xvfb). Returns the
    png path."""
    xwd, png = f"{SCRATCH}/{name}.xwd", f"{SCRATCH}/{name}.png"
    subprocess.run(["xwd", "-root", "-out", xwd], check=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", xwd, png], check=True)
    os.remove(xwd)
    return png


def start(scenario):
    """Run a generator scenario on timers, then exit the process with 0 (finished) or 1 (exception / failed assert)."""
    import gpu
    print("GUI GPU:", gpu.platform.backend_type_get(), "|", gpu.platform.renderer_get(), flush=True)  # see run.sh
    os.makedirs(SCRATCH, exist_ok=True)
    it = scenario()
    t0 = time.monotonic()

    def tick():
        if os.environ.get("VX_TRACE"):
            g, where = it, []
            while g is not None and hasattr(g, "gi_frame") and g.gi_frame is not None:
                where.append(f"{g.gi_code.co_name}:{g.gi_frame.f_lineno}")
                g = g.gi_yieldfrom
            print(f"TRACE {time.monotonic() - t0:.3f}", " > ".join(where), flush=True)
        try:
            delay = next(it)
        except StopIteration:
            print(f"scenario time: {time.monotonic() - t0:.1f} s", flush=True)
            print("GUI RESULT: PASS", flush=True)
            os._exit(0)
        except BaseException:
            traceback.print_exc()
            print("GUI RESULT: FAIL", flush=True)
            os._exit(1)
        # A fresh callable each time: loading a file inside a step drops the running timer, so it cannot reschedule itself.
        bpy.app.timers.register(lambda: tick(), first_interval=delay, persistent=True)

    bpy.app.timers.register(lambda: tick(), first_interval=0.1, persistent=True)


LOCATION = os.environ.get("VX_LOCATION", "TOOLS")  # the add-on's Panel Location to test (default: tool region)
TOOLS_WIDTH = 298  # the factory toolbar is 58 px wide (icons only): widened by dragging its edge, as a user must;
                   # the manual test files are saved at this width too (tests/manual/make.py), so LAYOUT fits both


def widen_tools(area, width=TOOLS_WIDTH):
    """Drag the tool region's edge (no Python API for its width) and end on the exact target before releasing."""
    t = region(area, 'TOOLS')
    ex, ey, target = t.x + t.width - 1, t.y + t.height // 2, t.x + width - 1
    move(ex, ey); yield PACE
    press(ex, ey); yield PACE
    for x in range(ex, target, 20):
        move(x, ey); yield PACE
    move(target, ey); yield PACE
    release(target, ey)
    yield from wait_until(lambda: abs(region(area, 'TOOLS').width - width) <= 2, f"the tool region {width} px wide")
    assert abs(region(area, 'TOOLS').width - width) <= 2, region(area, 'TOOLS').width


def setup_panel(location=None):
    """Load the add-on and the crocodile (saved in Edit Mode); show the colour UI where `location` puts it: the
    toolbar widened to TOOLS_WIDTH, or the sidebar opened on the VertX tab."""
    global LOCATION
    LOCATION = location or LOCATION
    load_addon()
    vx.mod("prefs").get().panel_location = LOCATION
    path = crocodile()
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
    os.remove(path)
    yield from drawn("viewport", "the crocodile drawn")  # the screen is refreshed for the file: its UI can change now
    if LOCATION == 'TOOLS':
        yield from widen_tools(view3d())
    else:
        view3d().spaces[0].show_region_ui = True
        yield from wait_until(lambda: region(view3d(), 'UI').width > 1, "the sidebar open")
        region(view3d(), 'UI').active_panel_category = "VertX Artist"  # the tab (its place depends on the layout)
    move(700, 400)
    yield from wait_settled()
    yield from drawn()


def crocodile():
    """A copy of docu/crocodile_demo.blend without its v3.5.3 data (the demo is an old file: the Upgrade v3.5 File
    button would sit above the layout the tests click by), in SCRATCH, named per process (runs go in parallel). The
    demo is opened, stripped and saved; the copy is opened, so no undo step leads back to the old data."""
    bpy.ops.wm.open_mainfile(filepath=vx.ROOT + "/docu/crocodile_demo.blend", load_ui=False)
    for idb in (*bpy.data.objects, *bpy.data.scenes):
        sp = idb.bl_system_properties_get()
        for k in [k for k in sp.keys() if k.startswith("vrtxa_")] if sp is not None else ():
            del sp[k]
    path = os.path.join(SCRATCH, f"crocodile_{os.getpid()}.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path, copy=True)
    return path


def load_addon():
    """vx.load_addon with the Reduce Colors box open, plus the draw and undo counters of drawn() and ctrl_z(). (No
    splash to dismiss: show_splash is off.)"""
    vx.load_addon()
    vx.mod("prefs").get().reduce_open = True  # the Reduce Colors box, folded by default: LAYOUT is measured open
    _count_draws()
    bpy.app.handlers.undo_post.append(_count_restores)
    bpy.app.handlers.redo_post.append(_count_restores)


def _origin():
    """(left, top) window coordinates of the region holding the colour UI."""
    r = region(view3d(), 'TOOLS' if LOCATION == 'TOOLS' else 'UI')
    return r.x, r.y + r.height


# Offsets from _origin(), measured on screenshots of the factory layout at 1600x900 (Blender 5.2.5; tool region
# TOOLS_WIDTH wide), with a usable layer (HSV Adjust, Reduce Colors with Manual folded, and Adjust Object Colors shown)
# and no palette (the palettes block is its Import Palette / Create Palette row; the sidebar's Color Palettes panel
# closed); everything below Reduce Colors re-measured with it (M6: 96 px lower in the tool region, 91 in the
# sidebar). swatch: first field (dx, dy), column and row spacing; active: the
# Active Color row, this many px above the first swatch row; icon: select button, px left of a swatch field.
LAYOUT = {'TOOLS': dict(swatch=(53, 447, 70, 23), set=(275, 52), hue_plus=(274, 159), active=58, icon=31,
                        first_run=(150, 81)),
          'NPANEL': dict(swatch=(49, 412, 61, 23), set=(238, 54), hue_plus=(244, 153), active=52, icon=25)}


def button_xy(name):
    """Window coordinates of 'set' (the Set Color check mark), 'hue_plus' or 'first_run' (the red first-run button
    of the header box; measured in the tool region only)."""
    x0, top = _origin()
    dx, dy = LAYOUT[LOCATION][name]
    return x0 + dx, top - dy


def swatch_xy(index):
    """Window coordinates of grid swatch `index`'s colour field (4 per row)."""
    x0, top = _origin()
    dx, dy, sx, sy = LAYOUT[LOCATION]['swatch']
    return x0 + dx + sx * (index % 4), top - dy - sy * (index // 4)


def active_y():
    """Window y of the Active Color row."""
    return swatch_xy(0)[1] + LAYOUT[LOCATION]['active']


def icon_dx():
    return LAYOUT[LOCATION]['icon']


# The "Active Layers" toggles: first row's check box (dx, dy) from _origin() and the row spacing, measured on the
# scene of test_layers.build() (box drawn above Adjust Object Colors in the tool region; own panel in the sidebar).
LAYER_ROWS = {'TOOLS': (28, 390, 20), 'NPANEL': (27, 361, 21)}
# The skip line's Add and Convert buttons (dx of each, dy), same scene: both cases present, the active object usable.
SKIP_BUTTONS = {'TOOLS': (253, 273, 496), 'NPANEL': (221, 243, 468)}


def layer_xy(row):
    x0, top = _origin()
    dx, dy, step = LAYER_ROWS[LOCATION]
    return x0 + dx, top - dy - step * row


def skip_button_xy(which):
    """Window coordinates of the skip line's 'add' or 'convert' button (as SKIP_BUTTONS was measured)."""
    x0, top = _origin()
    add, convert, dy = SKIP_BUTTONS[LOCATION]
    return x0 + (add if which == 'add' else convert), top - dy


def many_colours(n, seed=3):
    """Replace the scene by a grid in Edit Mode with n distinct colours, one per face, on "Color". Channels are
    70 + 3k (k < 26): distinct by at least 3 per step, so one swatch's colour is never mistaken for another's on a
    screenshot (find_swatch), and never saturated green or magenta (open_picker finds the colour wheel by those).
    Above 26^3 colours the step is 1 (k < 64): fine for counts, not for find_swatch."""
    vx.clear_scene()
    side = int(np.ceil(np.sqrt(n)))
    me = bpy.data.meshes.new("Many")
    xs = np.linspace(-2, 2, side + 1)
    me.from_pydata([(x, y, 0) for y in xs for x in xs], [],
                   [(r * (side + 1) + c, r * (side + 1) + c + 1, (r + 1) * (side + 1) + c + 1, (r + 1) * (side + 1) + c)
                    for r in range(side) for c in range(side)])
    k, step = (26, 3) if n <= 26 ** 3 else (64, 1)
    lattice = np.random.default_rng(seed).choice(k ** 3, n, replace=False)
    rgb = 70 + step * np.stack([lattice % k, lattice // k % k, lattice // (k * k)], 1)
    faces = np.resize(rgb, (len(me.polygons), 3))  # every colour at least once
    rgba = np.concatenate([faces, np.full((len(faces), 1), 255)], 1).astype(np.float32) / 255
    a = me.color_attributes.new("Color", 'BYTE_COLOR', 'CORNER')
    a.data.foreach_set("color_srgb", np.repeat(rgba, 4, axis=0).ravel())
    me.color_attributes.active_color = a
    ob = bpy.data.objects.new("Many", me)
    bpy.context.scene.collection.objects.link(ob)
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    bpy.ops.mesh.select_all(action='DESELECT')
    return ob


def find_swatch(rgb, img=None):
    """Window coordinates of the colour field showing `rgb` in the colour UI's region (centroid of its pixels), or
    None when it is not on screen. Ambiguous for the colour the Active Color row shows."""
    r = region(view3d(), 'TOOLS' if LOCATION == 'TOOLS' else 'UI')
    img = screen() if img is None else img
    sub = img[900 - r.y - r.height:900 - r.y, r.x:r.x + r.width].astype(int)
    pts = np.argwhere(np.abs(sub - np.array(rgb)).max(axis=2) <= 1)
    if len(pts) < 50:
        return None
    cy, cx = pts.mean(axis=0)
    return r.x + int(cx), r.y + r.height - int(cy)


def select_button_xy(rgb, img=None):
    """Window coordinates of the select-by-colour button left of the field showing `rgb` (as find_swatch)."""
    r = region(view3d(), 'TOOLS' if LOCATION == 'TOOLS' else 'UI')
    img = screen() if img is None else img
    x, y = find_swatch(rgb, img)
    row = img[900 - y, r.x:x].astype(int)
    left = r.x + np.flatnonzero(np.abs(row - np.array(rgb)).max(axis=1) <= 1).min()  # the field's left edge
    return left - 10, y


def watch_draws():
    """Count calls of the UI's draw functions and keep their tracebacks: ([count], [errors])."""
    ui = vx.mod("ui")
    draws, errors = [0], []

    def wrap(fn):
        def wrapped(*args, **kw):
            draws[0] += 1
            try:
                return fn(*args, **kw)
            except Exception:
                errors.append(traceback.format_exc())
                raise
        return wrapped
    for name in ("draw_header", "draw_hsv", "draw_object_colors"):
        setattr(ui, name, wrap(getattr(ui, name)))
    ui.palettes.draw_palettes = wrap(ui.palettes.draw_palettes)
    return draws, errors


def open_picker(index=2, at=None):
    """Click swatch `index` (or the field at window coordinates `at`) and return the window coordinates of the middle
    of the picker's colour wheel. Blender places the popup above or below the swatch depending on the room, so the
    wheel is found on a screenshot: green and magenta sit on opposite sides of the wheel, so the middle of their
    centroids is its centre (no swatch of the test files has those hues)."""
    x, y = at or swatch_xy(index)
    move(x, y); yield PACE
    press(x, y); yield PACE; release(x, y)

    def masks(img):
        r, g, b = (img[..., i].astype(int) for i in range(3))
        return (g > r + 80) & (g > b + 80), (r > g + 80) & (b > g + 80)
    # the popup is on screen a pass or two after the click; magenta: only the wheel (green: also the gizmo's Y axis)
    green, magenta = masks((yield from screen_shows(lambda img: masks(img)[1].sum() >= 300, "the picker's wheel")))
    cy, cx = (np.argwhere(green).mean(axis=0) + np.argwhere(magenta).mean(axis=0)) / 2
    return int(cx), 900 - int(cy)


def screen_shows(condition, what, timeout=TIMEOUT):
    """Generator: wait until condition(img) is true for a fresh_screen(); returns that screenshot. For a state that
    only the screen shows (a popup open), not for checking a result: take one fresh_screen() and assert on it."""
    t0 = time.monotonic()
    while True:
        img = yield from fresh_screen()
        if condition(img):
            return img
        if time.monotonic() - t0 > timeout:
            raise AssertionError(f"timed out after {timeout:g} s waiting for: {what} on screen")


def screen():
    """The whole screen as a (900, 1600, 3) uint8 array, rows from the top (an xwd dump of the root window, read
    directly: Xvfb's 24-bit TrueColor, 32 bits per pixel, B G R x)."""
    raw = subprocess.run(["xwd", "-root", "-silent"], capture_output=True, check=True).stdout
    h = struct.unpack(">25I", raw[:100])  # header_size, ..., width (4), height (5), ..., bits_per_pixel (11), ...
    assert h[4:6] == (1600, 900) and h[11] == 32 and h[14:17] == (0xFF0000, 0xFF00, 0xFF) and h[7] == 0, h
    pixels = np.frombuffer(raw, np.uint8, offset=h[0] + 12 * h[19]).reshape(900, 1600, 4)  # after the colour map
    return pixels[..., 2::-1]


def drag(points, hold=PACE):
    """Press at the first point, move through the rest, release (window coordinates)."""
    move(*points[0]); yield PACE
    press(*points[0]); yield hold
    for p in points[1:]:
        move(*p); yield hold
    release(*points[-1]); yield hold


CLOSE = (750, 150)  # empty viewport, clear of the picker popup in both locations (the popup opens near its swatch)


def close_picker():
    """A click outside the popup closes it (moving the mouse away does not under simulated input)."""
    move(*CLOSE); yield PACE
    press(*CLOSE); yield PACE; release(*CLOSE); yield PACE


def hex_field(img, near_y):
    """Window coordinates of the Hex field of the open colour picker whose active (blue) HSV tab is vertically nearest
    `near_y`: the tab is 92 px wide, the Hex field 87 px under its bottom edge (Blender 5.2.5, factory theme). Raises
    ValueError when no picker is open."""
    m = np.abs(img.astype(int) - (71, 114, 179)).max(axis=2) <= 3
    hits = {}
    for y in range(img.shape[0]):
        xs = np.flatnonzero(m[y])
        cuts = np.flatnonzero(np.diff(xs) > 40)  # the tab's white "HSV" text splits its blue
        for a, b in zip(np.r_[0, cuts + 1], np.r_[cuts, len(xs) - 1]) if len(xs) else ():
            if 85 <= xs[b] - xs[a] <= 97:
                hits.setdefault(int(xs[a]), []).append(y)
    x, bottom = min(((x, ys[-1]) for x, ys in hits.items() if len(ys) >= 12), key=lambda t: abs(900 - t[1] - near_y))
    return x + 3, 900 - (bottom + 87)


def wheel_centre(img, near_y):
    """Window coordinates of the middle of that picker's colour wheel (works for dark colours, unlike open_picker)."""
    x, y = hex_field(img, near_y)
    return x - 14, y + 199


def type_hex(x, y, rgb):
    """Click the Hex field at (x, y), type `rgb` as hex, confirm with Enter (the caller waits for its effect)."""
    names = "ZERO ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT NINE".split()
    move(x, y); yield PACE
    press(x, y); yield PACE; release(x, y); yield PACE
    key('A', x, y, ctrl=True); yield PACE
    for ch in "%02x%02x%02x" % rgb:
        k = names[int(ch)] if ch.isdigit() else ch.upper()
        win().event_simulate(type=k, value='PRESS', unicode=ch, x=x, y=y)
        win().event_simulate(type=k, value='RELEASE', x=x, y=y)
        yield PACE
    key('RET', x, y); yield PACE


def bind_keys(binds):
    """Test-only shortcuts, {key: (operator idname, {property: value})}, in the add-on keyconfig's Window keymap: a key
    press runs the operator the way a button click does (invoke, an undo step, the redo panel)."""
    km = bpy.context.window_manager.keyconfigs.addon.keymaps.new("Window", space_type='EMPTY', region_type='WINDOW')
    for k, (idname, props) in binds.items():
        kmi = km.keymap_items.new(idname, k, 'PRESS')
        for name, value in props.items():
            setattr(kmi.properties, name, value)


def run_key(k, what, dialog=None):
    """Generator: press `k` over the viewport and wait until the operator it runs (`what`) has run. A dialog it opens
    (Add Effect with a selection asks "Selection Only") is confirmed with Enter; `dialog` True / False: assert that
    it opened / did not."""
    before = last_op()
    key(k, 700, 450)
    yield 0.3
    asked = last_op() == before
    assert dialog is None or dialog == asked, f"{what}: dialog {'did not open' if dialog else 'opened'}"
    if asked:
        key('RET', 700, 450)
    yield from op_ran(before, what)


def show_effects_panel():
    """The Properties editor on the Object Data tab (where the Effects panel is) and a counter of the panel's draws:
    returns ([count], [tracebacks])."""
    props = next(a for a in win().screen.areas if a.type == 'PROPERTIES')
    props.spaces[0].context = 'DATA'
    panel = vx.mod("ui.effects").VERTX_PT_effects
    draws, errors = [0], []
    draw = panel.draw

    def counted(self, context):
        draws[0] += 1
        try:
            draw(self, context)
        except Exception:
            errors.append(traceback.format_exc())
            raise
    panel.draw = counted
    return draws, errors


def stored_and_shown(ob, layer):
    """(stored, evaluated) uint8 colours of a layer."""
    return vx.read_u8(ob, layer), vx.evaluated(ob, layer)
