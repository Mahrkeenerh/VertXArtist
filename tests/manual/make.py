"""Generate the owner's manual test files, one folder per milestone (tests/manual/m1, m2, ...: the .blend files and
a README.md of steps each). Deterministic, rerunnable.

    tests/gui/run.sh tests/manual/make.py [name ...]     (xvfb: also widens the tool region, so the panel shows on open)
    blender -b --factory-startup --python tests/manual/make.py -- [name ...]   (headless: narrow tool region)

Names (e.g. f_multi_object) limit which .blend files are saved; every scenario is still built for the README.

Every file: objects in Edit Mode, solid shading with attribute colours, framed. Expected numbers in the README are
computed here from the mesh data (`reference_selection`, the selection rules written out independently of the add-on).
"""
import colorsys
import os
import sys

import bmesh
import bpy
import numpy as np

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))


# --- building blocks ------------------------------------------------------------------------------------------

def clear():
    if bpy.context.object and bpy.context.object.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    for coll in (bpy.data.objects, bpy.data.meshes, bpy.data.materials, bpy.data.collections, bpy.data.node_groups,
                 bpy.data.palettes):
        for x in list(coll):
            coll.remove(x)
    for sc in list(bpy.data.scenes):
        if sc != bpy.context.scene:
            bpy.data.scenes.remove(sc)


def grid(name, nx, ny, size=1.0, location=(0, 0, 0)):
    """An nx by ny grid of quads, faces in row-major order (face index = row * nx + column)."""
    me = bpy.data.meshes.new(name)
    xs, ys = np.linspace(-size, size, nx + 1), np.linspace(-size * ny / nx, size * ny / nx, ny + 1)
    verts = [(x, y, 0.0) for y in ys for x in xs]
    faces = [(r * (nx + 1) + c, r * (nx + 1) + c + 1, (r + 1) * (nx + 1) + c + 1, (r + 1) * (nx + 1) + c)
             for r in range(ny) for c in range(nx)]
    me.from_pydata(verts, [], faces)
    ob = bpy.data.objects.new(name, me)
    ob.location = location
    bpy.context.scene.collection.objects.link(ob)
    return ob


def cube(name, location=(0, 0, 0), subdiv=0):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    if subdiv:
        bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=subdiv, use_grid_fill=True)
    bm.to_mesh(me)
    ob = bpy.data.objects.new(name, me)
    ob.location = location
    bpy.context.scene.collection.objects.link(ob)
    return ob


def paint(ob, layer, corner_rgba, data_type='BYTE_COLOR', domain='CORNER'):
    """Create `layer` and fill it: corner_rgba is (n, 4) uint8 per corner (or per vertex for POINT)."""
    a = ob.data.color_attributes.new(layer, data_type, domain)
    a.data.foreach_set("color_srgb", (np.asarray(corner_rgba, np.float32) / 255).ravel())
    ob.data.color_attributes.active_color = a
    ob.data.color_attributes.render_color_index = ob.data.color_attributes.find(layer)
    return a


def per_face(ob, face_rgba):
    """Expand one colour per face to the face's corners."""
    sizes = np.array([len(p.vertices) for p in ob.data.polygons])
    return np.repeat(np.asarray(face_rgba, np.uint8), sizes, axis=0)


def rgb(*c, a=255):
    return (*c, a)


def finish(active, others=(), select_mode=(False, False, True)):
    for ob in bpy.context.scene.objects:
        ob.select_set(ob is active or ob in others)
    bpy.context.view_layer.objects.active = active
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.context.tool_settings.mesh_select_mode = select_mode
    bpy.ops.mesh.select_all(action='DESELECT')


# --- scenarios ------------------------------------------------------------------------------------------------
# Each returns (README section text). Colours are display (sRGB) bytes.

DISTINCT = [rgb(230, 40, 40), rgb(240, 150, 30), rgb(245, 220, 40), rgb(60, 180, 70),
            rgb(40, 190, 200), rgb(50, 80, 220), rgb(150, 60, 200), rgb(240, 240, 240)]


