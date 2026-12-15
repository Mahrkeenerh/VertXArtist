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
    for coll in (bpy.data.objects, bpy.data.meshes, bpy.data.materials, bpy.data.collections, bpy.data.node_groups):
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


# --- milestone 2: effects and gradients -----------------------------------------------------------------------
# These files hold effect stacks, so the add-on is loaded to build them (stacks and gradients are made with its own
# operators, as a user would). Expected numbers are computed here: paths from the boxes' known corners with the rule
# of plan 12.18 written out, colours from the published blend formulas in display space (bytes / 255).

WHITE_RGBA = rgb(255, 255, 255)
M2_INTRO = ("The Effects panel is in the Properties editor, Object Data tab (each file opens on that tab). An effect is "
            "blended over the stack's base layer by a geometry-nodes modifier \"VertX\" on every mesh of the "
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
2. Click "Create Effects on "Props"": all three get a modifier "VertX" (Modifier tab: first in the list, "Edit Mode"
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
   the Color layer's stored colours, as it is not the base any more: a red line under Base Layer says 'Showing
   "Color"' with a "Show Base" button; click it and the viewport shows Detail with the effects). Set the base back to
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
   "Remove": Block shows its stored grey, its VertX modifier is gone (Modifier tab), the tube is gone from the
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
2. Modifier tab > VertX modifier: turn "Edit Mode" display off (the square-with-vertices icon in its header): the viewport shows the
   stored colours; repeat step 1 and compare. Turn it back on. (The add-on switches it only when the first effect is
   shown or the last one hidden; your setting is kept in between.)
3. Select about a quarter of the plate, + > Solid Color: the mask is written in about half a
   second ({len(me.loops):,} corners; the first mask on a mesh writes every corner once). Ctrl+Z: back at once.
4. Mask Replace / Add / Subtract with other selections: each well under a second."""


SCENARIOS = [("a_distinct_colors", a_distinct), ("b_shade_families", b_families), ("c_mixed_corners", c_mixed),
             ("d_bare_mesh", d_bare), ("e_wrong_types", e_wrong_types), ("f_multi_object", f_multi),
             ("g_alpha", g_alpha), ("h_hidden_and_selected", h_hidden), ("i_many_colors", i_many),
             ("j_heavy_1M", j_heavy), ("k_topology", k_topology), ("l_few_hundred_colors", l_mid),
             ("m2_a_first_effect", m2_a_first), ("m2_b_gradient_placement", m2_b_placement),
             ("m2_c_gradient_editing", m2_c_gradient_edit), ("m2_d_solid_and_layer_blends", m2_d_blend),
             ("m2_e_order_eye_remove", m2_e_order_eye_remove), ("m2_f_selection_masks", m2_f_masks),
             ("m2_g_copies", m2_g_copies), ("m2_h_tools_with_effects", m2_h_tools), ("m2_i_heavy_effects", m2_i_heavy)]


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
        sp.overlay.show_stats = name in ("c_mixed_corners", "m2_f_selection_masks")  # their READMEs count selections
        if win is not None:
            region = next(r for r in area.regions if r.type == 'WINDOW')
            with bpy.context.temp_override(window=win, area=area, region=region):
                bpy.ops.view3d.view_all(center=False)
        if name in VIEWS:
            sp.region_3d.view_location, sp.region_3d.view_distance = VIEWS[name]
    if name.startswith("m2_"):  # the Effects panel: Properties editor, Object Data tab
        for scr in bpy.data.screens:
            for area in scr.areas:
                if area.type == 'PROPERTIES':
                    area.spaces.active.context = 'DATA'


MILESTONES = {"m1": "Milestone 1: core colours", "m2": "Milestone 2: effects and gradients"}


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
    for m, title in MILESTONES.items():
        lines = [f"# Manual test files. {title}", "",
                 "Generated by `tests/manual/make.py` (rerun it to rebuild; numbers below are computed from the meshes). "
                 "Each file opens with solid shading showing attribute colours. The VertX panel sits in the left tool "
                 "region (the default Panel Location); the files are saved with that region widened. If it shows only "
                 "icons, drag the tool region's right edge to the right.", ""]
        if m == "m2":
            lines += [M2_INTRO, ""]
        for name, text in sections:
            if folder(name) == m:
                lines += [f"## {name}.blend", "", text, ""]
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
