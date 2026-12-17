"""Channel tags of colour layers: which channels of a layer hold its data (RGBA, RGB, R, G, B, A, RG, RB or GB).

Stored on the Mesh (`Mesh.vertx_tags`, one item per tagged layer, keyed by the layer's name: attributes cannot hold
custom properties); a layer without an item is RGBA. An item also holds the layer's view toggle (RGBA, R, G and B
layers have one).

The tag and the view toggle give a layer's `mode`: what the colour tools list and match (`shown`) and write
(`written`), and whether the viewport shows the layer as a grey while it is the active one (layers/views.py; any other
layer is shown as stored, all its channels):
- RGBA (view off) and RGB: their RGB; a colour's RGB is written, alpha left alone.
- R, G, B (view off), RG, RB, GB: those channels alone; the same channels of a colour are written.
- Shown as a grey ('=' and the channel): an A layer, an RGBA layer with its view on (alpha), an R, G or B layer with its
  view on (that channel). What you see is what the tools show and write: the swatches list that channel as greys, and
  a colour writes its value (its brightest channel, v3.5.3's rule) into that channel alone.
Effect masks read by the tag alone (`channel`). Values are display bytes throughout, so moving a channel between
layers needs no gamma correction.
"""
import bpy
import numpy as np

TAGS = ('RGBA', 'RGB', 'R', 'G', 'B', 'A', 'RG', 'RB', 'GB')
VIEWABLE = ('RGBA', 'R', 'G', 'B')  # tags whose rows have the view toggle (an A layer is viewed without one)
INDEX = {'R': 0, 'G': 1, 'B': 2, 'A': 3}


class VertXTag(bpy.types.PropertyGroup):
    """A layer's tag (the built-in `name` is the layer's name) and whether its channel is shown as grey."""
    tag: bpy.props.EnumProperty(name="Channels", items=[(t, t, "") for t in TAGS])
    view: bpy.props.BoolProperty(name="View")


def get(me, name):
    item = me.vertx_tags.get(name)
    return item.tag if item is not None else 'RGBA'


def viewing(me, name):
    """The layer's view toggle is on."""
    item = me.vertx_tags.get(name)
    return item is not None and item.view


def put(me, name, tag=None, view=None):
    """Set a layer's tag and / or view toggle (see `prune`). A new tag switches the view off."""
    tags = me.vertx_tags
    item = tags.get(name)
    if item is None:
        item = tags.add()
        item.name = name
    if tag is not None and tag != item.tag:
        item.tag, item.view = tag, False
    if view is not None:
        item.view = view
    prune(me)


def prune(me):
    """Drop the items an RGBA layer with its view off does not need, and those of layers the mesh no longer has."""
    tags = me.vertx_tags
    names = set(me.color_attributes.keys())
    for i in reversed(range(len(tags))):
        if tags[i].name not in names or (tags[i].tag == 'RGBA' and not tags[i].view):
            tags.remove(i)


def rename(me, old, new):
    tags = me.vertx_tags
    if new in tags:  # left by a layer removed in Blender's own list
        tags.remove(tags.find(new))
    item = tags.get(old)
    if item is not None:
        item.name = new


def mode(me, name):
    """What the tools show of the layer and write into it (see the module docstring): its tag, or '=' and the channel
    shown as a grey."""
    tag = get(me, name)
    if tag == 'A' or tag in VIEWABLE and viewing(me, name):
        return '=' + 'RGBA'[channel(tag)]
    return tag


def channel(tag):
    """The channel a mask (or a view) reads from a layer with this tag: alpha from RGBA and A, else the tag's first."""
    return 3 if 'A' in tag else INDEX[tag[0]]


def _rgb(mode):
    """Indices of the colour channels a mode keeps (not a grey one)."""
    return [INDEX[c] for c in mode if c != 'A']


def shown(rgba, mode):
    """(n, 4) uint8 stored colours -> (n, 4) uint8 whose RGB is what the tools show and match in this mode (alpha 0)."""
    out = np.zeros_like(rgba)
    if mode[0] == '=':
        out[:, :3] = rgba[:, INDEX[mode[1]], None]
    else:
        keep = _rgb(mode)
        out[:, keep] = rgba[:, keep]
    return out


def written(rgb, mode):
    """A colour (3 uint8) -> (4 uint8, channel mask): what to write into a layer in this mode."""
    rgba = np.zeros(4, np.uint8)
    if mode[0] == '=':
        c = INDEX[mode[1]]
        rgba[c] = max(rgb)
        return rgba, tuple(i == c for i in range(4))
    keep = _rgb(mode)
    rgba[keep] = np.array(rgb, np.uint8)[keep]
    return rgba, (*(i in keep for i in range(3)), False)


def written_rows(rgb, mode):
    """`written` for many colours at once: (n, 3) uint8 -> ((n, 4) uint8, channel mask)."""
    out = np.zeros((len(rgb), 4), np.uint8)
    if mode[0] == '=':
        c = INDEX[mode[1]]
        out[:, c] = rgb.max(1)
        return out, tuple(i == c for i in range(4))
    keep = _rgb(mode)
    out[:, keep] = rgb[:, keep]
    return out, (*(i in keep for i in range(3)), False)


def result(rgb, mode):
    """The colour (3 ints) a corner of a layer in this mode shows once `rgb` is written into it."""
    return tuple(shown(written(rgb, mode)[0][None], mode)[0, :3].tolist())


def register():
    bpy.utils.register_class(VertXTag)
    bpy.types.Mesh.vertx_tags = bpy.props.CollectionProperty(type=VertXTag)


def unregister():
    del bpy.types.Mesh.vertx_tags
    bpy.utils.unregister_class(VertXTag)
