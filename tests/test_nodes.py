"""core.nodes: the sRGB encode / decode groups are byte-exact on all 256 values and match the reference curve."""
import numpy as np
import bpy
import vx

nodes = vx.mod("core.nodes")
sk = nodes.sk
N_FACES = 64  # 64 quads = 256 corners, one per byte value


def make_mesh():
    """Quad strip with 256 corners; corner i holds R=i, G=255-i, B=(i*7)%256, A=(i*13+5)%256."""
    me = bpy.data.meshes.new("t")
    verts = [(x, y, 0) for x in range(N_FACES + 1) for y in (0, 1)]
    faces = [(2 * i, 2 * i + 2, 2 * i + 3, 2 * i + 1) for i in range(N_FACES)]
    me.from_pydata(verts, [], faces)
    ob = bpy.data.objects.new("t", me)
    bpy.context.scene.collection.objects.link(ob)
    i = np.arange(256)
    rgba = np.stack([i, 255 - i, (i * 7) % 256, (i * 13 + 5) % 256], 1).astype(np.uint8)
    me.color_attributes.new("Col", 'BYTE_COLOR', 'CORNER')
    me.color_attributes["Col"].data.foreach_set("color_srgb", (rgba / 255).astype(np.float32).ravel())
    return ob, rgba


def read_bytes(me, name="Col"):
    data = me.color_attributes[name].data
    buf = np.empty(len(data) * 4, np.float32)
    data.foreach_get("color_srgb", buf)
    return np.rint(buf.reshape(-1, 4) * 255).astype(np.uint8)


def evaluate(ob):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    out = read_bytes(me)
    ev.to_mesh_clear()
    return out


def run_chain(chain):
    """chain: list of group markers applied to the colour in order; returns (stored, evaluated)."""
    vx.clear_scene()
    ob, _ = make_mesh()
    stored = read_bytes(ob.data)
    g, b, gi, go = nodes.new_tree("chain", [("Geometry", "NodeSocketGeometry")], [("Geometry", "NodeSocketGeometry")])
    col, _ = b.named("Col", 'FLOAT_COLOR')
    for m in chain:
        n = b.group(nodes.srgb_group(m))
        b.con(n.inputs[0], col)
        col = n.outputs[0]
    geo = b.store(gi.outputs[0], "Col", 'BYTE_COLOR', col, 'CORNER')
    b.con(go.inputs[0], geo)
    md = ob.modifiers.new("t", 'NODES')
    md.node_group = g
    return stored, evaluate(ob)


def errors(a, b):
    d = np.abs(a.astype(int) - b.astype(int))
    return int((d > 0).sum()), int(d.max())


def test_encode_decode_exact():
    stored, ev = run_chain([nodes.SRGB_ENCODE, nodes.SRGB_DECODE])
    n, mx = errors(stored, ev)
    print(f"  encode->decode: {n} byte errors, max {mx}")
    assert n == 0


def test_decode_encode_exact():
    stored, ev = run_chain([nodes.SRGB_DECODE, nodes.SRGB_ENCODE])
    n, mx = errors(stored, ev)
    print(f"  decode->encode: {n} byte errors, max {mx}")
    assert n == 0


def test_identity_baseline():
    """No conversion at all: Named Attribute -> Store must already be exact."""
    stored, ev = run_chain([])
    n, _ = errors(stored, ev)
    print(f"  no conversion: {n} byte errors")
    assert n == 0


def test_control_single_conversion_differs():
    """Negative control: the modifier really runs (decode alone must change RGB, not alpha)."""
    stored, ev = run_chain([nodes.SRGB_DECODE])
    assert errors(stored[:, :3], ev[:, :3])[0] > 100
    assert errors(stored[:, 3:], ev[:, 3:])[0] == 0


