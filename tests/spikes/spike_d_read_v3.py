"""Spike D: read v3.5.3 `vrtxa_*` data from a .blend WITHOUT the old add-on registered.

Run (from repo root):
    blender -b --factory-startup --python tests/spikes/spike_d_read_v3.py -- [file.blend] [expected.json]
Defaults: tests/fixtures/v353_fixture.blend + its .json.  With a file that has no JSON
(e.g. docu/crocodile_demo.blend) it just prints what was read.
Add `--resave` to also save a copy to a temp dir, reopen it and re-read (survival check).
"""
import json
import os
import sys
import tempfile

sys.dont_write_bytecode = True
import bpy  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

# --- v3.5.3 enum item orders (index stored in the file == position in these lists) ---------------
CHANNELS = ["RGBA", "RGB", "R", "G", "B", "A", "RG", "RB", "GB"]
BLEND_TYPES = ["Mix", "Darken", "Multiply", "Color Burn", "Lighten", "Screen", "Color Dodge", "Add",
               "Overlay", "Soft Light", "Linear Light", "Difference", "Subtract", "Divide", "Hue",
               "Saturation", "Color", "Value"]
TRANSFORMATIONS_VISIBLE = ["All", "Only Visible"]


def raw_props(idb):
    """The stored `bpy.props` values of an ID as a PropertyGroup-like mapping, or None.

    5.x: values of RNA-defined props live in the "system properties". Files saved by <= 4.5
    (and 5.0 in some cases) additionally still carry them as regular custom props (idb["x"]);
    use that as fallback only.
    """
    sp = idb.bl_system_properties_get()          # None when the ID has no such data
    if sp is not None and any(k.startswith("vrtxa_") for k in sp.keys()):
        return sp
    return idb if any(k.startswith("vrtxa_") for k in idb.keys()) else None


def plain(v):
    """IDPropertyGroup / IDPropertyArray / list-of-groups -> plain python."""
    if hasattr(v, "to_dict"):
        return v.to_dict()
    if hasattr(v, "to_list"):
        return v.to_list()
    if isinstance(v, list):
        return [plain(x) for x in v]
    return v


def read_collection(raw, key):
    return [g.to_dict() for g in raw.get(key, [])]    # missing key == empty collection


def read_object(ob):
    raw = raw_props(ob)
    if raw is None:
        return None
    attrs = [a.name for a in ob.data.color_attributes] if ob.type == 'MESH' else []
    out = {"name": ob.name, "color_attributes": attrs}

    out["vrtxa_layers"] = [{"name": d.get("name", ""), "channels": CHANNELS[d.get("channels", 0)]}
                           for d in read_collection(raw, "vrtxa_layers")]

    stacks = read_collection(raw, "vrtxa_modification_stacks")
    # dynamic enums: stored int = index into the item list that existed at save time
    #   base_layer  -> [color attribute names]            (items_to_enum(*color_attributes))
    #   blend_layer -> ['flat color', *color attribute names]
    #   vrtxa_modification_stack_enum -> ['None', *stack names]
    def attr(i, offset=0):
        i -= offset
        return attrs[i] if 0 <= i < len(attrs) else None   # None -> stale / unresolvable
    res = []
    for s in stacks:
        mods = []
        for m in s.get("modifications", []):
            bl = m.get("blend_layer", 0)
            mods.append({"node_name": m.get("node_name", ""), "input_node_name": m.get("input_node_name", ""),
                         "blend_type": BLEND_TYPES[m.get("blend_type", 0)],
                         "blend_layer": "flat color" if bl == 0 else attr(bl, 1),
                         "blend_color": list(m.get("blend_color", (1.0, 1.0, 1.0))),   # default white
                         "factor": m.get("factor", 0.5),                                 # default 0.5
                         "include": bool(m.get("include", 1))})                          # default True
        res.append({"name": s.get("name", ""), "base_layer": attr(s.get("base_layer", 0)) if attrs else None,
                    "index": s.get("index", 0), "modifications": mods})
    out["vrtxa_modification_stacks"] = res
    e = raw.get("vrtxa_modification_stack_enum", 0)
    names = ["None"] + [s["name"] for s in res]
    out["vrtxa_modification_stack_enum"] = names[e] if e < len(names) else None
    return out