def a_distinct():
    ob = grid("Distinct Grid", 8, 8)
    faces = [DISTINCT[(r // 2) * 2 % 8 + (c // 4)] for r in range(8) for c in range(8)]  # 8 patches of 2x4
    paint(ob, "Color", per_face(ob, faces))
    finish(ob)
    return """8 clearly distinct colours in patches of 8 faces (32 corners each).
1. Look at Object Colors: 8 swatches, sorted by hue (the grey-white (240, 240, 240) first: no saturation counts as
   hue 0). Drag one in its picker: the patch follows live. Close the picker, Ctrl+Z once: the patch is back (one undo
   step per drag).
2. Click a swatch's arrow icon: its 8 faces get selected. Shift+click another: added (redo panel: Additive).
3. Set Color: pick a colour in the Set Color field, press the check mark: the selected faces get it (RGB only;
   alpha is left alone until layer channel tags arrive in M3).
4. Merge: open swatch 1's picker and type swatch 2's hex value. After ~1 s the list shows 7 swatches; editing the
   merged swatch later moves both patches."""


def b_families():
    ob = grid("Shade Families", 9, 6)
    hues = (0.0, 0.33, 0.62)  # red, green, blue
    faces = []
    for r in range(6):
        for c in range(9):
            s, v = 0.45 + 0.15 * (c % 3), 0.5 + 0.1 * (r // 2)
            faces.append(rgb(*(round(x * 255) for x in colorsys.hsv_to_rgb(hues[c // 3], s, v))))
    paint(ob, "Color", per_face(ob, faces))
    finish(ob)
    hsv = [colorsys.rgb_to_hsv(*(x / 255 for x in f[:3])) for f in faces]
    first = min(range(len(faces)), key=lambda i: hsv[i])  # the first swatch: lowest hue, then saturation, value
    first_rgb = tuple(int(x) for x in faces[first][:3])

    def picked(tol, ignore=(False, False, False)):  # v3.5.3's HSV test, per face: indices selected
        a = hsv[first]
        out = []
        for i, h in enumerate(hsv):
            dh = abs(h[0] - a[0])
            d = (min(dh, 1 - dh), abs(h[1] - a[1]), abs(h[2] - a[2]))
            if all(ig or x <= tol for ig, x in zip(ignore, d)):
                out.append(i)
        return out

    def hits(tol, ignore=(False, False, False)):
        sel = picked(tol, ignore)
        reds = sum(hsv[i][0] < 0.1 for i in sel)
        return f"{len(sel)} faces" + (", all red" if reds == len(sel) else f", {reds} of them red")
    return f"""3 hue families (red, green, blue) x 3 saturations x 3 values = {len(set(faces))} colours, 2 faces each.
The first swatch is {first_rgb}, a red of the lowest saturation (byte rounding makes hue and saturation slightly
uneven, so within a family the order does not follow value).
1. Click the first swatch's arrow ({hits(0.0001)}). In the redo panel (bottom left) set HSV Tolerance 0.3:
   {hits(0.3)}; 0.15: {hits(0.15)} (of 18 red faces).
2. In the same redo panel: HSV Tolerance back to 0.0001, tick Ignore Saturation and Ignore Value:
   {hits(0.0001, (False, True, True))}. Ignore Hue instead: {hits(0.0001, (True, False, False))} (same saturation and
   value, any hue). A new click on any arrow starts again from exact matching (HSV Tolerance 0.0001, nothing
   ignored).
3. Select all (A), in the HSV Adjust box press Hue + a few times: every colour shifts hue together; swatches follow.
   Ctrl+Z once per click."""


def c_mixed():
    ob = grid("Mixed Corners", 5, 4)
    me = ob.data
    red, blue = rgb(220, 30, 30), rgb(30, 60, 220)
    corners = []
    for p in me.polygons:  # face in column k has its first k corners blue (k = 0..4)
        k = p.index % 5
        corners += [blue if i < k else red for i in range(len(p.vertices))]
    paint(ob, "Color", corners)
    rows = []
    for t in (0.0, 0.25, 0.5, 0.75, 1.0):
        r = len(reference_selection(ob, "Color", (220, 30, 30), "face", t))
        b = len(reference_selection(ob, "Color", (30, 60, 220), "face", t))
        rows.append(f"| {t} | {r} | {b} |")
    any_r = len(reference_selection(ob, "Color", (220, 30, 30), "vert", 0.0))
    any_b = len(reference_selection(ob, "Color", (30, 60, 220), "vert", 0.0))
    finish(ob)
    return f"""5 x 4 quads; the faces of column k (k = 0..4) have k of their 4 corners blue, the rest red: one
column all red, one all blue. Vertices are shared by up to 4 faces, so they mix too. The Statistics overlay (top left
of the viewport) counts the selected faces and vertices.
1. Face select mode (3). In Preferences > Add-ons > VertX Artist set Default Selection Tolerance, or use the redo
   panel's Tolerance after clicking a swatch's arrow.
2. Vertex or Edge mode (1 / 2): Tolerance plays no part; a vertex is selected when any of its corners has the colour
   ({any_r} vertices for red, {any_b} for blue), whatever the Tolerance (v3.5.3 applied it with HSV Tolerance 0).
3. Expected faces in Face mode. A face qualifies when matching / total >= 1 - tolerance and at least one corner
   matches, so Tolerance 1.0 selects every face with a corner of the colour (v3.5.3 selected every face there):

| Tolerance | Red | Blue |
|---|---|---|
""" + "\n".join(rows)


def d_bare():
    a, b = cube("Bare Cube", (0, 0, 0)), cube("Bare Cube 2", (2.5, 0, 0))
    finish(a, [b])
    return """Two cubes without any colour attribute, both in Edit Mode. Viewport colour type is set to Material here
on purpose.
1. The header box shows a red "Add Color Layer" button (HSV Adjust and Object Colors are not shown yet).
   Click it.
2. Both cubes get a white "Color" layer (Byte Color, Face Corner), active and used for render; one white swatch
   appears; the viewport switches to attribute colours (white and the grey material look alike: check Viewport
   Shading (the arrow next to the shading buttons, top right) > Color: Attribute).
3. Ctrl+Z once: the layers are gone again, the button is back."""


def e_wrong_types():
    obs, shades = [], set()
    for i, (name, dt, dom) in enumerate((("Float Point", 'FLOAT_COLOR', 'POINT'), ("Byte Point", 'BYTE_COLOR', 'POINT'),
                                         ("Float Corner", 'FLOAT_COLOR', 'CORNER'))):
        ob = cube(name, (2.5 * i, 0, 0), subdiv=2)
        z = np.array([v.co.z for v in ob.data.vertices])
        if dom == 'POINT':
            t = (z - z.min()) / np.ptp(z)
        else:
            t = np.array([(z[l.vertex_index] - z.min()) / np.ptp(z) for l in ob.data.loops])
        cols = np.stack([255 * t, 80 + 0 * t, 255 * (1 - t), 255 + 0 * t], axis=1).round().astype(np.uint8)
        a = paint(ob, "Paint", cols, dt, dom)
        got = np.empty(len(a.data) * 4, np.float32)
        a.data.foreach_get("color_srgb", got)
        got = (np.clip(got.reshape(-1, 4)[:, :3], 0, 1) * np.float32(255) + np.float32(0.5)).astype(np.uint8)
        # ^ what Convert reads (setup.corner_bytes, attrs.to_u8)
        shades |= {tuple(int(x) for x in c) for c in got}
        obs.append(ob)
    finish(obs[0], obs[1:])
    n = len(shades)
    return f"""Three cubes, each with a layer "Paint" of a type the tools cannot edit: Float Color on points, Byte Color
on points, Float Color on corners (a red-to-blue gradient by height). All three in Edit Mode.
1. The header box shows a red "Convert 'Paint' to Byte Color" button. Click it.
2. All three become Byte Color on Face Corner with the same name and the same look (no colour shift); {n} swatches
   appear (the gradient's shades).
3. Ctrl+Z once: the old types are back.
(Blender's own Convert refuses Edit Mode; this one stays in Edit Mode.)"""


def f_multi():
    red, white, green, blue, black, grey = (rgb(220, 40, 40), rgb(255, 255, 255), rgb(40, 200, 60), rgb(40, 60, 220),
                                            rgb(0, 0, 0), rgb(128, 128, 128))
    a = cube("Part A", (0, 0, 0))
    paint(a, "Color", per_face(a, [red, white, red, white, red, white]))
    b = cube("Part B", (2.5, 0, 0))
    paint(b, "Color", per_face(b, [grey] * 6))
    paint(b, "Paint", per_face(b, [green, white, green, green, green, white]))  # active: the last one painted
    m = cube("Mask Part", (5, 0, 0))
    paint(m, "Mask", per_face(m, [white, black, black, white, black, black]))
    f = cube("Float Part", (7.5, 0, 0))
    paint(f, "Float", [rgb(200, 100, 50)] * len(f.data.loops), 'FLOAT_COLOR')
    t1 = cube("Twin", (0, 3, 0))
    paint(t1, "Color", per_face(t1, [blue, red] * 3))
    t2 = bpy.data.objects.new("Twin (linked)", t1.data)
    t2.location = (2.5, 3, 0)
    bpy.context.scene.collection.objects.link(t2)
    meshes = {"Part A": a, "Part B": b, "Mask Part": m, "Twin": t1}  # the twins' mesh once

    def faces_of(colour, objs):  # faces of this colour on each object's own active layer (no add-on code)
        out = 0
        for ob in objs:
            lay = ob.data.color_attributes.active_color
            cols = [tuple(round(x * 255) for x in d.color_srgb[:3]) for d in lay.data]
            out += sum(cols[p.loop_start] == tuple(colour[:3]) for p in ob.data.polygons)
        return out

    def swatches(objs):
        out = set()
        for ob in objs:
            out |= {tuple(round(x * 255) for x in d.color_srgb[:3]) for d in ob.data.color_attributes.active_color.data}
        return len(out)

    every, no_mask = list(meshes.values()), [a, b, t1]
    text = f"""Each object uses its own active color layer, whatever its name. Part A: "Color" (red / white);
Part B: "Paint" active (green / white; its "Color" layer is grey and not active); Mask Part: "Mask" (white / black, a
mask whose white collides with the real whites); Float Part: only a Float Color layer (not usable); Twin and
Twin (linked) share one mesh on "Color" (blue / red). All in Edit Mode, Part A active (Blender puts only one of a
linked pair into Edit Mode).
1. An "Active Layers:" box above Adjust Object Colors lists Color (2), Mask (1), Paint (1), all ticked (the twins'
   mesh counts once). Adjust Object Colors says "1 skipped, no usable layer" (Float Part), with a Convert button
   (circling arrows) at the end of that line. Swatches: {swatches(every)} (white counted once for A, B and Mask).
2. Click the white swatch's arrow: {faces_of(white, every)} faces selected (A, B and Mask Part).
3. Untick Mask: the black swatch disappears ({swatches(no_mask)} swatches) and the file counts as modified. The white
   arrow now selects {faces_of(white, no_mask)} faces (A and B only); dragging the white swatch recolours A and B,
   never Mask Part. Ctrl+Z right after unticking ticks it again (each toggle is one undo step); Ctrl+Shift+Z unticks.
   Undoing other steps, also across Tab, never flips it.
4. With Mask unticked, select all (A) and press Set Color, or HSV Adjust Value - (white and black have no hue, so
   Hue + would not show): every selected face changes, Mask Part included (those act on the selection, each object
   on its own layer); the status bar says Float Part was skipped. (A swatch arrow does not repeat that warning.)
5. Save, reopen: Mask is still unticked (stored in the file). A new file starts with everything ticked.
6. In Part B's Object Data properties make "Color" active: the list becomes Color (3), Mask (1) at once and the
   green swatch is replaced by grey. Untick and tick again: no Refresh needed anywhere.
7. Tab out, select only Part A and Twin, Tab in: one layer name, so no "Active Layers" box at all.
8. Reopen the file and click the Convert button on the skip line: only Float Part changes (to Byte Color, same
   colours), the line goes; Ctrl+Z brings it back."""
    finish(a, [b, m, f, t1, t2])
    return text


def g_alpha():
    ob = grid("Alpha Steps", 8, 8)
    faces = [rgb(*(DISTINCT[c // 2][:3]), a=(255, 170, 85, 0)[r // 2]) for r in range(8) for c in range(8)]
    paint(ob, "Color", per_face(ob, faces))
    finish(ob)
    return """4 colours x 4 alpha levels (255, 170, 85, 0), each level a band of 2 rows. Read alpha in the Spreadsheet
editor (Face Corner domain); the viewport is not a reliable alpha check.
Object Colors shows 4 swatches: a colour is one swatch whatever its alpha.
1. Select some faces across the bands, Set Color: RGB changes, each corner keeps its alpha (Spreadsheet). Its redo
   panel shows only an RGB Color. Ctrl+Z restores.
2. Drag a swatch: RGB changes, each corner keeps its own alpha. Ctrl+Z restores.
(Writing alpha comes with layer channel tags in M3; the panel has no channel toggles until then.)"""


def h_hidden():
    ob = grid("Hidden And Selected", 8, 8)
    faces = [DISTINCT[(r // 4) * 2 + (c // 4)] for r in range(8) for c in range(8)]  # 4 quadrants
    paint(ob, "Color", per_face(ob, faces))
    finish(ob)
    bm = bmesh.from_edit_mesh(ob.data)
    bm.faces.ensure_lookup_table()
    for f in bm.faces:
        r, c = divmod(f.index, 8)
        if r < 2 and c < 4:
            f.hide_set(True)  # top-left quadrant: its lower half hidden
        elif r >= 6 and c >= 4:
            f.select_set(True)  # part of the bottom-right quadrant selected
    bm.select_flush_mode()
    bmesh.update_edit_mesh(ob.data)
    return """4 colour quadrants of 16 faces. 8 faces of the first quadrant are hidden; 8 faces of the last quadrant are
selected.
1. Active Color shows the selected faces' colour (the last quadrant's).
2. Click the first quadrant's swatch arrow: only its 8 visible faces get selected, never hidden ones. Alt+H reveals
   the rest (Blender selects what it reveals).
3. Reopen the file. Pick a colour in the Set Color field and press the check mark: exactly the 8 selected faces
   change; the swatch list gains the new colour.
4. Reopen the file. Vertex mode (1), select all (A), Set Color: every visible face changes; Alt+H: the hidden faces
   kept their colour, also at the corners they share with selected vertices (v3.5.3 recoloured those). The same holds
   for HSV Adjust."""


def many(name, side, seed):
    """A side x side grid, a random colour per face, a quarter of the faces white. Returns (object, distinct count)."""
    ob = grid(name, side, side, size=2.0)
    rng = np.random.default_rng(seed)
    faces = rng.integers(0, 256, (len(ob.data.polygons), 4)).astype(np.uint8)
    faces[:, 3] = 255
    faces[: len(faces) // 4] = rgb(240, 240, 240)
    paint(ob, "Color", per_face(ob, faces))
    finish(ob)
    return ob, len({tuple(f[:3]) for f in faces})


LIST = """Above 60 colours (preference "List Above", also in the header's gear popover) the swatches sit in a list box
with its own scroll bar, as tall as the grid of 60 colours (15 rows at the default 4 Object Color Columns), so the
controls around it stay in place. Like any Blender list, it scrolls back to the top when resized or when its number of
rows changes."""


def i_many():
    _, n = many("Many Colors", 100, 11)
    return f"""10,000 faces, a random colour per face ({n:,} distinct colours; a quarter of the faces share one white,
(240, 240, 240)).
{LIST}
1. Object Colors shows one swatch per colour, {n:,} of them (no limit, as in v3.5.3), 4 per row in the list box.
   The mouse wheel over the box scrolls the list, not the panel, also at either end; the scroll bar drags;
   the ::: handle under the box makes it taller, or shorter down to 3 rows.
2. The panel stays responsive: measured under xvfb with 7,500 colours, a window redraw takes about 0.04 s with the
   list box (0.17 s as a plain grid).
3. Drag a swatch from deep down the list in its picker: its faces follow live; close the picker, Ctrl+Z once
   restores them. Shift+click a second swatch's arrow: added to the selection (as in the grid).
4. Select By Color on white selects 2,500 faces; Set Color and HSV Adjust work as anywhere else.
5. Select one face: Active Color (above the list) shows its colour."""


def l_mid():
    _, n = many("Few Hundred Colors", 18, 5)
    return f"""324 faces, a random colour per face ({n} distinct colours; a quarter of the faces share one white,
(240, 240, 240)).
{LIST}
1. Compare with a_distinct_colors.blend (8 colours, plain grid): same swatches (arrow button and colour field), the
   rows sit a little closer and the list box has a darker background and a scroll bar.
2. Preferences (gear in the header) > Object Color Columns 8: 8 swatches per row, {-(-n // 8)} rows in the box, which
   is now 8 rows tall (the grid of 60 colours). The ::: handle makes it taller or shorter.
3. Back to 4 columns. Gear > List Above {n}: the plain grid is back; back to 60: the list box again.
4. The wheel scrolls the box; a drag in a picker + Ctrl+Z as in i_many_colors."""


def j_heavy():
    ob = grid("Heavy", 500, 500, size=3.0)
    me = ob.data
    centers = np.array([p.center[:2] for p in me.polygons])
    faces = np.tile(np.array(rgb(200, 200, 200), np.uint8), (len(centers), 1))
    for (cx, cy, r), col in zip(((-1.5, -1.5, 1.0), (1.5, -1.5, 1.0), (-1.5, 1.5, 1.0), (1.5, 1.5, 0.6)),
                                (rgb(220, 50, 50), rgb(50, 180, 70), rgb(50, 90, 220), rgb(240, 200, 40))):
        faces[np.hypot(centers[:, 0] - cx, centers[:, 1] - cy) < r] = col
    paint(ob, "Color", per_face(ob, faces))
    finish(ob)
    counts = {tuple(c): int(n) for c, n in zip(*np.unique(faces[:, :3], axis=0, return_counts=True))}
    grey = counts[(200, 200, 200)] * 4
    return f"""250,000 quads = {len(me.loops):,} corners: grey background ({grey:,} corners, the dominant colour) and four
large discs. The file opens zoomed in near two discs (from further out the edit-mode wire hides the colours).
1. Drag the grey swatch in its picker for a few seconds: judge the feel (each tick rewrites {grey:,} corners).
2. Drag a disc colour: should feel immediate.
3. Ctrl+Z after each drag: one step each (holding the mouse still mid-drag for more than 0.4 s may split a drag
   into two steps: accepted).
4. Select By Color, Set Color (select all), HSV +: judge the speed (if you have v3.5.3 in another Blender, compare
   on this file)."""


def k_topology():
    ob = cube("Topology Cube", subdiv=3)
    me = ob.data
    normals = np.array([p.normal[:] for p in me.polygons])
    faces = [DISTINCT[int(np.argmax(np.abs(n)) * 2 + (n[np.argmax(np.abs(n))] > 0))] for n in normals]  # one per side
    paint(ob, "Color", per_face(ob, faces))
    finish(ob)
    return """A subdivided cube, one colour per side (6 swatches). No Refresh button exists any more: the swatches must
follow every change on their own.
1. Select about 3 faces next to an edge of a side, Subdivide (right click > Subdivide): the swatches stay the same
   6; drag a swatch: the new faces follow.
2. In the Adjust Last Operation panel (bottom left of the viewport) set Number of Cuts 2, then 3: the cube changes
   each time; click a swatch's arrow: exactly that colour's faces get selected; drag a swatch: exactly its faces
   follow (the redo panel undoes and runs Subdivide again; the swatches must follow that too).
3. Extrude the selected faces (E) next to the edge: the new side faces carry the colours; swatches stay right.
4. Delete some faces (X > Faces), then Ctrl+Z, Ctrl+Shift+Z: swatches follow every step without any click."""


# --- milestone 2: effects and gradients -----------------------------------------------------------------------
# These files hold effect stacks, so the add-on is loaded to build them (stacks and gradients are made with its own
# operators, as a user would). Expected numbers are computed here: paths from the boxes' known corners with the rule
# of plan 12.18 written out, colours from the published blend formulas in display space (bytes / 255).

WHITE_RGBA = rgb(255, 255, 255)
M2_INTRO = ("The Effects panel is in the Properties editor, Object Data tab (each file opens on that tab). An effect is "
            "blended over the stack's base layer by a geometry-nodes modifier \"VertX Effects\" on every mesh of the "
            "collection; the stored colours (what every VertX tool reads and writes) never change, the viewport shows "
            "the result. Files m2_f, h and i open in Edit Mode, the others in Object Mode. Effects is the last panel of the "
            "Object Data tab: Ctrl+click its header to collapse every other panel there. Every change made in the "
            "Effects panel is one Ctrl+Z, in Edit Mode too (Blender 5.2 records none there: the add-on records the step "
            "0.4 s after the last change, with the whole file; on the 1,000,000-corner plate of m2_i such a step takes "
            "about 40 ms, a step of the mesh alone about 20 ms).")
SHOWN = """Shown colours (what the viewport shows, after the effects) can be read in the Python Console, in Object Mode:
`ev = C.object.evaluated_get(C.evaluated_depsgraph_get()).data; print([tuple(round(c * 255) for c in
ev.color_attributes["Color"].data[p.loop_start].color_srgb[:3]) for p in ev.polygons])` (first corner of each face).
Numbers below may be off by one (byte rounding)."""


def addon():
    """The add-on, loaded once (as the GUI tests do: tests/vx.py)."""
    sys.path.insert(0, os.path.dirname(HERE))
    import vx
    if "VX_PKG" not in os.environ:
        vx.load_addon()
    return vx


def collection(name, parent=None):
    c = bpy.data.collections.new(name)
    (parent or bpy.context.scene.collection).children.link(c)
    return c


def column(name, lo, hi, coll, levels=1, color=WHITE_RGBA):
    """A box from world corner `lo` to `hi`, its sides cut into `levels` rings (vertices at every 1 / levels of its
    height), in `coll`, with a "Color" layer of one colour. The object sits at the origin: local = world."""
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    ring = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    verts = [(x, y, z) for z in np.linspace(z0, z1, levels + 1) for x, y in ring]
    faces = [(k * 4 + i, k * 4 + (i + 1) % 4, (k + 1) * 4 + (i + 1) % 4, (k + 1) * 4 + i)
             for k in range(levels) for i in range(4)]
    faces += [(3, 2, 1, 0), tuple(levels * 4 + i for i in range(4))]
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    ob = bpy.data.objects.new(name, me)
    coll.objects.link(ob)
    paint(ob, "Color", [color] * len(me.loops))
    return ob


def plate(name, nx, ny, coll, size=1.0, location=(0, 0, 0), color=WHITE_RGBA, faces=None):
    """A grid (see grid()) moved into `coll`, with a "Color" layer: one colour, or one per face (`faces`)."""
    ob = grid(name, nx, ny, size, location)
    bpy.context.scene.collection.objects.unlink(ob)
    coll.objects.link(ob)
    paint(ob, "Color", [color] * len(ob.data.loops) if faces is None else per_face(ob, faces))
    return ob


def make_stack(ob):
    """Effects on the active mesh's collection (the panel's Create Effects button)."""
    addon()
    select_only(ob)
    assert bpy.ops.vertx_artist.stack_create() == {'FINISHED'}


def select_only(ob, others=()):
    for o in bpy.context.scene.objects:
        o.select_set(o is ob or o in others)
    bpy.context.view_layer.objects.active = ob


def add_effect(kind, **settings):
    """Add an effect to the active object's stack (Object Mode: the whole stack) and set it up."""
    assert bpy.ops.vertx_artist.effect_add(kind=kind) == {'FINISHED'}
    vx = addon()
    e = vx.mod("stack.members").stack_of(bpy.context.active_object).vertx_stack.effects[-1]
    for k, v in settings.items():
        setattr(e, k, v)
    return e


def finish_object_mode(active, others=()):
    if bpy.context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    select_only(active, others)


def path_over(points):
    """Plan 12.18's placement rule written out: up world Z through the XY middle of the bounding box, or along its
    longest axis when it is flat (Z extent under 1% of the largest). (start, end) as rounded tuples."""
    p = np.asarray(points, float)
    lo, hi = p.min(0), p.max(0)
    ext = hi - lo
    axis = 2 if ext[2] >= 0.01 * ext.max() else int(np.argmax(ext))
    s, e = (lo + hi) / 2, (lo + hi) / 2
    s[axis], e[axis] = lo[axis], hi[axis]
    return tuple(round(float(x), 3) + 0.0 for x in s), tuple(round(float(x), 3) + 0.0 for x in e)


def corners(lo, hi):
    return [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]


def u8(x):
    """Display-space value(s) 0-1 -> byte(s): a tuple for a colour, an int for one value."""
    b = np.rint(np.clip(x, 0, 1) * 255).astype(int)
    return tuple(b.tolist()) if b.ndim else int(b)


def m2_a_first():
    props = collection("Props")
    painted = column("Painted", (0, 0, 0), (1, 1, 2), props, color=rgb(200, 120, 60))
    plain = column("Plain", (2, 0, 0), (3, 1, 1), props, color=rgb(90, 160, 220))
    bare = column("Bare", (4, 0, 0), (5, 1, 1.5), props)
    bare.data.color_attributes.remove(bare.data.color_attributes["Color"])
    finish_object_mode(bare)
    s, e = path_over(corners((0, 0, 0), (1, 1, 2)) + corners((2, 0, 0), (3, 1, 1)) + corners((4, 0, 0), (5, 1, 1.5)))
    return f"""First effect on a bare collection, Object Mode. Collection "Props": Painted (orange), Plain (blue), Bare
(no colour layer, active). Properties editor > Object Data tab > "Effects" panel (at the bottom).
1. Bare is active: the Effects panel shows a red "Add Color Layer" button (no dead end). Click it: Bare gets a white
   "Color" layer; the panel now offers "Create Effects on "Props"". Ctrl+Z: the layer is gone, the red button back.
   Ctrl+Shift+Z.
2. Click "Create Effects on "Props"": all three get a modifier "VertX Effects" (Modifier tab: first in the list, "Edit Mode"
   display off: an empty stack costs nothing). The panel shows Base Layer "Color", an empty effect list with + / - and
   up / down buttons beside it (Copy Effects and the trash button below them).
3. + > Solid Color: all three objects turn white (Mix, strength 1, the Set Color colour, white by default). Change
   the colour in the box below the list: all three follow live. Strength (the unlabelled number field at the right
   of the effect's row) 0.5: halfway back to the stored colours.
   The modifier's "Edit Mode" display is now on (the stack shows an effect).
4. + > Gradient (Object Mode, Bare selected and active): a gradient for Bare alone, from {path_over(corners((4, 0, 0),
   (5, 1, 1.5)))[0]} (black, bottom) to {path_over(corners((4, 0, 0), (5, 1, 1.5)))[1]} (white, top), drawn as a tube in
   front; Multiply darkens Bare towards its bottom only (the gradient covers the whole stack, but beyond an end it
   keeps the end colour: Painted and Plain get the colour of the height they are at). Ctrl+Z; deselect everything
   (Alt+A) but keep Bare active, + > Gradient again: now it spans all three: {s} to {e}.
5. Select Painted, then Plain: each panel shows the same stack (one stack per collection).
6. Ctrl+Z repeatedly back to the start: every step undoes one action, Bare loses its layer last."""


def m2_b_placement():
    parts, other, floor_c = collection("Parts"), collection("Other"), collection("Floor")
    A, B, C = ((0, 0, 0), (2, 2, 4)), ((10, 0, 0), (12, 2, 1)), ((-6, 0, 0), (-4, 1, 3))
    a = column("A", *A, parts)
    b = column("B", *B, parts)
    c = column("C", *C, other)
    fl = plate("Floor", 20, 10, floor_c, size=10.0, location=(10, 13, 0))
    for ob in (c, fl, a):
        make_stack(ob)
    finish_object_mode(a)
    a.select_set(False)  # active, nothing selected
    ab = corners(*A) + corners(*B)
    tops = [p for p in corners(*A) if p[2] == 4] + [p for p in corners(*B) if p[2] == 1]
    fl_pts = [(10 + x, 13 + y, 0) for x in (-10, 10) for y in (-5, 5)]
    vert = [p for p in corners(*A) if p[2] == 0][0]  # one bottom vertex of A: no extent, widens to the edited meshes
    rows = [("Object Mode, nothing selected (A active)", path_over(ab), "none"),
            ("Object Mode, B selected and active", path_over(corners(*B)), "none"),
            ("Object Mode, A active, A and C selected (C is in another stack)", path_over(corners(*A)), "none"),
            ("Edit Mode on A and B, nothing selected", path_over(ab), "none"),
            ("Edit Mode on A and B, the top faces of A and B selected", path_over(tops), "the two top faces"),
            ("same selection, then Clear on the effect's mask row: the mask goes, the path stays", path_over(tops),
             "none"),
            (f"Edit Mode on A alone, one vertex {vert} selected (vertex mode)", path_over(corners(*A)),
             "that vertex's 3 corners"),
            ("Floor (its own stack), Object Mode, Floor selected and active: flat", path_over(fl_pts), "none")]
    table_rows = "\n".join(f"| {i + 1} | {ctx} | {s} | {e} | {m} |" for i, (ctx, (s, e), m) in enumerate(rows))
    return f"""Where a new gradient goes (plan 12.18: it spans what it colours). Collection "Parts" (stack): A
{A[0]}..{A[1]} and B {B[0]}..{B[1]}; "Other" (its own stack): C {C[0]}..{C[1]}; "Floor" (its own stack): a flat
20 x 10 plate. All white. Object Mode, A active, nothing selected. Before each row: Ctrl+Z the previous gradient
(or + > Gradient again after setting things up). Read a path: click its tube, Tab, select a point, sidebar (N) >
Item > Vertex, and switch the Local / Global toggle above the coordinates to Global (Local shows them relative to the
gradient object); the start is the black end, the lower point (a flat path: the lower coordinate).

| # | Context | Start (black) | End (white) | Mask |
|---|---|---|---|---|
{table_rows}

Row 5: the gradient acts on the two top faces only (the effect's Mask field names a new layer "Mask"): B's top, at the
black end, darkens; A's top, at the white end, stays white (Multiply by white); every other face stays white. Row 7: the
three corners round that vertex, at the black end of A's gradient, turn dark. Row 6 and the Object Mode rows: no mask
(the Mask field is empty), the whole stack; in row 6 the gradient keeps the path it got from the selection. C never changes (another stack)."""


def m2_c_gradient_edit():
    coll = collection("Columns")
    col = column("Column", (0, 0, 0), (1, 1, 4), coll, levels=4)
    make_stack(col)
    add_effect('GRADIENT')
    finish_object_mode(col)
    first = [u8(z / 4) for z in range(5)]
    moved = [u8(min(z / 2, 1)) for z in range(5)]
    return f"""Editing a gradient natively. "Column" (white, 4 rings, heights 0..4) with one gradient, black at the
bottom to white at the top, Multiply. {SHOWN}
1. The column shows the gradient itself (Multiply over white): heights 0, 1, 2, 3, 4 show grey
   {', '.join(map(str, first))}.
2. Click the tube, Tab (the path is a two-point wire), press 1 (vertex select), select the top point, G Z -2 (move it
   down to height 2): heights 0..4 now {', '.join(map(str, moved))} (beyond the end of the path the end colour holds).
3. With the top point selected: E Z 2 (extrude up): a third point, the new end; the stop list (Object Data >
   Effects, the Column's panel, or the gradient object's own) shows Start, Point 2, End; Point 2 keeps the colour it
   had (white), the new End is white too (an extruded point copies its source's). Then G X 1.5: the end moves aside,
   the path bends at Point 2. Hover the Shape drop-down (left of Soften, it shows its value): Straight "Straight lines from point to
   point", Smooth "A smooth curve through the points", Rounded "Rounded corners: the curve passes near the points".
   Shape Rounded: the tube cuts the corner at Point 2 (a rounded bend that passes near the point, not through it);
   Smooth: a curve through Point 2; Straight: the sharp bend again. The column's colours around height 2 follow.
4. Set Point 2's colour to red in the list: the column turns red around height 2. Tab out, Tab in: unchanged.
5. Press + on the Start row: a percent stop at 50% between Start and Point 2 (its colour halfway). Set it to 25%
   and blue: a blue band near height 0.5; the tube shows a bulge there.
6. Select the edge between Start and Point 2, right click > Subdivide: the new point is a stop too, of the two
   points' mixed colour (Blender gives a new point its neighbours' mix of every point attribute, the stop flag
   included: a known limit). X on its row: it stays on the path as a shape point, the colours do not move. Select it,
   "Pin Selected Points": a stop again, of the colour it was showing.
7. X on Point 2's row: it stays on the path as a shape point; its colour is gone from the list.
8. "Reverse Colors" (the arrows button): the colours swap ends. Shape "Smooth", then "Rounded": the tube bends
   through / near the points at the bend. Soften 0.5: colours of nearby parts of the path blend.
9. Select the pinned point made in step 6, X > Dissolve Vertices: one stop fewer, the other colours stay where they
   were (a percent stop after it moves into the span before it); Ctrl+Z: it is back with its own colour, the list
   exactly as before. X > Vertices instead: the Start is left loose, the panel says
   "Gradient not applied: The path has a loose point." and the column shows its stored white; Ctrl+Z. Select all
   and press F: "Gradient not applied: The path contains faces."; Ctrl+Z.
10. Ctrl+Z all the way back: every path edit (move, extrude, subdivide, dissolve), Pin, X on a row, +, Reverse, each
   colour edit, the percent, Shape and Soften is one step, and none takes another one with it. Ctrl+Shift+Z all the
   way forward: the same states again, in order (Soften and the percent stop included). The panel, the tube and the
   column always agree."""


def blends():
    """[(name, a, b, f) -> display-space result] of the modes the files use (Blender's ramp_blend formulas)."""
    return {"MIX": lambda a, b, f: (1 - f) * a + f * b,
            "MULTIPLY": lambda a, b, f: a * (1 - f + f * b),
            "SCREEN": lambda a, b, f: 1 - (1 - f + f * (1 - b)) * (1 - a),
            "ADD": lambda a, b, f: np.clip(a + f * b, 0, 1)}


def m2_d_blend():
    coll = collection("Tiles")
    base = [rgb(200, 100, 50), rgb(30, 160, 90), rgb(240, 240, 240), rgb(90, 60, 180)]
    ob = plate("Tiles", 4, 1, coll, size=2.0, faces=base)
    paint(ob, "Detail", [rgb(50, 150, 250)] * len(ob.data.loops))
    ob.data.color_attributes.active_color_name = "Color"
    ob.data.color_attributes.render_color_index = ob.data.color_attributes.find("Color")
    make_stack(ob)
    solid = (51 / 255, 102 / 255, 204 / 255)
    add_effect('SOLID', color=solid, blend='MULTIPLY', strength=0.5)
    add_effect('LAYER', source="Detail", blend='SCREEN', strength=1.0)
    finish_object_mode(ob)
    bl = blends()
    a = np.array([c[:3] for c in base]) / 255
    det = np.array([50, 150, 250]) / 255
    s = np.array(solid)

    def show(x):
        return ", ".join(str(u8(r)) for r in x)
    both = bl["SCREEN"](bl["MULTIPLY"](a, s, 0.5), det, 1.0)
    only_layer = bl["SCREEN"](a, det, 1.0)
    swapped = bl["MULTIPLY"](bl["SCREEN"](a, det, 1.0), s, 0.5)
    add = bl["SCREEN"](bl["ADD"](a, s, 0.5), det, 1.0)
    detail_mix = bl["MIX"](bl["MULTIPLY"](a, s, 0.5), det, 0.25)
    return f"""Solid Color and Color Layer effects with blend modes. "Tiles": 4 faces, stored colours
{show(a)}; a second layer "Detail" (50, 150, 250) everywhere. Effects, top applied first: Solid Color
(51, 102, 204) Multiply 0.5, then Color Layer "Detail" Screen 1.0. {SHOWN}
1. Shown now: {show(both)}.
2. Eye of the Solid Color off: {show(only_layer)}. Both eyes off: the stored colours exactly, and the modifier's
   "Edit Mode" display switches off (nothing shown); one eye on again: it switches back on. Eyes on again.
3. Select the Solid Color row, down arrow (now Detail first, then the solid): {show(swapped)}. Up arrow back.
4. Solid Color's blend Multiply -> Add (row's drop-down): {show(add)}. Back to Multiply.
5. Detail row: blend Mix, strength 0.25: {show(detail_mix)}.
6. Detail's "Layer" field: its search lists Color and Detail. Base Layer:
   the same list. Set Base Layer to Detail: now Detail is what the effects are written over (the viewport shows
   the Color layer's stored colours, as it is not the base any more: a red line under Base Layer says 'Viewing
   "Color": effects not shown' with a "Show Base" button; click it and the viewport shows Detail with the effects). Set the base back to
   Color and click "Show Base" again. (In Edit Mode Blender does not undo a change of the active layer.) The gear in
   the Effects header holds Gradient Path Size and Gradient Stop Size (display only).
7. Each of steps 2-6 is one undo step (Ctrl+Z / Ctrl+Shift+Z), each layer picked in step 6 too (Blender records no
   step for a search field: the add-on records it 0.4 s after the pick)."""


def m2_e_order_eye_remove():
    coll = collection("Stack")
    ob = column("Block", (0, 0, 0), (2, 2, 2), coll, levels=2, color=rgb(200, 200, 200))
    paint(ob, "Spots", [rgb(255, 0, 0) if i % 3 == 0 else rgb(0, 0, 255) for i in range(len(ob.data.loops))])
    ob.data.color_attributes.active_color_name = "Color"
    ob.data.color_attributes.render_color_index = ob.data.color_attributes.find("Color")
    make_stack(ob)
    for p in ob.data.polygons:  # the top half: the Solid Color gets a mask made from this selection
        p.select = p.center.z > 1.0
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.context.tool_settings.mesh_select_mode = (False, False, True)
    add_effect('SOLID', color=(1.0, 0.8, 0.0), blend='MIX', strength=0.5)
    assert bpy.context.active_object.data.color_attributes.get("Mask") is not None
    bpy.ops.object.mode_set(mode='OBJECT')
    add_effect('GRADIENT')
    add_effect('LAYER', source="Spots", blend='MIX', strength=0.3)
    other = column("Other", (4, 0, 0), (6, 2, 2), collection("Plain"), levels=2, color=rgb(200, 200, 200))
    paint(other, "Spots", [rgb(255, 0, 0) if i % 3 == 0 else rgb(0, 0, 255) for i in range(len(other.data.loops))])
    other.data.color_attributes.active_color_name = "Color"
    other.data.color_attributes.render_color_index = other.data.color_attributes.find("Color")
    finish_object_mode(ob)
    return """Reorder, eye, rename, copy, remove. "Block" (grey) with three effects: Solid Color yellow Mix 0.5 on its
top half only (a mask "Mask" made from a selection of the top half), Gradient (Multiply, bottom black to top white),
Color Layer "Spots" Mix 0.3.
1. The rows are named "Solid Color", "Gradient" (the gradient object's name) and "Spots" (the layer's name).
   Double-click "Solid Color", type "Yellow", Enter: renamed. Double-click "Gradient", type "Ramp": the gradient
   object in the Outliner is "Ramp" too (one name). Select the Spots row, set its Layer field to "Color": the row is
   named "Color" now (it follows its layer); set it back to "Spots". Rename the row "Dots", set the Layer to
   "Color": the name stays "Dots". Double-click "Dots", delete the text, Enter: the row is named "Color" again (an
   empty name shows the default). Ctrl+Z back to the start of this step, one step per change.
2. Eye off on each row in turn: that effect alone disappears from the viewport; the row's blend and strength grey
   out. All three off: the stored grey exactly; modifier "Edit Mode" display off. Eyes on.
3. Move the Gradient row up and down: with the gradient first the yellow mix covers half of its darkening on the
   top half; with it last the bottom is black whatever comes before (Multiply by black).
4. Select the Solid Color row, "-": removed at once, no dialog. Ctrl+Z: back, same place, same settings.
5. Select the Gradient row, "-": removed at once with its tube (no dialog; the tube is gone from the Outliner too).
   Ctrl+Z: effect and tube back.
6. Delete the gradient object yourself: click the tube, X > Delete (or the Delete key). Nothing is active now: click
   Block. Its list shows the row as "(gradient deleted)" with an error icon, the box says "Its gradient object was
   deleted (Ctrl+Z brings it back)"; the other effects still work. Ctrl+Z: tube and row back as they were;
   Ctrl+Shift+Z: deleted again. "-" removes the dead row.
7. The check box in the Effects panel's header: off, Block shows its stored grey exactly (every effect at once, the
   list stays as it is, greyed out) and the modifier's "Edit Mode" display goes off; on, everything is back.
8. Copy Effects: click "Other" (collection "Plain", grey, the same "Spots" layer, no Effects): the panel offers
   "Create Effects on "Plain"" and beside it a copy button. Click the copy button: a dialog "From" (Stack) and "Mode"
   (Replace / Add); OK: Other gets the same three rows with the same settings, except that its Solid Color has an
   empty Mask field (a mask made from a selection is not copied): Other is yellowish all over, not on its top half
   only. Its gradient is a new tube in "Plain", on top of Block's (move it: only Other changes). Ctrl+Z: Other has no Effects again, the new
   tube is gone; Ctrl+Shift+Z. On Other's list, the copy button at the foot of the side column (above the trash), From
   Stack, Mode Add: six rows; Ctrl+Z. Mode Replace: three rows again (the old ones and their tube removed first).
   Click Block again for the next step.
9. The trash button at the foot of the list's side column > Blender asks "Remove Effects: the whole stack: its
   effects, gradient objects and mask layers made from selections"; Cancel (or moving the mouse away) changes nothing. Again,
   "Remove": Block shows its stored grey, its "VertX Effects" modifier is gone (Modifier tab), the tube is gone from the
   Outliner, the panel offers "Create Effects on "Stack"". Ctrl+Z: everything is back.
10. Every step above is exactly one Ctrl+Z (Object Mode)."""


def m2_f_masks():
    coll = collection("Masked")
    grey = rgb(170, 170, 170)
    left = plate("Left", 8, 8, coll, location=(-1.2, 0, 0), color=grey)
    right = plate("Right", 8, 8, coll, location=(1.2, 0, 0), color=grey)
    # Left's "Paint": a mask painted black / white in RGB (its left half, columns 0-3, white), alpha 255 everywhere:
    # the effect reads alpha, so the panel warns; Right has no such layer
    half = [rgb(255, 255, 255) if f % 8 < 4 else rgb(0, 0, 0) for f in range(64)]
    paint(left, "Paint", per_face(left, half))
    paint(left, "Stencil", [rgb(255, 255, 255)] * len(left.data.loops))  # white: a mask to paint in step 10
    left.data.color_attributes.active_color_name = "Color"
    left.data.color_attributes.render_color_index = left.data.color_attributes.find("Color")
    make_stack(left)
    finish(left, [right])
    n = 64 * 2
    white_half = sum(c[0] == 255 for c in half)
    return f"""Effect masks: made from the selection, or a layer picked by hand; the effect reads the mask layer's
alpha. "Left" and "Right": 8 x 8 grey grids (64 faces each), one stack, both in Edit Mode, face select mode, nothing
selected. Left has a second layer "Paint", a mask painted in black and white in its colours (its left half,
{white_half} faces, white), alpha 255 everywhere, and a third, "Stencil", all white; Right has neither. Faces are counted with the Statistics
overlay or by eye. Press Numpad 7 first (top view). Set the Set Color field (VertX tool panel) to red: a new Solid
Color takes that colour.
1. Select the two left columns of Left (16 faces). + > Solid Color: because something is selected, the effect is
   for the selection only (the status bar says 'For the selection only: mask layer "Mask" added'): only those 16
   faces turn red. The effect's box: a "Mask" field that names the new layer "Mask", and on the same row four buttons; their tooltips: Replace "Apply the effect to the selection only", Add
   "Add the selection to where the effect applies", Subtract "Clear the effect from the selection", Clear "Remove the
   mask: the effect applies everywhere". Object Data > Color Attributes: Left has "Mask" (white; the mask is in its
   alpha), neither the active nor the render layer; Right has none yet (none of its corners is on). Swatches still
   show grey only (they show stored colours).
2. Select the top row of Right (8 faces), press "Add" (the second button, a plus-selection icon): 24 red faces; Right
   now has a "Mask" layer too.
3. Select the leftmost column of Left (8 faces), "Subtract" (third button): 16 red faces (Left's 2nd column, Right's
   top row).
4. Select two faces in the middle of Left, "Replace" (first button): just those 2 red faces.
5. "Clear" (X): all {n} faces red, the Mask field empty; "Mask" is gone from both grids (the add-on made it for this
   effect).
6. Click the Mask field: its list offers Color, Paint and Stencil. Pick Paint: a red line under the field, "Mask painted in
   color, not alpha" (the effect reads alpha), with a "Convert to Alpha" button. All of Left is red (alpha 255 everywhere lets
   the effect through), Right grey (a mesh without the mask layer: the effect is off there).
7. "Convert to Alpha": Left's left half ({white_half} faces) red, its right half grey; the warning is gone (Paint is
   now white with the mask in its alpha). Ctrl+Z: the warning and the all-red Left are back; Ctrl+Shift+Z.
8. Select the two left columns of Right (16 faces), "Add": those 16 faces of Right turn red too (Right gets a "Paint"
   layer, white, with the mask in its alpha: the selection buttons write into whatever layer the mask is).
9. "Clear": no mask, all {n} faces red; Paint stays on both grids (picked by hand, it is yours).
10. A mask painted after it was picked: pick "Stencil" in the Mask field: no warning, Left all red (Stencil is white,
   alpha 255). Object Data > Color Attributes: click Stencil (the active layer now). Select Left's right half (its
   4 right columns, 32 faces), Set Color field black, Set Color: at once the red line "Mask painted in color, not
   alpha" and "Convert to Alpha" appear under the Mask field (Left still all red). "Convert to Alpha": Left's right
   half grey. Ctrl+Z: the warning is back; Ctrl+Z: Stencil white again and no warning. Click "Color" in Color
   Attributes (the active layer again).
11. A layer whose colours are in use: select two faces of Left, Set Color field blue, Set Color (two blue faces in
   the stored colours). Pick "Color" (the base) in the Mask field: the red line "Mask painted in color, not alpha"
   with "Its colors are in use: no Convert" below it, and no button (converting would turn the base white). Pick "Stencil" in the Mask field, then in Color Attributes double-click Stencil and rename it
   "Stencil 2": a red line 'No mesh has the layer "Stencil": the effect applies nowhere', both grids grey (the two
   blue faces aside). Ctrl+Z (the name back, the line gone), then "Clear": all {n} faces red again.
12. Set Color field to blue. Deselect all, + > Solid Color: nothing selected, so both grids turn blue (no mask).
   Remove it (red again).
13. Set Color field to green. Select a few faces, + > Solid Color: those faces turn green; "Clear" on its mask row:
   both grids turn green, and the layer made for it is gone from Color Attributes. Remove the effect.
14. Vertex mode (1), select one vertex in the middle of Left, + > Solid Color: only the 4 corners around that vertex
   get the colour (a soft blob, corners blend across their faces); its mask is a new layer "Mask". Double-click
   "Mask" in Color Attributes and rename it "Blob": the effect's Mask field still says "Mask" and the blob is gone
   (the effect looks for a layer named "Mask", as a Color Layer effect does for its layer); pick "Blob" in the field:
   back. Remove the effects one by one: "Blob" stays (picked by hand), Paint stays.
15. Tab out (Object Mode): + adds to the whole stack; the three selection
   buttons are greyed out (Clear is enabled while the effect has a mask); the Mask field still works.
16. Ctrl+Z through all of it: each add, mask change, layer picked, conversion and removal is one step (in Edit Mode
   and in Object Mode); after undoing an add, adding again works the same."""


def m2_g_copies():
    orig = collection("Original")
    pillar = column("Pillar", (0, 0, 0), (1, 1, 3), orig, levels=3)
    make_stack(pillar)
    g = add_effect('GRADIENT')
    g.gradient.vertx_gradient.stops[0].color = (0.55, 0.65, 0.9)  # light: the pillar is never near black
    g.gradient.vertx_gradient.stops[1].color = (1.0, 0.6, 0.6)
    finish_object_mode(pillar)
    return """Copies. Collection "Original": "Pillar" with a stack holding one gradient (light blue to light red), and
the gradient object.
1. Click the tube, Shift+D, move it aside (X 2), click: the Effects list (the copy is the active object) has two
   gradient rows, the copy right after the original with the same blend and strength, and the copy's row is the
   active one. Change the copy's top colour: only its own row and tube change. Both act on Pillar (move the copy's
   tube: Pillar's shading changes). Click the original tube: its row becomes the active one. Ctrl+Z back to before
   the Shift+D: the copy and its row go together; Ctrl+Shift+Z forward: they come back together.
2. Alt+D on the original tube (linked duplicate): a third row; its stops are its own too (change one); moving its
   points in Edit Mode moves the original's as well (they share the mesh: Blender's own linked-data behaviour).
3. Outliner: right click "Original" > Duplicate Collection: "Original.001" with "Pillar.001" and copies of the
   tubes, on top of the originals: right click "Original.001" > Select Objects, then in the viewport G X 4 moves
   them aside. Pillar.001's Effects panel shows its own stack, whose rows point at the tubes of Original.001 (click a
   row: its stops are the copy's). Change a stop there: Pillar does not change. Ctrl+Z back to before the
   duplicate: Original.001 is gone; Ctrl+Shift+Z forward: it is back with its own stack.
4. In the Outliner, expand "Original.001" and click its first Gradient object; in the viewport X > Delete:
   Pillar.001's row for it says "(gradient deleted)" (Pillar's rows are untouched); "-" removes the row. The same with
   the Outliner's Delete (right click the object > Delete): the same row.
5. Ctrl+Z back to the start: copies and rows go away together.
6. Click the original tube, Ctrl+C, Ctrl+V: the copy lands on top of it, in the active collection, the Scene
   Collection. A pasted gradient is in no stack: the Effects panel says "A pasted copy,
   in no stack" (no button: the Scene Collection has no Effects); Pillar's list is unchanged.
   Ctrl+Z. Click "Original" in the Outliner (now the active collection), click the tube, Ctrl+C, Ctrl+V: the same
   text, now with a button "Add This Gradient to the Effects of "Original"". Click it: a new row at the end
   (Multiply, 1.0). Ctrl+Z: the row goes (the copy stays); Ctrl+Z: the copy goes.
7. With "Original" still active, select Pillar and the tube, Ctrl+C, Ctrl+V: "Pillar.001" joins Original's stack
   (its list is Pillar's list), the pasted tube is in no stack as in 6; the copy of Original's stack the paste
   brought along is gone at once (Outliner > Blender File > Node Groups). The joining is an undo step of its own:
   Ctrl+Z once gives the paste with Pillar.001 on that copy ("VertX Original.001"), Ctrl+Z again removes the paste.
   Click "Scene Collection", paste again: "Pillar.001" lands there, where there is no stack, so it keeps that copy,
   with the pasted tube in it.
8. Select only Pillar.001, M > Original: a mesh moved into a collection does not join its Effects by itself; the
   panel shows "Apply the Effects of "Original" to This Mesh" above Pillar.001's list (still the copy's). Click it:
   its list is Pillar's. Ctrl+Z: on the copy again; Ctrl+Z: back in the Scene Collection; Ctrl+Z: the paste goes.
   (The "VertX sRGB" groups a paste copies stay: shared helpers; Blender does not save unused ones.)"""


def m2_h_tools():
    coll = collection("Painted")
    quads = [rgb(220, 40, 40), rgb(240, 200, 40), rgb(40, 180, 70), rgb(40, 60, 220)]
    ob = plate("Quadrants", 4, 4, coll, faces=[quads[(r // 2) * 2 + c // 2] for r in range(4) for c in range(4)])
    make_stack(ob)
    tint = (0.5, 0.5, 0.5)
    add_effect('SOLID', color=tint, blend='MIX', strength=0.5)
    finish(ob)
    bl = blends()
    shown = [u8(bl["MIX"](np.array(q[:3]) / 255, np.array(tint), 0.5)) for q in quads]
    green = u8(bl["MIX"](np.array([0, 1.0, 0]), np.array(tint), 0.5))
    return f"""M1's tools with an effect on. "Quadrants": 4 x 4 faces in 4 colours
({', '.join(str(q[:3]) for q in quads)}), 4 faces each; one Solid Color grey (128, 128, 128) Mix 0.5 shown. Edit Mode. The viewport shows the composite
({', '.join(map(str, shown))}); every VertX tool works on the stored colours.
1. Object Colors: 4 swatches, the stored colours above (not the greyed composite).
2. Click the red swatch's arrow: its 4 faces get selected.
3. Set Color (0, 255, 0) on them: stored green; the viewport shows {green} there; the red swatch is gone, a
   green one appears.
4. Drag the yellow swatch: the yellow quadrant follows live, still greyed by the effect. Ctrl+Z.
5. HSV Adjust Hue + on a selection: stored colours shift; the effect stays on top.
6. Eye off on the effect: the viewport shows exactly the stored colours, the swatches did not change."""


def m2_i_heavy():
    coll = collection("Heavy")
    xs = (np.arange(500) + 0.5) / 500 * 6 - 3  # face centres of the 500 x 500 plate, size 3
    cx, cy = np.meshgrid(xs, xs)  # row-major: face index = row * 500 + column
    faces = np.tile(np.array(rgb(200, 200, 200), np.uint8), (500 * 500, 1))
    for (x, y, r), c in zip(((-1.5, -1.5, 1.0), (1.5, -1.5, 1.0), (-1.5, 1.5, 1.0)),
                            (rgb(220, 50, 50), rgb(50, 180, 70), rgb(50, 90, 220))):
        faces[(np.hypot(cx - x, cy - y) < r).ravel()] = c
    ob = plate("Heavy Plate", 500, 500, coll, size=3.0, faces=faces)
    me = ob.data
    make_stack(ob)
    g = add_effect('GRADIENT')
    g.gradient.vertx_gradient.stops[0].color = (0.5, 0.5, 0.5)  # a lighter start: the plate does not open half dark
    add_effect('SOLID', color=(1.0, 0.9, 0.6), blend='MULTIPLY', strength=0.6)
    finish(ob)
    return f"""Edit Mode speed with effects on. "Heavy Plate": {len(me.loops):,} corners, a flat plate (the gradient
runs along X), plus a Solid Color Multiply. Edit Mode, nothing selected.
1. Select faces (box select, Ctrl+Numpad +), move a few (G), drag a swatch: judge the feel with two effects shown.
2. Modifier tab > "VertX Effects" modifier: turn "Edit Mode" display off (the square-with-vertices icon in its header): the viewport shows the
   stored colours; repeat step 1 and compare. Turn it back on. (The add-on switches it only when the first effect is
   shown or the last one hidden; your setting is kept in between.)
3. Select about a quarter of the plate, + > Solid Color: the mask is written in about half a
   second ({len(me.loops):,} corners; the first mask on a mesh writes every corner once). Ctrl+Z: back at once.
4. Mask Replace / Add / Subtract with other selections: each well under a second."""


# --- milestone 3: color layers ---------------------------------------------------------------------------------

M3_INTRO = ("The Color Layers panel is in the Properties editor, Object Data tab, directly above Effects (each file opens "
            "on that tab; Ctrl+click its header to collapse the other panels, or collapse Vertex Groups and Shape Keys, so "
            "that Color Layers and Effects are on screen). A row: the layer's name (double-click or "
            "Ctrl+click the active row's name to rename it), its channel tag, the view toggle (R, G, B and RGBA layers), "
            "the render toggle. Beside the list: Add (white, one click), Add Layer from Channels (folder icon), Remove, "
            "and the pencil that unlocks tag editing (the tag itself becomes a dropdown, the current tag checked). Below "
            "it: Bake Alpha, only on an old v3.5.3 \"<name>_alpha\" layer. The viewport shows the active layer as "
            "stored, all its channels (an R layer too: what its other channels hold stays visible), except as a grey: an "
            "A layer always (its alpha), RGBA (alpha) and R, G, B (that channel) with the view toggle on. What you see "
            "is what the tools work on: a layer shown as grey lists greys in the swatches, and Set Color, HSV Adjust and "
            "swatch edits write the colour's value (its brightest channel) into that channel alone; otherwise the tag "
            "says (R: the swatches show red alone and a colour writes its red; RGBA: RGB written, alpha kept). A view "
            "only changes what the viewport shows: read stored values in the Spreadsheet editor (Face Corner domain). "
            "Every change in the panel is one Ctrl+Z, in Edit Mode too.")


def tag_layer(ob, name, tag):
    """A channel tag set as the panel's menu does (the add-on's operator, on the active object)."""
    addon()
    select_only(ob)
    assert bpy.ops.vertx_artist.layer_tag(layer=name, tag=tag) == {'FINISHED'}


def m3_a_panel():
    faces = [rgb(200, 60, 40), rgb(60, 160, 80), rgb(40, 80, 200), rgb(230, 230, 230)]
    ob = grid("Tour", 4, 1, size=2.0)
    paint(ob, "Spare", [rgb(255, 255, 255)] * len(ob.data.loops))
    paint(ob, "Color", per_face(ob, faces))
    finish_object_mode(ob)
    mix = [(f[0], 128, 0) for f in faces]
    return f""""Tour": 4 faces, layer "Color" ({', '.join(str(f[:3]) for f in faces)}) active and rendered, and a
white "Spare". Object Mode.
1. Object Data tab: "Color Layers" sits right above "Effects". Rows: Spare, then Color, each "RGBA", an RGB-picture
   icon (the view toggle) and the camera (render; filled on Color). Beside the list: +, a folder icon, -, and the
   pencil. Nothing below the list (Extract Alpha is gone: the view toggle shows alpha).
2. +: a new layer "Color.001", white, active (the viewport turns white). F9 over the viewport (Edit > Adjust Last
   Operation; the Properties editor shows no redo panel): Color red: the layer turns red. Ctrl+Z: the layer is gone.
3. The folder icon ("Add Layer from Channels"): a dialog with Layer Name ("Color"), Channels (RGBA), and per
   channel a Color Layer and a Flat Value (v3.5.3's dialog without its Correction column: values are copied as
   displayed; the flat values start at 1.0, white). Channels RGB, R channel "Color", G channel None with Flat Value
   0.5, B channel None with Flat Value 0, OK: a layer
   "Color.001" (Blender makes the name unique) tagged RGB, faces {', '.join(map(str, mix))}. The A row is not offered
   (RGB has no alpha).
4. -: removes the active layer ("Color.001"); the row above it ("Color") becomes active.
5. Camera icon on "Spare": Spare becomes the render layer (its camera filled, Color's empty).
6. Pencil: a warning "Warning - editing layer channels may result in unwanted behavior." with "Don't show again"; OK:
   the pencil stays pressed and every row's tag becomes a dropdown, all the same width, "RGBA" not cut (click it: the
   nine tags, the current one checked; Esc). Pencil again: off, plain tags, no warning. Turn it on with "Don't show again" ticked: no warning any more (Preferences > Add-ons > VertX Artist,
   group "Color Layers": "Hide Edit Warning"; also in the VertX panel's gear).
7. Ctrl+Z back through steps 6-2: one step each."""


def m3_b_tags():
    cols = [rgb(200, 40, 40, a=40), rgb(40, 180, 60, a=110), rgb(30, 60, 220, a=180), rgb(240, 240, 240, a=250)]
    ob = grid("Tagged", 8, 2)
    paint(ob, "Paint", per_face(ob, [cols[c // 2] for r in range(2) for c in range(8)]))
    finish(ob)
    set_c = (51, 128, 230)
    lists = {"RGBA": [c[:3] for c in cols], "R": [(c[0], 0, 0) for c in cols], "G": [(0, c[1], 0) for c in cols],
             "A": [(c[3],) * 3 for c in cols], "R grey": [(c[0],) * 3 for c in cols]}
    alpha_up = [min(255, round((c[3] / 255 + 0.1) * 255)) for c in cols]
    return f""""Tagged": 8 x 2 faces, layer "Paint" in 4 colours, each with its own alpha, in columns of two:
{', '.join(f'{c[:3]} alpha {c[3]}' for c in cols)}. Edit Mode, face select, nothing selected. Unlock tag editing (pencil) first. The tag
decides what Adjust Object Colors lists and what Set Color, HSV Adjust and a swatch edit write. Check stored values
in the Spreadsheet (Face Corner, "Paint").
Swatches are listed in any order (the values are what counts).
1. RGBA (the default): 4 swatches {lists['RGBA']}.
2. Click the tag "RGBA" (a dropdown) > A: the swatches become 4 greys {lists['A']} (the alphas); the viewport shows
   the alpha as grey (an 'A' layer is always viewed while active). Select the leftmost two columns, Set Color field
   {set_c}, Set Color: those faces' alpha becomes {max(set_c)} (an 'A' layer takes a colour's brightest channel), RGB
   unchanged. Ctrl+Z.
3. Select all, HSV Adjust Value + 10 % (type 10 in Value, press +): alphas {[c[3] for c in cols]} become
   {alpha_up} (each may be one off), RGB unchanged. Ctrl+Z.
4. Tag R: swatches {lists['R']}; the viewport still shows Paint as stored, all channels (what G and B hold stays
   visible). Drag the first swatch's picker: only red changes (Spreadsheet: G, B and alpha stay). Ctrl+Z. Set Color
   {set_c} on a selection: red becomes {set_c[0]}, the rest stays (the faces show ({set_c[0]}, g, b)). Ctrl+Z.
5. R's view toggle (picture icon in its row): red as grey, faces {lists['R grey']}; the swatches list those greys.
   Select the leftmost two columns, Set Color {set_c}: they show grey {max(set_c)} (the colour's brightest channel goes
   into red), G, B and alpha unchanged. Ctrl+Z. Toggle off: as stored again, swatches {lists['R']}.
6. Tag G: swatches {lists['G']}. Tag RGB: as RGBA (alpha left alone by every tool).
7. Each tag change and each toggle is one Ctrl+Z (also in Edit Mode)."""


def m3_c_views():
    coll = collection("Viewed")
    alphas = [0, 85, 170, 255]
    ob = plate("Panel", 4, 1, coll, size=2.0, faces=[rgb(200, 80, 40, a=a) for a in alphas])
    paint(ob, "Alpha", per_face(ob, [rgb(0, 0, 0, a=a) for a in (255, 170, 85, 0)]))
    ob.data.color_attributes.active_color_name = "Color"
    ob.data.color_attributes.render_color_index = ob.data.color_attributes.find("Color")
    make_stack(ob)
    tag_layer(ob, "Alpha", 'A')
    finish_object_mode(ob)
    red_half = u8(blends()["MIX"](np.array([200, 80, 40]) / 255, np.array([1.0, 0, 0]), 0.5))
    set_a = [128, 128] + alphas[2:]
    return f""""Panel": 4 faces in collection "Viewed" (with Effects), layer "Color" (200, 80, 40) with alpha
{alphas} left to right, and "Alpha", an 'A' layer with alpha 255, 170, 85, 0. Object Mode, "Color" active.
1. Click the "Alpha" row: the viewport shows greys 255, 170, 85, 0 (its alpha; no toggle needed). Effects shows a red
   line 'Viewing "Alpha": effects not shown' with "Show Base" (M2: the active layer is not the stack's base; expected). Click "Color":
   orange again. Modifier tab: a modifier "VertX Channel View", last (pinned), render off (camera icon), viewport display off
   while nothing is viewed.
2. Color's view toggle (the picture icon in its row; tooltip "...show its alpha channel as grey..."): greys {alphas}.
   The Spreadsheet still shows (200, 80, 40) with those alphas: stored colours are untouched.
3. The tools follow the view. Tab into Edit Mode (the view stays on): the swatches list 4 greys {alphas}. Select the
   two left faces, Set Color field (128, 128, 128), Set Color: greys {set_a}; the Spreadsheet: those faces' alpha 128,
   RGB still (200, 80, 40). Set Color (40, 200, 90): alpha 200 (the brightest channel). Ctrl+Z twice, Tab out. With
   the toggle off Set Color writes RGB and keeps alpha, as before.
4. Effects: + > Solid Color, colour red, strength 0.5: nothing changes (the view is the last stage: alpha is shown).
   Toggle off: the effect shows ({red_half}). Toggle on again.
5. Unlock the tags, click Color's tag > R (a new tag switches the view off): as stored, the effect's result
   ({red_half}). The toggle: red as grey, {red_half[0]} on every face. Tag "RG" and "RGB": as stored, no toggle (only
   RGBA, R, G and B layers have a view).
6. Tab into Edit Mode, deselect all (Alt+A: the selection overlay tints the faces), click the "Alpha" row: greys as in
   step 1 in Edit Mode too; the swatches list them as greys.
7. Save, reopen: the file opens as you left it, Spreadsheet values unchanged. Export caveat (for the docs): an export
   that applies modifiers in viewport mode (OBJ "Apply Modifiers", glTF "Apply Modifiers") writes the viewed layer's
   RGB as the grey; render mode or no modifiers exports the stored colours. Ctrl+A (Apply) on "VertX Channel View"
   bakes the grey in, as on any modifier.
8. Ctrl+Z through: each toggle and tag change one step."""


def m3_d_rename():
    left, right = collection("Left"), collection("Right")
    obs = []
    for i, coll in enumerate((left, left, right)):
        ob = plate(("L1", "L2", "R1")[i], 4, 1, coll, location=(0, 3 * i, 0), color=rgb(150, 150, 150))
        paint(ob, "Dirt", per_face(ob, [rgb(90, 60, 30)] * 4))
        paint(ob, "Mask", per_face(ob, [rgb(255, 255, 255, a=a) for a in (255, 255, 0, 0)]))
        ob.data.color_attributes.active_color_name = "Color"
        ob.data.color_attributes.render_color_index = ob.data.color_attributes.find("Color")
        obs.append(ob)
    make_stack(obs[0])
    add_effect('LAYER', source="Dirt", mask="Mask")
    finish_object_mode(obs[0])
    return """Rename on one mesh. Collection "Left" (Effects: a Color Layer effect "Dirt", mask "Mask") holds L1 and L2;
collection "Right" (no Effects) holds R1. Each has layers Color (grey), Dirt (brown), Mask (left half on). L1 and L2
show brown on their left halves. Object Mode, L1 active.
1. Click the "Dirt" row of L1 (Effects shows a red 'Viewing "Dirt": effects not shown' line with "Show Base": M2,
   expected), double-click its name (or Ctrl+click), type "Grime", Enter: only L1's layer is "Grime". L2 keeps "Dirt"
   (select L2 to check), and so do the effect's row and its Layer field. Click L1's "Color" row: L1 shows no brown
   any more (the effect reads "Dirt", which L1 no longer has), L2 still does. One Ctrl+Z takes back the rename;
   Ctrl+Shift+Z.
2. On L1, "Color" -> "Base": the Effects panel's Base Layer stays "Color" and shows the red 'No layer "Color" on this
   mesh' warning (expected: L1 has left the base); select L2: no warning there. Rename L1's "Base" back to "Color".
3. Rename "Grime" to "Mask" (taken): it becomes "Mask.001" (Blender would otherwise replace the other layer).
4. Set a channel tag on L1's "Mask" (unlock the tags first), rename it: the tag keeps to the renamed layer.
5. Blender's own Color Attributes panel (above): select L2, rename "Dirt" there (Ctrl+click its name) to "Soot": only
   L2's layer changes (L1 and the effect keep their names); a tag set on the layer keeps to it. Without a tag the
   rename is one Ctrl+Z; with a tag, Blender records its own step for the rename first, so it takes two: the first
   undoes the tag's follow-up, the second the rename. Ctrl+Shift+Z as many times.
6. Each rename is one Ctrl+Z, in Edit Mode too (Tab, repeat step 1 on L2)."""


def m3_g_fold_old_alpha():
    greys = [255, 180, 90, 20]
    wear = [200, 100, 50, 0]
    ob = grid("Old", 4, 1, size=2.0)
    paint(ob, "Color", per_face(ob, [rgb(220, 120, 40)] * 4))
    paint(ob, "Color_alpha", per_face(ob, [rgb(g, g, g) for g in greys]))  # as v3.5.3's Extract Alpha wrote it
    paint(ob, "Spare", per_face(ob, [rgb(40, 40, 200)] * 4))
    paint(ob, "Wear", per_face(ob, [rgb(0, 0, 0, a=a) for a in wear]))
    ob.data.color_attributes.active_color_name = "Color"
    ob.data.color_attributes.render_color_index = ob.data.color_attributes.find("Color")
    tag_layer(ob, "Wear", 'A')
    ob.data.color_attributes.active_color_name = "Color"
    finish_object_mode(ob)
    return f"""Folding a v3.5.3 alpha layer. "Old": 4 faces, "Color" (220, 120, 40) with alpha 255; "Color_alpha" as
v3.5.3 left it: untagged (RGBA), its value as greys {greys} in RGB; "Spare" (40, 40, 200); "Wear", an 'A' layer with
alpha {wear}. Object Mode, "Color" active.
1. Click the "Color_alpha" row: it is "RGBA" and the viewport shows its greys as stored. Below the list: "Bake
   Alpha" (offered because "Color" exists).
2. "Bake Alpha": no dialog. "Color_alpha" is gone, "Color" is active, its alpha is {greys} (Spreadsheet, Face Corner),
   its RGB still (220, 120, 40). One Ctrl+Z brings "Color_alpha" back; Ctrl+Shift+Z.
3. Click "Wear" (shown as greys {wear}): no Bake Alpha (it is only for v3.5.3's layers: an alpha of your own is seen
   with the RGBA layer's view toggle, and Add Layer from Channels copies channels between layers).
4. Rename a layer "Spare_alpha" while "Spare" exists, tag nothing: Bake Alpha is offered on it too (the same rule);
   on a layer "Foo_alpha" with no "Foo" it is not."""


def m3_f_mask_channels():
    coll = collection("Masked")
    grey = rgb(170, 170, 170)
    ob = plate("Plate", 8, 2, coll, color=grey)
    stencil = [rgb(255, 255, 255) if f % 8 < 4 else rgb(0, 0, 0) for f in range(16)]
    paint(ob, "Stencil", per_face(ob, stencil))
    ob.data.color_attributes.active_color_name = "Color"
    ob.data.color_attributes.render_color_index = ob.data.color_attributes.find("Color")
    make_stack(ob)
    add_effect('SOLID', color=(1.0, 0.0, 0.0), mask="Stencil")
    finish(ob)
    return """The mask channel follows the mask layer's tag. "Plate": 8 x 2 grey faces; "Stencil" painted white on the left
half, black on the right, in its RGB (alpha 255 everywhere). One Solid Color (red) masked by "Stencil". Edit Mode, face
select, nothing selected. Unlock tag editing (pencil).
1. Stencil is RGBA: the effect reads its alpha (255 everywhere): the whole plate is red, and under the Mask field the red
   line "Mask painted in color, not alpha" with "Convert to Alpha".
2. Tag Stencil "R": the effect reads its red: only the left half is red, the warning is gone. "RGB" does the same.
3. Select the two right-most columns (4 faces), press "Add" on the mask row: they turn red too; the Spreadsheet shows
   Stencil's red 255 there, alpha untouched (the buttons write the channel the effect reads).
4. Tag "G" / "B": the same with green / blue (Stencil's green and blue are still black on the right). Tag "A": all red
   (alpha 255), no warning (an 'A' layer holds its mask in alpha by definition). Tag "RGBA": the warning is back.
5. Each tag change is one Ctrl+Z; the plate follows."""


def m3_h_two_channels():
    cols = [rgb(200, 40, 60, a=30), rgb(90, 180, 20, a=120), rgb(30, 70, 220, a=200), rgb(250, 250, 250, a=255)]
    ob = grid("Duo", 4, 1, size=2.0)
    paint(ob, "Paint", per_face(ob, cols))
    finish(ob)
    set_c = (10, 200, 77)
    two = {t: [tuple(c[i] if "RGB"[i] in t else 0 for i in range(3)) for c in cols] for t in ("RG", "RB", "GB")}
    return f"""A two-channel tag. "Duo": 4 faces, layer "Paint" {', '.join(f'{c[:3]} alpha {c[3]}' for c in cols)}.
Edit Mode, face select, nothing selected. Unlock tag editing (pencil).
1. Click the tag "RGBA" > RG: the viewport still shows Paint as stored; the row has no view toggle; the swatches list
   {two['RG']} (red and green only).
2. Select the two left faces, Set Color {set_c}: the Spreadsheet: red {set_c[0]}, green {set_c[1]}, blue and alpha as
   before ({cols[0][2]}, {cols[1][2]}; {cols[0][3]}, {cols[1][3]}); the faces show ({set_c[0]}, {set_c[1]}, their blue). Ctrl+Z.
3. Drag a swatch's picker: its faces change red and green only (blue stays in the Spreadsheet). Ctrl+Z.
4. Tag RB: swatches {two['RB']}; tag GB: swatches {two['GB']}. Tag RGBA: the view toggle is back.
5. Each tag change is one Ctrl+Z."""


# --- milestone 4: tools and modes ------------------------------------------------------------------------------

M4_INTRO = ("Effect Target is the drop-down in an effect's row of the Effects list, left of its blend mode: "
            "RGB (default), R, G, B, RG, RB, GB or Alpha; the effect is blended as before and only the target's "
            "channels of the result are kept. An Alpha result is seen through the base layer's view toggle (the picture "
            "icon in its Color Layers row). In Object Mode the VertX panel (left tool region) acts on the selected "
            "meshes as wholes: swatches, Set Color and HSV Adjust change every corner of every selected mesh; there is "
            "no Active Color row and no select button on the swatches. Files a, b, c open on the Properties editor's "
            "Object Data tab: collapse Vertex Groups and Shape Keys (or Ctrl+click the Effects header) so that Color "
            "Layers and Effects are on screen. A red warning line is cut off in the narrow Properties editor: drag its "
            "left edge to widen it.")
SHOWN4 = """Shown colours and alpha (what the viewport shows, after the effects) can be read in the Python Console, in
Object Mode: `ev = C.object.evaluated_get(C.evaluated_depsgraph_get()).data; print([tuple(round(c * 255) for c in
ev.color_attributes["Color"].data[p.loop_start].color_srgb) for p in ev.polygons])` (first corner of each face, RGBA).
Numbers below may be off by one (byte rounding)."""


def hexs(c):
    return "%02X%02X%02X" % tuple(c[:3])


def target_of(base, content, target):
    """The colour target rule written out: the target's channels from `content`, the others from `base` (bytes)."""
    return tuple(content[k] if "RGB"[k] in target else base[k] for k in range(3))


def m4_a_target_channels():
    coll = collection("Board")
    base = [rgb(220, 40, 40), rgb(40, 180, 70), rgb(40, 60, 220), rgb(240, 240, 240)]
    ob = plate("Board", 4, 1, coll, size=2.0, faces=base)
    make_stack(ob)
    add_effect('SOLID', color=(0.0, 0.0, 0.0), blend='MIX', strength=1.0)
    finish_object_mode(ob)
    rows = []
    for t in ("RGB", "R", "G", "B", "RG", "RB", "GB"):
        rows.append(f"| {t} | " + " | ".join(str(target_of(b, (0, 0, 0), t)) for b in base) + " |")
    half = [u8(blends()["MIX"](np.array(b[:3]) / 255, np.zeros(3), 0.5)) for b in base]
    r_half = [target_of(b, h, "R") for b, h in zip(base, half)]
    return f"""Effect Target on the colour channels. "Board": 4 faces, stored {', '.join(str(b[:3]) for b in base)}
(red, green, blue, white). One Solid Color, black, Mix, strength 1, Target RGB: the board shows black. Object Mode.
{SHOWN4}
1. The Solid Color row has the Target drop-down (RGB) left of the blend mode. Open it: RGB, R, G, B, RG, RB,
   GB, Alpha (no RGBA).
2. Set each target in turn; the faces show (only the target's channels take the black, the others and
   the alpha stay as stored):

| Target | Red face | Green face | Blue face | White face |
|---|---|---|---|---|
{chr(10).join(rows)}

   So with R the white face turns cyan, with G magenta, with B yellow; RG leaves blue, RB green, GB red.
3. Target R, strength 0.5 (the number field in the effect's row): {', '.join(map(str, r_half))} (red halfway to
   black, green and blue as stored). Strength back to 1.
4. Target RGB again: all black. No warning line in the settings box at any point (the base "Color" is RGBA).
5. Ctrl+Z back through the steps: each target change and the strength changes are one step each; Ctrl+Shift+Z
   forward."""


def m4_b_alpha_gradient():
    coll = collection("Faded")
    col = column("Column", (0, 0, 0), (1, 1, 4), coll, levels=4, color=rgb(200, 80, 40))
    make_stack(col)
    g = add_effect('GRADIENT', blend='MIX')
    lo, hi = 64, 192
    g.gradient.vertx_gradient.stops[0].color = (lo / 255,) * 3
    g.gradient.vertx_gradient.stops[1].color = (hi / 255,) * 3
    finish_object_mode(col)
    alpha = [u8((lo + (hi - lo) * z / 4) / 255) for z in range(5)]
    half = [u8(blends()["MIX"](1.0, a / 255, 0.5)) for a in alpha]
    return f"""Effect Target Alpha with a gradient: the replacement of v3.5.3's Alpha Gradient. "Column" (orange
(200, 80, 40), alpha 255; 4 rings, heights 0..4) with one gradient, grey {lo} at the bottom to grey {hi} at the top,
Mix, strength 1. Object Mode, Target RGB: the column shows the gradient's greys ({', '.join(map(str, alpha))} at
heights 0..4). {SHOWN4}
1. Click the gradient's row, Target > Alpha: the column shows its stored orange again (only its alpha changes now).
   No warning line (the base "Color" is RGBA).
2. Color Layers: Color's view toggle (the picture icon in its row): the column shows its alpha as grey: {alpha[0]}
   at the bottom (the bottom face all {alpha[0]}), {alpha[-1]} at the top (the top face all {alpha[-1]}); heights
   0..4: {', '.join(map(str, alpha))}. The Spreadsheet (Face Corner, "Color") still shows alpha 255 everywhere: stored
   values are untouched.
3. Strength 0.5: alpha halfway between 255 and the gradient: heights 0..4 {', '.join(map(str, half))}. Back to 1.
4. A mask on it: click the column, Tab (Edit Mode; the view stays on), face select (3), select the 4 side faces of
   the lowest ring (between heights 0 and 1), press "Replace" on the effect's Mask row (first button): only those 4
   faces keep the gradient's alpha ({alpha[0]} at their bottom edge to {alpha[1]} at their top edge); every other face
   is white (255: the stored alpha); Alt+A to see them without the selection tint (the gradient's tube stands in
   front of the column). Ctrl+Z (twice after Alt+A): the mask is gone, the whole column graded again. Tab out.
5. View toggle off: orange as stored. Ctrl+Z back through the steps: one step each."""


def m4_c_alpha_from_layer():
    coll = collection("Sourced")
    src = [rgb(r, 30, 90, a=a) for r, a in zip((40, 100, 160, 220), (250, 180, 110, 40))]
    ob = plate("Plate", 4, 1, coll, size=2.0, color=rgb(200, 80, 40))
    paint(ob, "Src", per_face(ob, src))
    ob.data.color_attributes.active_color_name = "Color"
    ob.data.color_attributes.render_color_index = ob.data.color_attributes.find("Color")
    make_stack(ob)
    add_effect('LAYER', source="Src", blend='MIX', strength=1.0, target='ALPHA')
    finish_object_mode(ob)
    alphas, reds = [s[3] for s in src], [s[0] for s in src]
    return f"""Target Alpha from a Color Layer effect: the source is read by its tag (as masks are). "Plate": 4 faces,
"Color" orange (200, 80, 40) alpha 255 (the base, active); "Src": {', '.join(f'{s[:3]} alpha {s[3]}' for s in src)}.
One Color Layer effect "Src", Mix 1, Target Alpha. Object Mode. The plate shows orange (the alpha is not seen yet).
{SHOWN4}
1. Color Layers: Color's view toggle (picture icon): greys {', '.join(map(str, alphas))} (Src is RGBA: its alpha).
2. Unlock tag editing (pencil). Src's tag > A: the same greys {', '.join(map(str, alphas))} (an 'A' layer: its alpha).
3. Src's tag > R: greys {', '.join(map(str, reds))} (its red).
4. Src's tag > RGBA: the alphas again.
5. Color's tag > RGB: the view toggle goes (an RGB layer has none), the plate is orange, the effect's
   Target turns red and its settings box shows 'Base is "RGB": Alpha not used'. Target > RGB: both go; the plate shows Src's
   colours ({', '.join(str(s[:3]) for s in src)}).
6. Color's tag > A: the plate shows Color's alpha as grey (255 everywhere: an 'A' layer is always viewed), and the
   red line 'Base is "A": RGB not used'. Target > Alpha: the line goes, greys
   {', '.join(map(str, alphas))}. Color's tag > RGBA (the view toggle is off again: orange).
7. Ctrl+Z back through the steps: each tag change, toggle and target change is one step."""


def adjust_hsv(c, dh=0.0, ds=0.0, dv=0.0):
    """HSV Adjust on one colour as v3.5.3 does it (float32 bytes, float32 x 255 + 0.5 truncated)."""
    f = np.array(c[:3], np.float32) * np.float32(1 / 255)
    h, s, v = colorsys.rgb_to_hsv(*f.tolist())
    out = colorsys.hsv_to_rgb((h + dh) % 1.0, min(1.0, max(0.0, s + ds)), min(1.0, max(0.0, v + dv)))
    return tuple(int(x) for x in (np.clip(np.array(out, np.float32), 0, 1) * np.float32(255) + np.float32(0.5))
                 .astype(np.uint8))


def m4_d_object_mode():
    red, white, blue = rgb(220, 40, 40), rgb(240, 240, 240), rgb(40, 60, 220)
    a = grid("A", 2, 2, location=(0, 0, 0))
    paint(a, "Color", per_face(a, [red, white, white, red]))
    b = grid("B", 2, 2, location=(2.5, 0, 0))
    paint(b, "Color", per_face(b, [blue, white, white, blue]))
    twin = bpy.data.objects.new("B Twin", b.data)
    twin.location = (5, 0, 0)
    bpy.context.scene.collection.objects.link(twin)
    c = grid("C", 2, 2, location=(0, -2.5, 0))
    paint(c, "Color", per_face(c, [red, white, white, red]))
    tagged = [rgb(200, 40, 60), rgb(90, 180, 20), rgb(30, 70, 220), rgb(250, 250, 250)]
    t = grid("Tagged", 2, 2, location=(2.5, -2.5, 0))
    paint(t, "Color", per_face(t, tagged))
    tag_layer(t, "Color", 'R')
    finish_object_mode(a, [b, twin])
    orange = (255, 160, 0)
    hue = [adjust_hsv(x, 60 / 360) for x in (red, blue)]
    set_c = (51, 128, 230)
    return f"""Object Mode colour editing. Five 2 x 2 plates, all on a layer "Color": A (red / white), B (blue /
white), B Twin (shares B's mesh), C (red / white, like A) and Tagged (its "Color" tagged R; faces
{', '.join(str(x[:3]) for x in tagged)}). Object Mode; A, B and B Twin selected, A active; C and Tagged not
selected. The VertX panel is in the left tool region.
1. The panel: Set Color, HSV Adjust and Object Colors with 3 swatches: {red[:3]}, {white[:3]}, {blue[:3]} (the selected
   meshes; B's mesh once). No Active Color row, no select (arrow) buttons left of the swatches. Hover the Set Color
   check mark: the tooltip says it acts on "the whole of every selected object".
2. Drag the red swatch's picker: A's red faces follow live; C's red faces do not (not selected). Close the picker
   (click the viewport), Ctrl+Z once: A red again; Ctrl+Shift+Z: the dragged colour again; Ctrl+Z.
3. Set the Set Color field to {orange} (hex {hexs(orange)}), press the check mark: every face of A, B and B Twin turns
   orange (B Twin: the same mesh as B); C and Tagged unchanged. Swatches: one, orange. Ctrl+Z.
4. HSV Adjust: type 60 in Hue, press its +: red becomes {hue[0]}, blue {hue[1]} (shifted once, B's mesh is not
   shifted twice), white stays. Ctrl+Z (one step per click). Hue back to 1.
5. Click an empty spot of the viewport (nothing selected): the panel shows only the Set Color row, its check mark
   greyed out; no HSV Adjust, no swatches.
6. Click Tagged (selected alone): the swatches list its red alone: {', '.join(str((x[0], 0, 0)) for x in tagged)}.
   Set Color {set_c} (hex {hexs(set_c)}): every face's red becomes {set_c[0]}, green and blue stay (the faces show
   {', '.join(str((set_c[0], *x[1:3])) for x in tagged)}). Ctrl+Z.
7. Properties > Object Data > Color Layers: Color's view toggle (R as grey): the faces show greys
   {', '.join(str(x[0]) for x in tagged)} and the swatches list those greys. Set Color {set_c}: every face shows grey
   {max(set_c)} (the colour's brightest channel goes into red; Spreadsheet: G, B unchanged). Ctrl+Z. Toggle off.
8. Back in Edit Mode on any of them (Tab), the panel is as before (Active Color row, select buttons)."""


def m4_e_object_mode_effects():
    coll = collection("Stacked")
    alphas = (255, 170, 85, 0)
    base = [rgb(200, 80, 40, a=alphas[0]), rgb(60, 160, 80, a=alphas[1]), rgb(40, 80, 200, a=alphas[2]),
            rgb(230, 230, 230, a=alphas[3])]
    ob = plate("Plate", 4, 1, coll, size=2.0, faces=base)
    nb = plate("Neighbour", 4, 1, coll, size=2.0, location=(0, -1.5, 0), color=rgb(150, 150, 150))
    make_stack(ob)
    tint = (1.0, 1.0, 1.0)
    add_effect('SOLID', color=tint, blend='MIX', strength=0.6)
    finish_object_mode(ob)
    mix = blends()["MIX"]
    shown = [u8(mix(np.array(b[:3]) / 255, np.array(tint), 0.6)) for b in base]
    black = u8(mix(np.zeros(3), np.array(tint), 0.6))
    nb_shown = u8(mix(np.full(3, 150 / 255), np.array(tint), 0.6))
    set_c = (40, 200, 90)
    up = [adjust_hsv((a, a, a), dv=0.1)[0] for a in alphas]
    return f"""Object Mode with an effect stack and with the Channel View modifier. Collection "Stacked": "Plate"
(4 faces, stored {', '.join(f'{b[:3]} alpha {b[3]}' for b in base)}) and "Neighbour" (grey (150, 150, 150)), one
Solid Color white Mix 0.6 over both. Object Mode, Plate selected and active. The viewport shows the composite: Plate
{', '.join(map(str, shown))}, Neighbour {nb_shown}. {SHOWN4}
1. The VertX panel lists Plate's stored colours (4 swatches {', '.join(str(b[:3]) for b in base)}), not the
   composite.
2. Drag the orange swatch's picker: Plate's first face follows live, still lightened by the effect. Close the picker,
   Ctrl+Z once: back; Ctrl+Shift+Z, Ctrl+Z.
3. Set Color (0, 0, 0) (hex 000000): Plate is stored black everywhere and shows {black}; the swatches become one
   black; Neighbour unchanged. Ctrl+Z.
4. Properties > Object Data > Color Layers: Color's view toggle: Plate shows its alpha as grey {', '.join(map(str, alphas))}
   (the Modifier tab now lists "VertX Channel View" after "VertX Effects"); the swatches list those 4 greys.
5. Set Color {set_c} (hex {hexs(set_c)}): every face of Plate shows grey {max(set_c)} (alpha {max(set_c)}, the colour's
   brightest channel; the Spreadsheet: RGB unchanged). Ctrl+Z.
6. Open the grey {alphas[2]} swatch's picker and drag its value bar (the vertical bar right of the wheel; the wheel
   itself changes hue and saturation, which a grey's channel does not hold): that face's grey follows live. Close,
   Ctrl+Z once.
7. HSV Adjust: type 10 in Value, press its +: greys {', '.join(map(str, up))}. Ctrl+Z. Value back to 1.
8. Toggle off: the composite again, the stored colours as at the start."""


def m4_f_gradient_set_color():
    coll = collection("Graded")
    col = column("Column", (0, 0, 0), (1, 1, 4), coll, levels=4)
    make_stack(col)
    g = add_effect('GRADIENT')  # black to white, Multiply over white: the column shows the gradient itself
    gob = g.gradient
    select_only(gob)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.mesh.subdivide(number_cuts=1)  # a middle point (a pinned stop at first) ...
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.ops.object.mode_set(mode='EDIT')
    with bpy.context.temp_override(vx_gradient=gob):
        assert bpy.ops.vertx_artist.stop_remove(index=1) == {'FINISHED'}  # ... made a shape point
        assert bpy.ops.vertx_artist.stop_add(index=0) == {'FINISHED'}  # a percent stop, 50 %, grey
    kinds = [s.kind for s in gob.vertx_gradient.stops]
    assert len(kinds) == 3, kinds
    bpy.context.tool_settings.mesh_select_mode = (True, False, False)
    bpy.ops.mesh.select_all(action='DESELECT')
    orange = (255, 160, 0)
    mid = (128, 128, 128)

    def at(z, start, end):  # the column's colour at height z: `start`, the percent stop at height 2, `end`
        a, b, t = (start, mid, z / 2) if z <= 2 else (mid, end, (z - 2) / 2)
        return u8((np.array(a) + (np.array(b) - a) * t) / 255)
    before = [at(z, (0, 0, 0), (255, 255, 255)) for z in range(5)]
    after = [at(z, (0, 0, 0), orange) for z in range(5)]
    both = [at(z, orange, orange) for z in range(5)]
    return f"""Set Color on gradient stops. "Column" (white, 4 rings, heights 0..4) with one gradient, Multiply (so the
column shows the gradient itself): Start black, a 50 % stop grey (128, 128, 128), End white, on a path of three points
(the middle one a shape point, no stop; the 50 % stop's bulge on the tube sits at the same height). The file opens in Edit Mode on the gradient's path (vertex select, nothing
selected); its stop list is in Properties > Object Data > Effects. Heights 0..4 show {', '.join(map(str, before))}
(the column's colours may be off by one: byte rounding).
1. The VertX panel shows the Set Color row alone (no HSV Adjust, no swatches). Hover the check mark: "Apply the color
   to the pinned stops at the selected points of the gradient's path".
2. Set the Set Color field to {orange} (hex {hexs(orange)}). Nothing selected, press the check mark: the status bar
   says "No pinned stop selected"; nothing changes.
3. Select the middle point (a shape point) alone, check mark: "No pinned stop selected" again.
4. Select the top point (End) alone, check mark: End becomes orange in the stop list, the tube's top and the column's
   top turn orange: heights 0..4 {', '.join(map(str, after))}; the 50 % stop keeps its grey. Ctrl+Z once: End white
   again, the column as before; Ctrl+Shift+Z: orange again; Ctrl+Z.
5. Select all (A), check mark: Start and End orange (the 50 % stop and the shape point untouched): heights 0..4
   {', '.join(map(str, both))}. Ctrl+Z.
6. Select the top point, check mark, Tab out: the column keeps its orange top and the stop list its orange End."""


# --- milestone 5: palettes -------------------------------------------------------------------------------------

M5_INTRO = ("Color Palettes sit in the VertX panel below Set Color (in Edit Mode and Object Mode): one box per palette "
            "(its name, its colours, Import / Export / Remove and the move arrows), then Import Palette and Create "
            "Palette. Palettes are stored in the .blend file (Blender's Palette data-blocks, listed under Palettes in the "
            "Outliner's Blender File view) and shared by every scene of the file. The gear in the panel's title row "
            "holds Color Grid Columns (1: a list with names and + / - / arrows; more: a grid of swatches) and Palette "
            "Columns (boxes side by side). Each colour's check mark does what Set Color's does with that colour. Every "
            "change is one Ctrl+Z, in Edit Mode too. Palette files to import are in `tests/fixtures/` "
            "(palette_sample.ccb, .gpl, .colors).")
WARM = [("Red", rgb(220, 40, 40)), ("Orange", rgb(240, 150, 30)), ("Yellow", rgb(245, 220, 40))]
COOL = [("Teal", rgb(40, 190, 200)), ("Blue", rgb(50, 80, 220)), ("Violet", rgb(150, 60, 200))]


def listed(colours):
    return ", ".join(f"{n} {c[:3]}" for n, c in colours)


def palette(name, colours):
    m = addon().mod("palettes.model")
    p = m.new(name)
    m.fill(p, [(n, tuple(x / 255 for x in c[:3])) for n, c in colours])
    return p


def m5_a_list_and_grid():
    grey = rgb(128, 128, 128)
    ob = grid("Board", 6, 2, size=2.0)
    paint(ob, "Color", [grey] * len(ob.data.loops))
    palette("Warm", WARM)
    palette("Cool", COOL)
    finish(ob)
    return f"""The palette block in list and grid display, its buttons, and the check mark in Edit Mode. "Board": 6 x 2
faces, grey {grey[:3]}. Edit Mode, face select, nothing selected. Two palettes: "Warm" ({listed(WARM)}) and
"Cool" ({listed(COOL)}).
1. Below Set Color: the box "Warm" (its name with a palette icon, a list of its 3 colours: name, colour, check
   mark; + and - and up / down arrows right of the list; Import, Export, Remove and up / down arrows below it), the box
   "Cool" the same, then Import Palette and Create Palette. Warm's up arrow and Cool's down arrow are greyed out.
2. Select the 6 faces of the top row. Click Orange's check mark: they turn {WARM[1][1][:3]}. Click Teal's:
   {COOL[0][1][:3]}.
   Ctrl+Z twice: grey again (one step each). The redo panel (bottom left) after a check mark has no settings.
3. Double-click the name "Warm": a small rename field opens. Type "Sunset", Enter: the box is "Sunset". Ctrl+Z: "Warm";
   Ctrl+Shift+Z: "Sunset"; Ctrl+Z.
4. In Warm's list click Orange (its row turns blue), press +: a white "Color" appears below Orange, active. Double-click
   its name, type "Gold", Enter; click its colour, set {(255, 200, 0)} (hex FFC800). Down arrow: Gold moves below
   Yellow. - : Gold is gone. Ctrl+Z through these: each is one step (remove, move, colour, name, add).
5. Gear > Color Grid Columns 3: each palette shows its colours as a grid of swatches with a check mark each, no names,
   no + / - / arrows. Check marks work as before (select faces, click). Palette Columns 2: the two boxes side by side.
   Set both back to 1.
6. Cool's up arrow: Cool is first, Warm second (arrows greyed accordingly). Ctrl+Z: back.
7. Cool's Remove: the box is gone. Ctrl+Z: back, with its colours.
8. Create Palette: an empty "New Palette" at the bottom; its Export button is greyed out (no colours). Ctrl+Z.
9. Deselect all (Alt+A): the check marks stay usable (they report "Nothing selected" in the status bar, as Set
   Color does)."""


def m5_b_object_mode():
    grey, white = rgb(128, 128, 128), rgb(240, 240, 240)
    a = grid("A", 2, 2, location=(0, 0, 0))
    paint(a, "Color", per_face(a, [grey, white, white, grey]))
    b = grid("B", 2, 2, location=(2.5, 0, 0))
    paint(b, "Color", per_face(b, [grey, white, white, grey]))
    c = grid("C", 2, 2, location=(5, 0, 0))
    paint(c, "Color", per_face(c, [grey, white, white, grey]))
    palette("Cool", COOL)
    finish_object_mode(a, [b])
    return f"""The check mark in Object Mode: the whole of every selected mesh. Plates A, B, C (grey {grey[:3]} / white
{white[:3]}, layer "Color"). Object Mode; A and B selected (A active), C not. Palette "Cool" ({listed(COOL)}).
1. The palette block shows in Object Mode as in Edit Mode. Hover a check mark: the tooltip says it applies the color
   to "the whole of every selected object".
2. Blue's check mark: every face of A and B turns {COOL[1][1][:3]}; C unchanged. Ctrl+Z: back (one step).
3. Click an empty spot of the viewport (nothing selected): the palettes are still shown, every check mark greyed out.
4. Click C, Violet's check mark: C turns {COOL[2][1][:3]}. Ctrl+Z."""


def m5_c_gradient_stops():
    coll = collection("Graded")
    col = column("Column", (0, 0, 0), (1, 1, 4), coll, levels=4)
    make_stack(col)
    g = add_effect('GRADIENT')  # black to white, Multiply over white: the column shows the gradient itself
    gob = g.gradient
    palette("Warm", WARM)
    select_only(gob)
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.context.tool_settings.mesh_select_mode = (True, False, False)
    bpy.ops.mesh.select_all(action='DESELECT')
    orange = WARM[1][1][:3]
    return f"""The check mark on gradient stops. "Column" (white, heights 0..4) with one gradient, Multiply: black at
the bottom (Start), white at the top (End). The file opens in Edit Mode on the gradient's path (vertex select, nothing
selected); its stop list is in Properties > Object Data > Effects. Palette "Warm" ({listed(WARM)}).
1. The palettes show; the check marks are usable (Set Color's is too: it colours selected pinned stops).
2. Nothing selected, Orange's check mark: the status bar says "No pinned stop selected"; nothing changes.
3. Select the top point (End) alone, Orange's check mark: End becomes {orange} in the stop list, the tube's top and
   the column's top turn orange. Ctrl+Z once: white again; Ctrl+Shift+Z: orange; Ctrl+Z.
4. Select all (A), Red's check mark: Start and End both {WARM[0][1][:3]}. Ctrl+Z."""


def fixture_colours(ext):
    """The colours of tests/fixtures/palette_sample.<ext> as (name, bytes), read here without the add-on."""
    import re
    path = os.path.join(os.path.dirname(os.path.dirname(HERE)), "tests", "fixtures", "palette_sample." + ext)
    if ext == "ccb":
        lines = [l.split(None, 4) for l in open(path, encoding="utf-16").read().splitlines()[25:] if l.strip()]
        return [(l[4] if len(l) > 4 else "", tuple(byte(x) for x in l[:3])) for l in lines]
    if ext == "gpl":
        out = []
        for l in open(path, encoding="utf-8"):
            if l.strip() and l.strip()[0].isdigit():
                parts = l.split(None, 3)
                out.append((parts[3].strip() if len(parts) > 3 else "", tuple(int(x) for x in parts[:3])))
        return out
    text = open(path, encoding="utf-8").read()
    return [(n.strip(), tuple(byte(x) for x in (r, g, b))) for n, r, g, b in
            re.findall(r"- m_Name: ?(.*)\n\s*m_Color: \{r: ([^,]+), g: ([^,]+), b: ([^,]+),", text)[9:]]


def byte(x):
    """Blender's byte of a 0-1 value (float32, x * 255 + 0.5 truncated: 0.7 -> 179)."""
    return int(np.float32(x) * np.float32(255) + np.float32(0.5))


def described(colours):
    return "; ".join(f'"{n}" {c}' if n else f"(no name) {c}" for n, c in colours)


def m5_d_files():
    grey = rgb(128, 128, 128)
    ob = grid("Board", 4, 1, size=2.0)
    paint(ob, "Color", [grey] * len(ob.data.loops))
    mine = [("Light grey", rgb(179, 179, 179)), ("Sky blue", rgb(51, 102, 153)), ("", rgb(255, 0, 128))]
    palette("Export Me", mine)
    os.makedirs(os.path.join(HERE, "m5"), exist_ok=True)
    with open(os.path.join(HERE, "m5", "broken.gpl"), "w") as f:
        f.write("GIMP Palette\nName: Broken\n12 x 3 not a colour\n")
    finish(ob)
    return f"""Palette files. One palette "Export Me": {described([(n, c[:3]) for n, c in mine])}.
Files to import: `tests/fixtures/palette_sample.ccb`, `.gpl`, `.colors`, and
`tests/manual/m5/broken.gpl`.
1. Import Palette, pick palette_sample.ccb: a palette "palette sample" at the bottom with
   {described(fixture_colours("ccb"))} (names with spaces kept, an empty name allowed).
2. Import Palette, palette_sample.gpl: "palette sample.001" with {described(fixture_colours("gpl"))}.
3. Import Palette, palette_sample.colors (a Unity colour preset library): "palette sample.002" with
   {described(fixture_colours("colors"))} (non-ASCII letters kept). The file's first nine presets ("Sample 1" ..
   "Sample 9") are skipped, as v3.5.3 did (verification samples): a .colors file with 9 presets or fewer imports as an
   empty palette.
4. Import Palette, broken.gpl: an error in the status bar ("Cannot read broken.gpl: ..."), no new palette.
5. Export Me > Export > Export as .gpl: the file browser offers "Export Me.gpl" beside this file; go to a folder
   outside the repo (e.g. /tmp) and type another name, e.g. "mine" (the name you type stays; .gpl is added). Export.
   Open the file in a text editor: "GIMP Palette", "Name: Export Me", "Columns: 0", then "179 179 179 Light grey",
   "51 102 153 Sky blue", "255 0 128 " (the last name is empty).
6. Export Me > Export > Export as .ccb, save (outside the repo). Import Palette with that file: the same 3 colours
   and names.
7. The Import button inside the "Export Me" box, pick palette_sample.colors: that box, in the same place (first),
   now holds the .colors' 3 colours and is named "palette sample.003" (the file's name; Blender adds the number, the
   name being taken). Ctrl+Z: back as it was.
8. Each import is one Ctrl+Z; exporting adds no undo step (Edit > Undo History)."""


def m5_e_two_scenes():
    a = grid("In Main", 2, 2)
    paint(a, "Color", per_face(a, [rgb(128, 128, 128)] * 4))
    palette("Shared", WARM)
    bpy.context.scene.name = "Main"
    second = bpy.data.scenes.new("Second")
    b = grid("In Second", 2, 2)
    bpy.context.scene.collection.objects.unlink(b)
    second.collection.objects.link(b)
    paint(b, "Color", per_face(b, [rgb(200, 200, 200)] * 4))
    finish_object_mode(a)
    return f"""Palettes belong to the file, not to a scene. Scenes "Main" (plate "In Main", selected) and "Second"
(plate "In Second"). Palette "Shared" ({listed(WARM)}). Object Mode.
1. The panel shows "Shared". Switch to scene "Second" (the scene selector at the top right): the same palette.
2. In "Second", Create Palette: "New Palette". Change Shared's Red to another colour. Switch back to "Main": both
   palettes, the changed colour.
3. Save the file under another name, open it again: the palettes are kept (they have a fake user: no user needed).
4. File > Append, `tests/manual/m5/m5_a_list_and_grid.blend` > Palette > Warm: "Warm" appears right after "Shared"
   (both were first in their files: equal places sort by name); its arrows move it like any other.
   Save under another name and open that file again: "Warm" is still there."""


M6_INTRO = ("Reduce Colors sits in the VertX panel between HSV Adjust and Adjust Object Colors (Edit Mode and Object "
            "Mode; in the sidebar it is a panel of its own, folded by its header). In the tool region its title folds "
            "the whole box (a triangle, as Manual's): folded at first, and kept as you leave it across files and "
            "sessions (a preference, not listed with the others). Clean Up, Flatten and Auto (one row) act at once, each one "
            "Ctrl+Z; their redo panel (bottom left) has their setting (Clean Up: Distance; the others: Colors, "
            "filled in with the number found; 0 finds it again). They act on the selection in Edit Mode (with nothing selected: the whole meshes), the whole of "
            "every selected mesh in Object Mode, all meshes grouped together; alpha, and the channels a layer's tag "
            "leaves out, are never written. A group always gets one of its own existing colours (the one nearest the "
            "group's usage-weighted average): no new colours appear. The status bar reports \"before -> after colors\". "
            "Clean Up's Distance starts from 0.02 on every click. Flatten ignores shading on coloured surfaces; "
            "black, grey and white parts stay apart (they keep their brightness). "
            "Manual (folded) holds, top to bottom: the RGB / HSV switch; Separate Greys with its Limit (colours "
            "with at most that saturation are greys; off: greys are treated like every other colour); a compression slider per axis (it moves the colours, never the greys, together "
            "along that axis, towards the Midpoint beside it: part of the way leaves a narrow band, 100 % one value); "
            "Apply (once a slider is moved: writes the colours where the sliders moved them) with its Preview; a row for "
            "the Colors and one for the Greys (a tick: off leaves that set as it is; Auto, or a typed number; "
            "\"before -> after\"); Cluster (writes the groups: colours and greys grouped apart, greys by brightness "
            "alone) with its Preview; Show Color Space with Show Groups and the viewport button. The sliders change "
            "only the Color Space, the readouts and the previews; the mesh changes on Apply, Cluster or a preset. A "
            "Preview shows on the selected objects what its button would write, live, without writing (Object Mode "
            "only; one at a time: turning one on turns the other off). In Edit Mode, with the Color Space shown, its "
            "points can be selected in the viewport that shows it, with Blender's own tools, and Set Color gives "
            "their colours one colour (m6_e). If you switch the Panel Location to the "
            "sidebar, narrow the widened tool region again (drag its edge), or it takes a large part of the viewport.")
SHADES = [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]  # values of a wall's shades: 25 bytes and more apart
WALLS = [("red", 0.0), ("yellow", 0.14), ("green", 0.33), ("blue", 0.62)]
ACCENT = rgb(255, 0, 200)


def hsv_bytes(h, s, v):
    return tuple(byte(x) for x in colorsys.hsv_to_rgb(h, s, v))


def walls_mesh(name, seed=6, nx=40, ny=24):
    """Four walls side by side, each in 8 shades of one hue (saturation 0.8), 40 % of the faces off their shade by
    one byte per channel (float noise), and a 3-face accent. -> (object, base shades per wall, accent faces)."""
    rng = np.random.default_rng(seed)
    ob = grid(name, nx, ny, size=4.0)
    base = {w: [hsv_bytes(h, 0.8, v) for v in SHADES] for w, h in WALLS}
    faces = []
    for i in range(nx * ny):
        w = WALLS[(i % nx) * len(WALLS) // nx][0]
        c = np.array(base[w][rng.integers(len(SHADES))])
        if rng.random() < 0.4:
            c = np.clip(c + rng.integers(-1, 2, 3), 0, 255)
        faces.append((*c.tolist(), 255))
    accent = [nx * (ny // 2) + nx // 3 + k for k in range(3)]
    for f in accent:
        faces[f] = ACCENT
    paint(ob, "Color", per_face(ob, faces))
    return ob, base, accent


def in_models(*obs):
    """Move objects into a collection "Models": Local Collections (the Color Space's viewport button) cannot hide
    objects right in the Scene Collection."""
    c = collection("Models")
    for ob in obs:
        bpy.context.scene.collection.objects.unlink(ob)
        c.objects.link(ob)


def reduce_defaults():
    addon()
    s = bpy.context.scene.vertx_reduce
    for p in s.bl_rna.properties.keys():
        if p not in ("rna_type", "name"):
            s.property_unset(p)


def manual_sets(obs, **settings):
    """((colours, after), (greys, after)) Manual's readouts show for these meshes under the settings given (the rest
    at their defaults); from the add-on itself, like `found`."""
    model = addon().mod("reduce.model")
    rgb = np.concatenate([np.round(read_rgba(ob)[:, :3]) for ob in obs]).astype(np.uint32)
    keys, counts = np.unique(rgb[:, 0] | rgb[:, 1] << 8 | rgb[:, 2] << 16, return_counts=True)
    s = bpy.context.scene.vertx_reduce
    for k, v in settings.items():
        setattr(s, k, v)
    sets = model.manual(keys, counts, s).sets
    reduce_defaults()
    return sets


def found(obs, comp, count=None, greys=False):
    """How many colours the add-on's grouping leaves for these meshes' colours ((0, 0, 1) + greys: Flatten,
    (0, 0, 0): Auto; HSV). The grouping is a judgement, not a rule a reference could restate: these numbers come
    from the add-on itself (tests/test_reduce.py checks the grouping on synthetic sets)."""
    model = addon().mod("reduce.model")
    rgb = np.concatenate([np.round(read_rgba(ob)[:, :3]) for ob in obs]).astype(np.uint32)
    keys, counts = np.unique(rgb[:, 0] | rgb[:, 1] << 8 | rgb[:, 2] << 16, return_counts=True)
    return model.grouped(keys, counts, 'HSV', comp, count, greys)[1]


def read_rgba(ob, layer="Color"):
    a = np.empty(len(ob.data.loops) * 4, np.float32)
    ob.data.color_attributes[layer].data.foreach_get("color_srgb", a)
    return a.reshape(-1, 4) * 255


def distinct_count(ob, layer="Color"):
    me = ob.data
    a = np.empty(len(me.loops) * 4, np.float32)
    me.color_attributes[layer].data.foreach_get("color_srgb", a)
    return len(np.unique(np.round(a.reshape(-1, 4)[:, :3] * 255), axis=0))


def m6_a_presets():
    reduce_defaults()
    ob, base, _ = walls_mesh("Walls")
    in_models(ob)
    n = distinct_count(ob)
    flat, auto = found([ob], (0, 0, 1), greys=True), found([ob], (0, 0, 0))
    finish_object_mode(ob)
    shades = ", ".join(f"{w} {base[w][0]} .. {base[w][-1]}" for w, _ in WALLS)
    return f"""The three presets in Object Mode. "Walls": four walls, each in 8 shades of one hue (baked shading):
{shades}; 40 % of the faces one byte off their shade per channel (float noise), and a 3-face magenta accent {ACCENT[:3]} in the
middle. {n} distinct colours. Object Mode, Walls selected. The objects are in a collection "Models".
1. The Reduce Colors box sits between HSV Adjust and Adjust Object Colors, folded to its title line ("Reduce
   Colors" with a triangle) the first time. Click the title: Clean Up, Flatten and Auto in one row, then "Manual"
   folded. Hover each button: the tooltips speak of "every selected object". Open another file (or start Blender
   again): the box is still open. (Folded again, it stays folded the same way.)
2. Clean Up: Object Colors shows {4 * len(SHADES) + 1} colours, exactly the 32 shades and the accent (the noisy
   variants joined their shade); the status bar says "{n} -> {4 * len(SHADES) + 1} colors". The redo panel: Distance
   0.020. Set it to 0.000: back to {n} colours (nothing merges); 0.2: fewer (neighbouring shades merge too). Ctrl+Z:
   {n} again.
3. Flatten: {flat} colours, one per wall plus the accent; each wall's colour is one of its own shades (a middle
   one), not an average. Redo panel: Colors {flat}, the number found (0 finds it again). Type 2: two colours (walls merge). Ctrl+Z.
4. Auto: {auto} colours: each wall keeps a dark and a light shade (shading kept, coarser), the accent kept; the redo
   panel says Colors {auto}. Type 5 in Colors: one colour per wall and the accent. Ctrl+Z.
5. Each was one Ctrl+Z (Edit > Undo History: one entry each)."""


def m6_b_edit_mode():
    reduce_defaults()
    ob, base, accent = walls_mesh("Walls", seed=7)
    in_models(ob)
    n = distinct_count(ob)
    finish(ob)
    bpy.ops.mesh.select_all(action='DESELECT')
    bm = bmesh.from_edit_mesh(ob.data)
    nx = 40
    left = 0
    for f in bm.faces:
        f.select = f.index % nx < nx // 2  # the red and yellow walls
        left += f.select
    bmesh.update_edit_mesh(ob.data)
    return f"""Edit Mode acts on the selection. "Walls" as in m6_a ({n} distinct colours). Edit Mode, face select, the
red and yellow walls selected ({left} faces; on screen the far half).
1. Unfold Manual: the Colors row's "N -> M" counts the selected faces' colours only (the Greys row: "0 -> 0").
2. Flatten: the red and the yellow wall become one colour each (the magenta accent, inside the yellow wall,
   stays: a group of its own); green and blue stay as they were.
   Ctrl+Z: back, still in Edit Mode, the selection kept.
3. Deselect all (Alt+A): with nothing selected Reduce Colors works on the whole mesh: the rows count all its colours.
   Clean Up: all four walls are cleaned. Ctrl+Z.
4. Select all (A), Clean Up, Ctrl+Z, Ctrl+Shift+Z, Ctrl+Z: each one step."""


def shaded_big(name, n=280, seed=2):
    """n x n faces in five hues, saturation 0.55-0.85 and value 0.1-1 at random: some 42,000 distinct colours."""
    rng = np.random.default_rng(seed)
    ob = grid(name, n, n, size=3.0)
    hue = rng.choice([0.0, 0.14, 0.33, 0.6, 0.8], n * n)
    f = np.array([colorsys.hsv_to_rgb(h, s, v) for h, s, v in
                  zip(hue, rng.uniform(0.55, 0.85, n * n), rng.uniform(0.1, 1.0, n * n))])
    rgba = np.c_[(np.float32(f) * np.float32(255) + np.float32(0.5)).astype(np.uint8), np.full(n * n, 255)]
    paint(ob, "Color", per_face(ob, rgba))
    return ob


def m6_c_color_space():
    reduce_defaults()
    ob = shaded_big("Shaded")
    in_models(ob)
    n = distinct_count(ob)
    (nc, auto), (ng, greys) = manual_sets([ob])
    v100 = manual_sets([ob], value=100)[0][1]
    finish_object_mode(ob)
    return f"""Manual and the Color Space on many colours. "Shaded": {len(ob.data.polygons):,} faces in five hues
(red, yellow, green, blue, purple), saturation 0.55-0.85 and value 0.1-1 at random: {n:,} distinct colours, no greys.
Object Mode, Shaded selected.
1. Unfold Manual: RGB / HSV (HSV on), Separate Greys on with Limit 15 %, Hue / Saturation / Value at 0 %, Apply greyed out with Preview
   beside it, the rows "[x] Colors  Auto  8  {nc:,} -> {auto}" and "[x] Greys  Auto  4  {ng} -> {greys}" (the numbers 8
   and 4 dimmed while Auto is on), Cluster with Preview, Show Color Space with two small buttons (Show Groups, on, and
   the viewport button, greyed). The rows line up in columns. Hover the sliders and buttons: the tooltips say what
   happens to the model.
2. Show Color Space: the button turns blue; the status bar says the button next to it shows the space in that
   viewport; the Outliner shows a collection "Color Space" (three objects: the dots, their colours and the groups)
   with its eye closed; the viewport shows nothing new.
3. Split the viewport (View > Area > Vertical Split). In the new viewport's panel click the viewport button (the last
   one): that viewport shows only the dots, in flat shading with their true colours, in an HSV cylinder (two rims and
   the axis) with a thin inner cylinder (the Grey Limit: radius 15 %, no dots inside it here): five walls of tiny dots
   (hue around, saturation outwards, value upwards). The new viewport's panel covers part of it: hide it (T, or N for
   the sidebar) and press Home. The other viewport is unchanged. Orbit, zoom: all native. Each group's colour is
   marked at its own dot ({auto} of them) by a small double pyramid in that plain colour, drawn over the dots; thin
   black lines run to it (a few hundred, not every dot).
4. Show Groups (the button between Show Color Space and the viewport button): the marks and lines disappear, the
   outlines stay; click it again: back. Ctrl+Z undoes the click. It is kept with the file.
5. Set Value to 50 %: the two rims move halfway towards the middle (Value's Midpoint, 50 %), the dots with them, always
   between the rims. Then 100 % (Ctrl+drag, or click the slider and type 100: a plain drag rarely ends exactly on 100):
   while dragging, the dots move to one height, live, and the rims become one circle there; the
   Colors row says "-> {v100}" (one per hue). Drag the Midpoint beside it, at 100 % and at 80 %: the flat layer, or the
   narrow band, of dots moves up and down. At 100 % the flat layer of dots moves up and down, live (0 %: at the bottom, black; 100 %: at the top).
   The mesh does not change. Ctrl+Z: one step per drag, the dots and rims follow. Set the Midpoint back to 50 %.
6. Saturation at 100 %: all dots go to the axis (its Midpoint 0 %); its Midpoint at 100 %: all to the cylinder's wall;
   Saturation at 50 % with its Midpoint at 60 %: a hollow cylinder, an outer and an inner wall, the dots between them;
   the inner cylinder never moves. Saturation back to 0 %. Hue: the cylinder closes like a fan from the emptiest hues;
   at 100 % every dot lies on one line from the axis (each rim a point), at the angle of its Midpoint: the most used hue
   until you drag it (right-click > Reset to Default Value: that hue again). Hue back to 0 %.
7. Limit (beside Separate Greys) at 40 %: the inner cylinder widens, live; the rows stay as they were (Shaded has no colour below 55 %
   saturation: no greys; the real trains below have them). Limit at 0 %: the inner outline shrinks onto the
   axis. Back to 15 %. Separate Greys off: no inner outline, Limit and the Greys row greyed. On again.
8. With Value at 100 %, click the Preview beside Apply (watch the first viewport, solid shading with attribute colours):
   Shaded shows every face at one brightness, hue and saturation kept; drag Value's Midpoint: the mesh brightens and
   darkens live. Apply: written (Object Colors still long but all at one value), the Preview is off; the dots follow.
   Ctrl+Z (once): the colours back, the Preview on again. Click it: off.
9. Set Value back to 0 %. Colors: Auto off, type 5: the row says "-> 5". Cluster: the mesh shows 5 colours, the ones
   the marks show; the Color Space now shows 5 dots. Ctrl+Z: all colours and dots back. Untick Colors: Cluster changes
   nothing on Shaded (no greys either). Tick it again.
10. Switch to RGB: the dots rebuild in a cube (its 12 edges) with a thin cone from the black corner to six points
   around the white one (the Grey Limit); the sliders are Red / Green / Blue at 0 % (each space keeps its own), each
   with a Midpoint of 50 %. Red at 100 %: the cube goes flat along red with the dots; the cone stays. Red back to 0 %. Switch back to
   HSV: Hue / Saturation / Value as you left them.
11. Click an empty spot (nothing selected): the dots stay (the last colours); the rows show "-" and Cluster and the
   presets are greyed out. Select Shaded again.
12. Save the file under another name, open it: the Color Space is still there (the second viewport shows it), and the
   sliders move it. (Its earlier shading and view are not kept with the file.)
13. Show Color Space again (blue -> off): the collection is gone and the second viewport shows the scene again, in
   Blender's default solid shading (Studio, Material: after the reopen it no longer knows its earlier shading).
   Ctrl+Z: the Color Space is back but hidden: click the viewport button again to see it.
14. Without a reopen: click the viewport button, orbit / zoom, click it again: that viewport gets back exactly its
   shading and view. Click it once more, then Ctrl+Z (undoes Show Color Space): the viewport is put back as well.
15. The Preview beside Cluster: Shaded shows the colours Cluster would give, at once ({auto} with Auto); Object Colors
   still lists all {n:,} (nothing is written). Drag Value: the mesh regroups live. Click the Preview beside Apply: the
   Cluster one goes off, Apply's comes on (one Ctrl+Z each). Back to Cluster's. Ctrl+Z: one step per change, the mesh
   follows. Click it (off: the stored colours), Ctrl+Z (on again), Ctrl+Shift+Z (off), click it (on).
16. Colors: Auto off, 5. With the Preview on, Cluster: the mesh keeps what it showed, now written (Object Colors: 5),
   and the Preview is off. Ctrl+Z (once): all colours back and the Preview on again.
17. Tab into Edit Mode: the mesh shows its stored colours, both Previews are greyed out (the one on still blue). Tab
   back: the preview again. Click an empty spot: the mesh shows its stored colours (the Preview follows the
   selection); click Shaded: the preview again; the Modifier tab (wrench) shows "VertX Reduce Preview" first. Save
   under another name, open it: the preview is still on and the sliders drive it. Click it: off; the Modifier tab
   shows nothing left.
18. Show Color Space while a Preview is on: the Preview stays on and keeps working."""


def m6_d_channels_and_meshes():
    reduce_defaults()
    red = [hsv_bytes(0.0, 0.8, v) for v in SHADES]
    a = grid("A", 8, 1, location=(0, 0, 0))
    paint(a, "Color", per_face(a, [(*red[i], 40 + 25 * i) for i in range(8)]))
    b = grid("B", 8, 1, location=(0, 1.5, 0))
    paint(b, "Color", per_face(b, [(*red[7 - i], 255) for i in range(8)]))
    c = grid("C", 8, 1, location=(0, 3, 0))
    paint(c, "Color", per_face(c, [(byte(v), 128, 30, 255) for v in SHADES]))
    in_models(a, b, c)
    tag_layer(c, "Color", 'R')
    finish_object_mode(a, [b])
    return f"""All selected meshes grouped together; alpha and channel tags respected. Object Mode, A and B selected.
A: 8 shades of red {red[0][:3]} .. {red[-1][:3]}, alpha 40 .. 215 (one per face). B: the same 8 shades in reverse
order, alpha 255. C: a layer tagged R (red channel {byte(SHADES[0])} .. 255 in 8 steps, green 128, blue 30).
1. Flatten: A and B become one and the same red (one of the 8 shades) on every face; A's alpha stays 40 .. 215
   per face (check with the Color Layers panel's alpha view, or the Spreadsheet). Ctrl+Z: both back in one step.
2. Click C alone, Flatten: its red channel becomes one value (one of its 8), green 128 and blue 30 untouched
   (Object Colors lists the layer's red channel alone). Ctrl+Z."""


def m6_e_pick_points():
    reduce_defaults()
    walls, base, _ = walls_mesh("Walls", seed=8)
    plate = grid("Plate", 4, 1, size=1.0, location=(0, -3.8, 0))
    paint(plate, "Color", per_face(plate, [(230, 230, 230, 255), (128, 128, 128, 255), (30, 30, 30, 255),
                                           (255, 140, 0, 255)]))
    in_models(walls, plate)
    rgb = np.concatenate([np.round(read_rgba(o)[:, :3]) for o in (walls, plate)]).astype(np.uint32)
    n = len(np.unique(rgb[:, 0] | rgb[:, 1] << 8 | rgb[:, 2] << 16))
    finish(walls, [plate])
    bpy.ops.mesh.select_all(action='SELECT')
    return f"""Picking points in Edit Mode (the owner's flow: select the objects, Edit Mode, pick colours in the Color
Space, Set Color). "Walls" as in m6_a and "Plate" (four faces: light grey, grey, near black, orange), both in Edit
Mode, every face selected, Walls active: {n} colours in scope. Face select mode.
1. Unfold Manual, Show Color Space. Below its row: "0 of {n} colors selected". Nothing else changed: Walls still
   active (Properties), both objects still in Edit Mode with every face selected, the Outliner shows the "Color
   Space" collection (three objects) with its eye closed. The header's color field and its check mark touch.
2. Split the viewport (View > Area > Vertical Split); in the new viewport's panel click the viewport button; hide that
   panel (T) and press Home. Its header shows X-Ray on and overlays off, yet the colours look solid (no see-through
   wash, no grid, no black vertex or face marks over them in any select mode); the outlines and lines stay thin and
   dark; the dots are as big as in Object Mode. The other viewport keeps its own shading and overlays.
3. Click a dot (any select tool; the Tweak tool too): an orange ring appears around it, the panel says "1 of {n}
   colors selected", and Active Color
   (Adjust Object Colors) shows the clicked colour: drag it onto Set Color's field to use it. In the first viewport
   the walls keep all their faces selected; Properties still shows Walls.
   Shift+click a second dot: 2; Shift+click it again: 1. B (or the Select Box tool) and drag over a group of dots:
   those, also the ones hidden behind others (turn the view: the box took the whole stack). C (circle) and
   Ctrl+right-drag (lasso) work the same way. Alt+A in the dots' viewport: no dot selected, the walls still all
   selected. A: every dot. Ctrl+I: the others. Each selection is one Ctrl+Z, the walls never change. Press 1 / 2 / 3
   (vertex / edge / face select) and repeat a click and a box in each: a dot is always ringed whole or not at all.
   (In edge select mode a click cannot take a single dot away: Blender keeps a triangle whose other edges hold its
   corners; take it away with a box: B, then a middle-mouse drag, or Alt+A.)
4. Pick the red wall's dots (a box over them; they sit around hue 0), set the header's color field to pure blue (0, 0,
   255) and click its check mark (Set Color): the red wall turns blue, the red dots are replaced by one blue dot,
   picked (the panel: "1 of ..."), Plate and the other walls unchanged. One Ctrl+Z: red again, the red dots picked
   again; Ctrl+Shift+Z: blue. A palette's check mark does the same with its colour.
5. Drag Value (live): the dots move, the picked one stays picked; switch to RGB and back: still picked. Each one
   Ctrl+Z.
6. In the first viewport deselect all faces (Alt+A): the dots and the rows take all the colours of both meshes. Pick
   Plate's orange dot, set the header's field to white, Set Color: every orange face turns white (nothing was
   selected: the whole of both meshes). Ctrl+Z. Alt+A in the dots' viewport, then Set Color: with no point selected
   it colours the walls' selection as always. Ctrl+Z. Select all faces again (A).
7. Tab (in the first viewport): Object Mode. The points line is gone; the Outliner: the
   Color Space objects unselected and unselectable, the eye closed. Ctrl+Z: Edit Mode again, the dots selectable;
   Ctrl+Shift+Z.
8. Tab into Edit Mode (the mouse over either viewport): the points line is back by itself, the dots can be selected,
   the walls' selection and the active object unchanged. Ctrl+Z: "Enable Color Selection" instead of the points line (the dots
   are out of Edit Mode again); click it: they are back.
9. Show Color Space (off) while in Edit Mode: the Color Space is gone, the walls stay in Edit Mode with their selection
   (the second viewport shows the scene again, X-Ray off and overlays on). Ctrl+Z: back, its points selectable."""


# --- Milestone 7: Bake, Upgrade v3.5 File -----------------------------------------------------------------------

M7_INTRO = ("Bake is the button below the effect list (Properties > Object Data > Effects): it writes what the effects "
            "show into a layer \"Baked\" on every mesh of the stack (the active and the render layer from then on) and "
            "switches the effects off (the header's check box), so the viewport looks the same and now shows stored "
            "colours. The base layer and the effects stay as they were: switch the effects on again, change them, Bake "
            "again, and \"Baked\" is overwritten (a bake always starts from the base layer). A stack whose effects read "
            "a layer \"Baked\" bakes into \"Baked.001\". Only the effects are baked, never your other modifiers. "
            "With some effects hidden (eye closed) a dialog asks All / Only Visible. Bake is greyed out without an "
            "effect (hover it: it says why). Upgrade v3.5 File (m7_e) is a red button below Set Color, shown only "
            "while the file holds VertX Artist 3.5 data. Each is one Ctrl+Z, in Edit Mode too. "
            "Effects is near the end of the Object Data tab: Ctrl+click its header to collapse every other panel. After "
            "a bake the viewport shows \"Baked\" (the active layer), also once the effects are on again: a red row says "
            "so, and its Show Base button goes back to the effects.")


def first_corners(ob, layer="Color"):
    """The shown colour of each face (its first corner), as display bytes, read after the effects."""
    vx = addon()
    bpy.context.view_layer.update()
    rgba = vx.evaluated(ob, layer)
    return [tuple(int(x) for x in rgba[p.loop_start][:3]) for p in ob.data.polygons]


def m7_a_gradient_bake():
    coll = collection("Wagons")
    cols = [column(f"Column {i + 1}", (2 * i, 0, 0), (2 * i + 1, 1, i + 1), coll, levels=2 * (i + 1))
            for i in range(3)]
    make_stack(cols[0])
    select_only(cols[0], cols[1:])  # (the new gradient spans the selected objects)
    g = add_effect('GRADIENT')
    g.gradient.vertx_gradient.stops[0].color = (0.1, 0.2, 0.8)
    g.gradient.vertx_gradient.stops[1].color = (1.0, 0.9, 0.2)
    finish_object_mode(cols[0])
    tops = [first_corners(c)[-1] for c in cols]
    return f"""Baking a gradient over several objects. Collection "Wagons": three white columns, heights 1, 2 and 3,
with one gradient from blue at the bottom to yellow at the top of the tallest (Multiply): the short columns end darker.
Their top faces show {', '.join(map(str, tops))}. Object Mode, "Column 1" active. {SHOWN}
1. Hover Bake: its tooltip. Click it: no dialog. The Effects header's check box goes off (the panel greys), the
   viewport looks the same. Color Layers of each column (click them): a new layer "Baked", active (highlighted) and
   with the camera icon on; "Color" is unchanged. The top faces' "Baked" (the Spreadsheet, Face Corner, or the
   console line above with "Baked"): {', '.join(map(str, tops))}.
2. Ctrl+Z (once): "Baked" is gone from all three, the effects are on again. Ctrl+Shift+Z: back.
3. Tick the Effects check box again: the viewport still shows "Baked", a red row says so. Click Show Base: the effects
   on the base, live. Set the gradient's End to red, Bake: still one "Baked" per column (overwritten, no "Baked.001"),
   the tops now reddish.
4. Hide "Column 3" (its eye in the Outliner), set End to green, Bake, unhide it: it has the new "Baked" (green) too.
5. Base Layer is still "Color" throughout (a bake never takes "Baked" as its input)."""


def m7_b_hidden_effects():
    coll = collection("Hidden")
    base = rgb(200, 200, 200)
    ob = plate("Tile", 2, 1, coll, size=1.0, color=base)
    make_stack(ob)
    red, blue = (1.0, 0.0, 0.0), (0.2, 0.4, 1.0)
    add_effect('SOLID', color=red, blend='MIX', strength=0.5)
    add_effect('SOLID', color=blue, blend='MULTIPLY', strength=1.0, visible=False)
    vx = addon()
    build = vx.mod("stack.build")
    build.rebuild(vx.mod("stack.members").stack_of(ob))
    finish_object_mode(ob)
    bl = blends()
    a = np.array(base[:3]) / 255
    visible = bl["MIX"](a, np.array(red), 0.5)
    both = bl["MULTIPLY"](visible, np.array(blue), 1.0)
    return f"""The All / Only Visible dialog. "Tile" (2 faces, grey {base[:3]}): Solid Color red Mix 0.5 (shown), Solid
Color (51, 102, 255) Multiply 1.0 (hidden: its eye closed). Shown now: {u8(visible)}. Object Mode.
1. Bake: a dialog "Bake Effects", "Some effects are hidden", All / Only Visible, and a Bake button. Pick Only Visible,
   Bake: "Baked" is {u8(visible)}, as the viewport showed. Ctrl+Z (once): no "Baked", the effects on.
2. Bake, All: "Baked" is {u8(both)} (the hidden one included); its eye is still closed. Ctrl+Z.
3. Open both eyes: Bake asks nothing. Ctrl+Z.
4. Remove both effects (the - button): Bake is greyed out; hover it: "The stack has no effect to bake". Ctrl+Z
   twice."""


def m7_c_linked_duplicates():
    coll = collection("Train")
    a = plate("Wagon A", 4, 1, coll, size=1.0)
    for name, x in (("Wagon B", 3.0), ("Wagon C", 6.0)):
        o = bpy.data.objects.new(name, a.data)
        o.location = (x, 0, 0)
        coll.objects.link(o)
    obs = [bpy.data.objects[n] for n in ("Wagon A", "Wagon B", "Wagon C")]
    make_stack(a)
    select_only(a, obs[1:])  # (the new gradient spans the selected objects)
    add_effect('GRADIENT')
    shown = {o.name: first_corners(o) for o in obs}
    finish_object_mode(obs[1])
    return f"""Linked duplicates. "Wagon A", "B" and "C" share one mesh (Object Data shows "3" users), side by side
along X, with one gradient from black to white along all three (Multiply over white): each shows its own part of it,
A {shown['Wagon A']}, B {shown['Wagon B']}, C {shown['Wagon C']} (faces left to right). Object Mode, "Wagon B" active.
1. Bake: the shared mesh is baked once, with the active wagon's place: all three wagons now show B's colours
   {shown['Wagon B']} (they share "Baked"), and the mesh still has 3 users (nothing was separated).
2. Ctrl+Z. Click "Wagon C", Bake: all three show C's colours {shown['Wagon C']}. Ctrl+Z.
3. Click the gradient's tube (not a wagon), Bake: the first wagon found is used (A). Ctrl+Z."""


def m7_d_edit_mode():
    coll = collection("Edit")
    ob = plate("Plate", 8, 2, coll, size=2.0)
    make_stack(ob)
    g = add_effect('GRADIENT')
    g.gradient.vertx_gradient.stops[0].color = (0.9, 0.1, 0.1)
    finish(ob)
    return """Baking in Edit Mode. "Plate" (8 x 2 white faces) with a gradient from red to white along it (Multiply);
Edit Mode, face select, nothing selected.
1. Select the half of the faces at the gradient's white end (+X) and move them left (G X -1, Enter): their colours follow the gradient live.
2. Bake: still in Edit Mode; "Baked" is the active layer (Color Layers), the effects switched off, the viewport looks
   the same (the moved faces' colours as they were shown).
3. Ctrl+Z (once): "Baked" is gone, the effects on, still Edit Mode, the faces still moved. Ctrl+Shift+Z: baked again.
4. Tab to Object Mode: "Baked" kept, the colours as baked. Ctrl+Z back through the bake: one step."""


OLD_CHANNELS = ('RGBA', 'RGB', 'R', 'G', 'B', 'A', 'RG', 'RB', 'GB')  # v3.5.3's enum order (stored as the index)


def old_layers(ob, tags):
    """v3.5.3's layer list on an object, stored as v3.5.3 stored it (system properties): {layer: tag}."""
    ob.bl_system_properties_get(do_create=True)["vrtxa_layers"] = [
        {"name": n, "channels": OLD_CHANNELS.index(t)} for n, t in tags.items()]


def m7_e_upgrade():
    greys = [255, 180, 90, 20]
    loco = grid("Loco", 4, 1, size=2.0)
    paint(loco, "Trim", per_face(loco, [rgb(40, 60, 200)] * 4))
    paint(loco, "Trim_alpha", per_face(loco, [rgb(g, g, g) for g in greys]))
    paint(loco, "Dirt", per_face(loco, [rgb(g, g, g) for g in reversed(greys)]))
    paint(loco, "Color_alpha", per_face(loco, [rgb(g, g, g) for g in greys]))
    paint(loco, "Color", per_face(loco, [rgb(220, 120, 40)] * 4))
    old_layers(loco, {"Color": 'RGBA', "Color_alpha": 'A', "Dirt": 'A', "Trim": 'RGB', "Trim_alpha": 'A'})
    loco.bl_system_properties_get()["vrtxa_modification_stacks"] = [{"name": "Old Stack", "base_layer": 0}]
    w1 = grid("Wagon 1", 2, 1, size=1.0, location=(0, 3, 0))
    paint(w1, "Mask", per_face(w1, [rgb(200, 200, 200), rgb(60, 60, 60)]))
    paint(w1, "Color", per_face(w1, [rgb(90, 160, 90)] * 2))
    w2 = bpy.data.objects.new("Wagon 2", w1.data)
    w2.location = (3, 3, 0)
    bpy.context.scene.collection.objects.link(w2)
    old_layers(w1, {"Color": 'RGBA', "Mask": 'RGBA'})  # (v3.5.3 kept layers per object: they may disagree)
    old_layers(w2, {"Color": 'RGBA', "Mask": 'A'})
    sc = bpy.context.scene
    sc.name = "Main"
    sp = sc.bl_system_properties_get(do_create=True)
    sp["vrtxa_palettes"] = [{"name": "Livery", "index": 1, "palette_colors": [
        {"name": "Orange", "color": [220 / 255, 120 / 255, 40 / 255]}, {"name": "Blue", "color": [40 / 255, 60 / 255, 200 / 255]}]}]
    sp["vrtxa_static_color"] = [0.9, 0.1, 0.3]
    second = bpy.data.scenes.new("Second")
    second.bl_system_properties_get(do_create=True)["vrtxa_palettes"] = [{"name": "Signals", "palette_colors": [
        {"name": "Red", "color": [1.0, 0.0, 0.0]}, {"name": "Green", "color": [0.0, 1.0, 0.0]}, {"color": [1.0, 1.0, 0.0]}]}]
    finish_object_mode(loco)
    return f"""Upgrading a VertX Artist 3.5 file (authored here the way v3.5.3 stores its data; the real v3.5.3
fixture `tests/fixtures/v353_fixture.blend` works the same: open a copy of it). "Loco" (4 faces): "Color" (orange,
RGBA), "Color_alpha" ('A' in v3.5: greys {greys} in RGB), "Dirt" ('A': greys {list(reversed(greys))}), "Trim" (blue,
RGB), "Trim_alpha" ('A': greys {greys}), and an old colour transformation stack. "Wagon 1" and "Wagon 2" share a mesh
whose "Mask" (greys 200, 60) is 'A' for Wagon 2 only. Palettes: "Livery" (Orange, Blue) in scene "Main", "Signals"
(Red, Green and a yellow without a name) in scene "Second". Object Mode, "Loco" active.
1. The VertX panel shows a red "Upgrade v3.5 File" below Set Color; click an empty spot (nothing selected): still there.
   Hover it: its tooltip. No palettes are listed yet; the Color Layers list shows every layer as RGBA.
2. Click it: the button is gone; the status bar says "Upgraded: 4 layer tags, 2 palettes". Palettes: "Livery" (Blue the
   active row) and "Signals" (its third colour "Color", yellow). Loco: "Dirt" is A (click it: greys
   {list(reversed(greys))}, now its alpha; its RGB white), "Trim" RGB, "Trim_alpha" A (converted: "Trim" is not RGBA),
   "Color_alpha" left RGBA with its greys in RGB, and with it active "Bake Alpha" is offered below the list. Both
   wagons: "Mask" is A (greys 200, 60).
3. Ctrl+Z (once): the button is back, no palettes, every layer RGBA again with its greys in RGB. Ctrl+Shift+Z.
4. Save under another name and open it: no button."""


TRAINS = os.path.join(HERE, "trains")  # eight FBX trains (not in git): the models the owner tests with


def m6_trains():
    """README section "Real trains", with each train's numbers when the FBX files are there."""
    rows = []
    for f in sorted(os.listdir(TRAINS)) if os.path.isdir(TRAINS) else ():
        if not f.endswith(".fbx"):
            continue
        clear()
        bpy.ops.import_scene.fbx(filepath=os.path.join(TRAINS, f))
        obs = list({o.data: o for o in bpy.context.scene.objects  # (linked duplicates: one mesh, counted once)
                    if o.type == 'MESH' and o.data.color_attributes.active_color}.values())
        rgb = np.concatenate([np.round(read_rgba(o, o.data.color_attributes.active_color.name)[:, :3])
                              for o in obs]).astype(np.uint32)
        keys, counts = np.unique(rgb[:, 0] | rgb[:, 1] << 8 | rgb[:, 2] << 16, return_counts=True)
        model = addon().mod("reduce.model")
        clean = len(np.unique(model.pack(model.clean_up(keys, counts, 0.02))))
        flat = model.grouped(keys, counts, 'HSV', (0, 0, 1), None, True)[1]
        auto = model.grouped(keys, counts, 'HSV', (0, 0, 0))[1]
        reduce_defaults()
        (nc, kc), (ng, kg) = model.manual(keys, counts, bpy.context.scene.vertx_reduce).sets
        rows.append(f"| {f[:-4]} | {len(keys):,} | {clean} | {flat} | {auto} | {nc:,} -> {kc} | {ng:,} -> {kg} |")
    table_text = ("\n\n| Train | Colours | Clean Up | Flatten | Auto | Manual: Colors | Manual: Greys |\n"
                  "|---|---|---|---|---|---|---|\n" + "\n".join(rows) if rows else "")
    return f"""Not a file: the eight FBX trains in `tests/manual/trains/` (not in git), the models this is for.
For each: File > New > General, delete the cube, File > Import > FBX, pick the train (the import selects all its
meshes; Object Mode). Viewport: Solid, Lighting Flat, Color Attribute, to see the colours as they are.
1. Note how it looks, then Clean Up: nothing visible changes (only near-duplicates merge). Ctrl+Z.
2. Flatten: every coloured surface becomes one flat colour, while black, grey and white parts stay apart
   (dark frames, grey roofs and light window frames keep their brightness). Small coloured parts (lamps, stripes,
   window glass) keep their colour. Ctrl+Z.
3. Auto: a handful of colours per surface (shading kept, coarser); most things with their own colour stay
   (the 2TE116's green, the Midnight Star's teal, stripes, lamps). Known exception: the BR class 60's dark grey stripe
   merges with its silver body, in Flatten too; type a higher number in Colors to get it back. Ctrl+Z.
4. Show Color Space and the viewport button (objects imported straight into the Scene Collection stay out of that
   viewport: the dots sit far below the scene). The greys stand as a spine inside the thin inner cylinder (Grey
   Limit 15 %), the colours around it; each group's colour is a small mark at its dot. Drag Grey Limit (0 to 40 %):
   the inner cylinder and the two rows' numbers follow (table below: the defaults).
5. Manual, Value at 100 %: the colours go flat at the Midpoint's height while the greys stay a spine; the Preview beside
   Apply in a second viewport (the first showing the Color Space) shows every livery at one brightness while black,
   grey and white parts keep theirs; drag the Midpoint. Value at 80 %: a narrow band of brightness is left instead of one. Apply: written, Preview off. Ctrl+Z.
6. The Preview beside Cluster: move the sliders, the Grey Limit and the counts; the train regroups live, as Cluster
   would leave it; untick Greys: the grey parts show as stored. Cluster: written, Preview off. Ctrl+Z.
7. Picking points (as m6_e): with all the train's meshes selected, Edit Mode, select all (A), Show Color Space, the
   viewport button in a second viewport. Box the dots of one colour family there, set the header's colour, Set Color:
   that family becomes one colour on the train; the train's selection in the first viewport never changes. Ctrl+Z.
   With Saturation at 100 % the colours stand on the axis, many on top of each other: a box over part of it takes
   every dot in it, hidden ones too.{table_text}"""


SCENARIOS = [("a_distinct_colors", a_distinct), ("b_shade_families", b_families), ("c_mixed_corners", c_mixed),
             ("d_bare_mesh", d_bare), ("e_wrong_types", e_wrong_types), ("f_multi_object", f_multi),
             ("g_alpha", g_alpha), ("h_hidden_and_selected", h_hidden), ("i_many_colors", i_many),
             ("j_heavy_1M", j_heavy), ("k_topology", k_topology), ("l_few_hundred_colors", l_mid),
             ("m2_a_first_effect", m2_a_first), ("m2_b_gradient_placement", m2_b_placement),
             ("m2_c_gradient_editing", m2_c_gradient_edit), ("m2_d_solid_and_layer_blends", m2_d_blend),
             ("m2_e_order_eye_remove", m2_e_order_eye_remove), ("m2_f_selection_masks", m2_f_masks),
             ("m2_g_copies", m2_g_copies), ("m2_h_tools_with_effects", m2_h_tools), ("m2_i_heavy_effects", m2_i_heavy),
             ("m3_a_layers_panel", m3_a_panel), ("m3_b_channel_tags", m3_b_tags), ("m3_c_views", m3_c_views),
             ("m3_d_rename", m3_d_rename),
             ("m3_f_mask_channels", m3_f_mask_channels), ("m3_g_fold_old_alpha", m3_g_fold_old_alpha),
             ("m3_h_two_channels", m3_h_two_channels),
             ("m4_a_target_channels", m4_a_target_channels), ("m4_b_alpha_gradient", m4_b_alpha_gradient),
             ("m4_c_alpha_from_layer", m4_c_alpha_from_layer), ("m4_d_object_mode", m4_d_object_mode),
             ("m4_e_object_mode_effects", m4_e_object_mode_effects),
             ("m4_f_gradient_set_color", m4_f_gradient_set_color),
             ("m5_a_list_and_grid", m5_a_list_and_grid), ("m5_b_object_mode", m5_b_object_mode),
             ("m5_c_gradient_stops", m5_c_gradient_stops), ("m5_d_files", m5_d_files),
             ("m5_e_two_scenes", m5_e_two_scenes),
             ("m6_a_presets", m6_a_presets), ("m6_b_edit_mode", m6_b_edit_mode),
             ("m6_c_color_space", m6_c_color_space), ("m6_d_channels_and_meshes", m6_d_channels_and_meshes),
             ("m6_e_pick_points", m6_e_pick_points),
             ("m7_a_gradient_bake", m7_a_gradient_bake), ("m7_b_hidden_effects", m7_b_hidden_effects),
             ("m7_c_linked_duplicates", m7_c_linked_duplicates), ("m7_d_edit_mode", m7_d_edit_mode),
             ("m7_e_upgrade", m7_e_upgrade)]


# --- reference for the README's numbers (no add-on code) ------------------------------------------------------

def reference_selection(ob, layer, rgb3, mode, tolerance):
    """Select By Color's rule, written out: a face is selected when it has a matching corner and matching / total
    >= 1 - tolerance (v3.5.3 without the first part); a vertex (vertex / edge mode) when any of its corners matches,
    whatever the tolerance.
    Returns the selected face or vertex indices. Reads Object Mode data (call outside Edit Mode)."""
    me = ob.data
    a = me.color_attributes[layer]
    cols = [tuple(round(x * 255) for x in d.color_srgb[:3]) for d in a.data]
    if mode == "face":
        out = []
        for p in me.polygons:
            m = sum(cols[i] == tuple(rgb3) for i in p.loop_indices)
            if m > 0 and m / len(p.loop_indices) >= 1 - tolerance:
                out.append(p.index)
        return out
    per = {}
    for l in me.loops:
        per.setdefault(l.vertex_index, []).append(cols[l.index] == tuple(rgb3))
    return [v for v, m in sorted(per.items()) if any(m)]


# --- saving ---------------------------------------------------------------------------------------------------

def view3d_areas():
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                yield win, area
    if bpy.app.background:  # no windows: the screens stored in the file
        for scr in bpy.data.screens:
            for area in scr.areas:
                if area.type == 'VIEW_3D':
                    yield None, area


VIEWS = {"j_heavy_1M": ((-0.6, -0.6, 0.0), 1.6), "m2_i_heavy_effects": ((-0.6, -0.6, 0.0), 1.6),  # close to two discs: further out the edit-mode wire hides colours
         "k_topology": ((0.0, 0.0, 0.0), 6.0)}


def set_view(name, color_type='VERTEX'):
    for win, area in view3d_areas():
        sp = area.spaces.active
        sp.shading.type, sp.shading.color_type = 'SOLID', color_type
        sp.show_region_toolbar = True
        sp.overlay.show_stats = name in ("c_mixed_corners", "m2_f_selection_masks", "m3_f_mask_channels")  # (counts)
        if win is not None:
            region = next(r for r in area.regions if r.type == 'WINDOW')
            with bpy.context.temp_override(window=win, area=area, region=region):
                bpy.ops.view3d.view_all(center=False)
        if name in VIEWS:
            sp.region_3d.view_location, sp.region_3d.view_distance = VIEWS[name]
    if name.startswith(("m2_", "m3_", "m4_", "m7_")) or name == "m5_c_gradient_stops":  # the Color Layers and Effects panels: Properties editor, Object Data tab
        for scr in bpy.data.screens:
            for area in scr.areas:
                if area.type == 'PROPERTIES':
                    area.spaces.active.context = 'DATA'


MILESTONES = {"m1": "Milestone 1: core colours", "m2": "Milestone 2: effects and gradients",
              "m3": "Milestone 3: color layers and views", "m4": "Milestone 4: tools and modes",
              "m5": "Milestone 5: palettes", "m6": "Milestone 6: Reduce Colors",
              "m7": "Milestone 7: Bake, Upgrade v3.5 File"}


def folder(name):
    """The milestone folder of a scenario: its name's "m<N>_" prefix, m1 without one."""
    head = name.split("_")[0]
    return head if head in MILESTONES else "m1"


def build_and_save(name, fn, sections, save=True):
    clear()
    text = fn()
    sections.append((name, text))
    if not save:
        return
    set_view(name, 'MATERIAL' if name == "d_bare_mesh" else 'VERTEX')
    os.makedirs(os.path.join(HERE, folder(name)), exist_ok=True)
    path = os.path.join(HERE, folder(name), name + ".blend")
    bpy.ops.wm.save_as_mainfile(filepath=path, compress=True, relative_remap=False)
    print("saved", path, flush=True)


def write_readme(sections):
    sections = sections + [("m6_trains", m6_trains())]  # (a README section only: no file)
    for m, title in MILESTONES.items():
        lines = [f"# Manual test files. {title}", "",
                 "Generated by `tests/manual/make.py` (rerun it to rebuild; numbers below are computed from the meshes). "
                 "Each file opens with solid shading showing attribute colours. The VertX panel sits in the left tool "
                 "region (the default Panel Location); the files are saved with that region widened. If it shows only "
                 "icons, drag the tool region's right edge to the right.", ""]
        if m in ("m2", "m3", "m4", "m5", "m6", "m7"):
            lines += [{"m2": M2_INTRO, "m3": M3_INTRO, "m4": M4_INTRO, "m5": M5_INTRO, "m6": M6_INTRO,
                       "m7": M7_INTRO}[m], ""]
        for name, text in sections:
            if folder(name) == m:
                lines += [f"## {name}.blend" if name != "m6_trains" else "## Real trains", "", text, ""]
        with open(os.path.join(HERE, m, "README.md"), "w") as f:
            f.write("\n".join(lines))


def run_all():
    bpy.context.preferences.filepaths.save_version = 0  # no .blend1 next to the files
    only = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    sections = []
    for name, fn in SCENARIOS:
        build_and_save(name, fn, sections, save=not only or name in only)
    write_readme(sections)


def widen_tools_then(fn):
    """GUI run: widen the tool region of every 3D View as the GUI tests do (harness.widen_tools), then fn()."""
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), "gui"))
    import harness

    def steps():
        harness.key('ESC', 800, 450)
        yield 0.5
        for _, area in list(view3d_areas()):
            yield from harness.widen_tools(area)
        fn()
        os._exit(0)

    it = steps()

    def tick():
        try:
            return next(it)
        except StopIteration:
            return None
    bpy.app.timers.register(tick, first_interval=1.0)


if __name__ == "__main__":
    if bpy.app.background:
        run_all()
    else:
        widen_tools_then(run_all)
