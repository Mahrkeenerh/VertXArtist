"""Generate the owner's manual test files (tests/manual/*.blend) and tests/manual/README.md. Deterministic, rerunnable.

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
    for coll in (bpy.data.objects, bpy.data.meshes, bpy.data.materials):
        for x in list(coll):
            coll.remove(x)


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


SCENARIOS = [("a_distinct_colors", a_distinct), ("b_shade_families", b_families), ("c_mixed_corners", c_mixed),
             ("d_bare_mesh", d_bare), ("e_wrong_types", e_wrong_types), ("f_multi_object", f_multi),
             ("g_alpha", g_alpha), ("h_hidden_and_selected", h_hidden), ("i_many_colors", i_many),
             ("j_heavy_1M", j_heavy), ("k_topology", k_topology), ("l_few_hundred_colors", l_mid)]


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


VIEWS = {"j_heavy_1M": ((-0.6, -0.6, 0.0), 1.6),  # close to two discs: further out the edit-mode wire hides colours
         "k_topology": ((0.0, 0.0, 0.0), 6.0)}


def set_view(name, color_type='VERTEX'):
    for win, area in view3d_areas():
        sp = area.spaces.active
        sp.shading.type, sp.shading.color_type = 'SOLID', color_type
        sp.show_region_toolbar = True
        sp.overlay.show_stats = name == "c_mixed_corners"  # its README counts selections
        if win is not None:
            region = next(r for r in area.regions if r.type == 'WINDOW')
            with bpy.context.temp_override(window=win, area=area, region=region):
                bpy.ops.view3d.view_all(center=False)
        if name in VIEWS:
            sp.region_3d.view_location, sp.region_3d.view_distance = VIEWS[name]


def build_and_save(name, fn, sections, save=True):
    clear()
    text = fn()
    sections.append((name, text))
    if not save:
        return
    set_view(name, 'MATERIAL' if name == "d_bare_mesh" else 'VERTEX')
    path = os.path.join(HERE, name + ".blend")
    bpy.ops.wm.save_as_mainfile(filepath=path, compress=True, relative_remap=False)
    print("saved", path, flush=True)


def write_readme(sections):
    lines = ["# Manual test files (milestone 1)", "",
             "Generated by `tests/manual/make.py` (rerun it to rebuild; numbers below are computed from the meshes). "
             "Each file opens in Edit Mode with solid shading showing attribute colours. The VertX panel sits in the "
             "left tool region (the default Panel Location); the files are saved with that region widened. If it "
             "shows only icons, drag the tool region's right edge to the right.", ""]
    for name, text in sections:
        lines += [f"## {name}.blend", "", text, ""]
    with open(os.path.join(HERE, "README.md"), "w") as f:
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
