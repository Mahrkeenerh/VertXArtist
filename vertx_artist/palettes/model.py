"""Palettes: file-wide, each one a native Palette datablock with our colours in `Palette.vertx` (Blender's own
`palette.colors` is not used; palettes made by the paint modes and linked ones are not shown). The palette's name is
the datablock's. A panel edit of a colour, or its name, in Edit Mode gets its own undo step (core/undo.py `edited`)."""
import bpy

from ..core import undo


def _edited(self, context):
    undo.edited("Palette Color")


class VertXPaletteColor(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty(name="Name", description="Palette color name", default="Color", update=_edited)
    color: bpy.props.FloatVectorProperty(name="Color", description="Palette color", size=3, subtype='COLOR_GAMMA',
                                         min=0.0, max=1.0, default=(1.0, 1.0, 1.0), update=_edited)


class VertXPalette(bpy.types.PropertyGroup):
    is_vertx: bpy.props.BoolProperty(options={'HIDDEN'})  # a palette of ours
    colors: bpy.props.CollectionProperty(type=VertXPaletteColor)
    index: bpy.props.IntProperty(name="Active Color", min=0)  # the list view's active row
    order: bpy.props.IntProperty(options={'HIDDEN'})  # position in the panel


def palettes():
    """Our local palettes in panel order: (order, name); equal orders (after File > Append) fall back to the name."""
    return sorted((p for p in bpy.data.palettes if p.vertx.is_vertx and p.library is None),
                  key=lambda p: (p.vertx.order, p.name))


def get(name):
    """Our local palette of this name, or None (a linked one of the same name is not it)."""
    p = bpy.data.palettes.get((name, None))
    return p if p is not None and p.vertx.is_vertx else None


def new(name):
    """A palette at the end of the panel, kept in the file with no user (fake user)."""
    pals = palettes()
    p = bpy.data.palettes.new(name)
    p.use_fake_user = True
    p.vertx.is_vertx = True
    p.vertx.order = pals[-1].vertx.order + 1 if pals else 0
    return p


def fill(p, colors):
    """Replace the palette's colours by (name, rgb) pairs."""
    p.vertx.colors.clear()
    for name, rgb in colors:
        c = p.vertx.colors.add()
        c.name, c.color = name, rgb
    p.vertx.index = 0


def move(p, step):
    """Swap the palette with its neighbour in panel order, then number them all 0..N-1 again."""
    pals = palettes()
    i = pals.index(p)
    j = i + step
    if not 0 <= j < len(pals):
        return False
    pals[i], pals[j] = pals[j], pals[i]
    for k, q in enumerate(pals):
        q.vertx.order = k
    return True


classes = (VertXPaletteColor, VertXPalette)