def test_alpha_survives_mix():
    """Mix Color at 0.5 between two colours on RGB; alpha is split off before and recombined after."""
    vx.clear_scene()
    ob, rgba = make_mesh()
    stored = read_bytes(ob.data)
    g, b, gi, go = nodes.new_tree("mix", [("Geometry", "NodeSocketGeometry")], [("Geometry", "NodeSocketGeometry")])
    col, _ = b.named("Col", 'FLOAT_COLOR')
    sep = b.new("FunctionNodeSeparateColor", mode='RGB')
    b.con(sep.inputs[0], col)
    rgb = b.new("FunctionNodeCombineColor", mode='RGB')
    for i, ch in enumerate(("Red", "Green", "Blue")):
        b.con(rgb.inputs[i], sep.outputs[ch])
    enc = b.group(nodes.srgb_group(nodes.SRGB_ENCODE))
    b.con(enc.inputs[0], rgb.outputs[0])
    mix = b.new("ShaderNodeMix", data_type='RGBA', blend_type='MIX')
    b.con(mix.inputs[0], 0.5)
    b.con(sk(mix.inputs, "A", 'RGBA'), enc.outputs[0])
    sk(mix.inputs, "B", 'RGBA').default_value = (1.0, 0.0, 0.0, 1.0)
    dec = b.group(nodes.srgb_group(nodes.SRGB_DECODE))
    b.con(dec.inputs[0], sk(mix.outputs, None, 'RGBA'))
    sep2 = b.new("FunctionNodeSeparateColor", mode='RGB')
    b.con(sep2.inputs[0], dec.outputs[0])
    out = b.new("FunctionNodeCombineColor", mode='RGB')
    for i, ch in enumerate(("Red", "Green", "Blue")):
        b.con(out.inputs[i], sep2.outputs[ch])
    b.con(out.inputs["Alpha"], sep.outputs["Alpha"])
    b.con(go.inputs[0], b.store(gi.outputs[0], "Col", 'BYTE_COLOR', out.outputs[0], 'CORNER'))
    md = ob.modifiers.new("t", 'NODES')
    md.node_group = g
    ev = evaluate(ob)
    n, mx = errors(stored[:, 3:], ev[:, 3:])
    print(f"  alpha through mix: {n} byte errors, max {mx}")
    assert n == 0
    # sanity: RGB did change (red channel pulled up)
    assert (ev[:, 0] >= stored[:, 0]).all() and (ev[:, 0] != stored[:, 0]).any()


def test_groups_reused_by_marker():
    vx.clear_scene()
    a = nodes.srgb_group(nodes.SRGB_DECODE)
    a.name = "renamed by user"
    assert nodes.srgb_group(nodes.SRGB_DECODE) is a
    assert nodes.srgb_group(nodes.SRGB_ENCODE) is not a
    assert sorted(g.get(nodes.MARKER) for g in bpy.data.node_groups
                  if g.get(nodes.MARKER) in (nodes.SRGB_DECODE, nodes.SRGB_ENCODE)) == [nodes.SRGB_DECODE, nodes.SRGB_ENCODE]



def _srgb_encode_ref(lin):
    return np.where(lin < 0.0031308, lin * 12.92, 1.055 * np.power(lin, 1 / 2.4) - 0.055)


def test_curve_matches_srgb_reference():
    """Each group alone against the IEC 61966-2-1 curve, so a swapped or approximate pair cannot pass."""
    def ref_store(stored, fn):
        # Named Attribute hands out linear floats; Store converts linear back to display bytes.
        dec = lambda d: np.where(d < 0.04045, d / 12.92, np.power((d + 0.055) / 1.055, 2.4))
        lin = dec(stored[:, :3] / 255)
        return np.rint(np.clip(_srgb_encode_ref(np.clip(fn(lin, dec), 0, 1)), 0, 1) * 255).astype(int)
    for kind, fn in ((nodes.SRGB_ENCODE, lambda lin, dec: _srgb_encode_ref(lin)),
                     (nodes.SRGB_DECODE, lambda lin, dec: dec(lin))):
        stored, ev = run_chain([kind])
        d = np.abs(ev[:, :3].astype(int) - ref_store(stored, fn))
        print(f"  {kind}: max difference from reference {d.max()}")
        assert d.max() <= 1, kind
        assert (ev[:, 3] == stored[:, 3]).all()