def read_scene(sc):
    raw = raw_props(sc)
    if raw is None:
        return None
    g = lambda k, d: plain(raw[k]) if k in raw.keys() else d   # missing key == property default
    return {
        "vrtxa_enable_editing": bool(g("vrtxa_enable_editing", 0)),
        "vrtxa_neg_axis": g("vrtxa_neg_axis", 0.0), "vrtxa_pos_axis": g("vrtxa_pos_axis", 1.0),
        "vrtxa_static_color": list(g("vrtxa_static_color", [0.0, 0.0, 0.0])),
        "vrtxa_hue_change": g("vrtxa_hue_change", 1), "vrtxa_saturation_change": g("vrtxa_saturation_change", 1),
        "vrtxa_value_change": g("vrtxa_value_change", 1),
        "vrtxa_show_object_colors": bool(g("vrtxa_show_object_colors", 1)),
        "vrtxa_active_color_index": g("vrtxa_active_color_index", 0),
        "vrtxa_object_colors_index": g("vrtxa_object_colors_index", 0),
        "vrtxa_transformations_visible_enum": TRANSFORMATIONS_VISIBLE[g("vrtxa_transformations_visible_enum", 0)],
        "vrtxa_object_colors": [{"color": list(d.get("color", (0, 0, 0))), "index": d.get("index", 0)}
                                for d in read_collection(raw, "vrtxa_object_colors")],
        "vrtxa_palettes": [{"name": p.get("name", ""), "index": p.get("index", 0),
                            "palette_colors": [{"name": c.get("name", "Color"), "color": list(c.get("color", (0, 0, 0)))}
                                               for c in p.get("palette_colors", [])]}
                           for p in read_collection(raw, "vrtxa_palettes")],
    }


def read_all():
    return {"objects": {ob.name: read_object(ob) for ob in bpy.data.objects if read_object(ob)},
            "scenes": {sc.name: read_scene(sc) for sc in bpy.data.scenes if read_scene(sc)}}


def close(a, b):
    if isinstance(a, float) or isinstance(b, float):
        return abs(a - b) < 1e-5
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(close(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(close(a[k], b[k]) for k in a)
    return a == b


def compare(read, exp):
    bad = 0
    ob = read["objects"].get(exp["object"]["name"])
    sc = next(iter(read["scenes"].values()), None)
    for label, got, want in (("object", ob, exp["object"]), ("scene", sc, exp["scene"])):
        if got is None:
            print("FAIL %s: nothing read" % label); bad += 1; continue
        for k, v in want.items():
            if k == "name":
                continue
            ok = close(got.get(k), v)
            if not ok:
                bad += 1
                print("FAIL %s.%s\n   got  %r\n   want %r" % (label, k, got.get(k), v))
    return bad


def main():
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    resave = "--resave" in args
    args = [a for a in args if a != "--resave"]
    path = args[0] if args else os.path.join(ROOT, "tests", "fixtures", "v353_fixture.blend")
    jpath = args[1] if len(args) > 1 else path + ".json"
    if bpy.data.filepath != path:
        bpy.ops.wm.open_mainfile(filepath=path)
    print("opened", path, "saved by", bpy.data.version, "running", bpy.app.version_string)
    assert not hasattr(bpy.types.Object, "vrtxa_layers"), "old add-on must NOT be registered"
    read = read_all()
    if not os.path.exists(jpath):
        print(json.dumps(read, indent=1)[:6000]); return
    exp = json.load(open(jpath))
    bad = compare(read, exp)
    if resave:
        tmp = os.path.join(tempfile.mkdtemp(), "resaved.blend")
        bpy.ops.wm.save_as_mainfile(filepath=tmp, copy=True)
        bpy.ops.wm.open_mainfile(filepath=tmp)
        print("re-opened resaved copy")
        bad += compare(read_all(), exp)
    print("RESULT:", "ALL OK" if not bad else "%d MISMATCH(ES)" % bad)
    if bad:
        sys.exit(1)


main()
