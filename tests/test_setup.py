"""First run: Add Color Layer and Convert, in Edit Mode, on every mesh being edited; panel location preference."""
import bpy
import numpy as np
import vx

table = vx.mod("core.table")
attrs = vx.mod("core.attrs")
ui = vx.mod("ui")
prefs = vx.mod("prefs")


def edit_meshes(n=1, keep=()):
    """n cubes in Edit Mode together (no colour attributes); returns them, active first."""
    bpy.ops.wm.read_homefile(use_empty=True)
    obs = []
    for i in range(n):
        bpy.ops.mesh.primitive_cube_add(location=(3 * i, 0, 0))
        obs.append(bpy.context.active_object)
        obs[-1].name = f"Part{i}"
    for o in obs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = obs[0]
    for o, fn in keep:
        fn(obs[o])
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.context.view_layer.update()
    return obs


def test_add_color_layer_on_every_mesh_and_undo():
    obs = edit_meshes(3, keep=[(2, lambda o: o.data.color_attributes.new("Color", 'BYTE_COLOR', 'CORNER'))])
    assert table.layer_of(obs[0]) is None and bpy.ops.vertx_artist.add_color_layer.poll()
    bpy.ops.ed.undo_push(message="base")
    assert 'FINISHED' in bpy.ops.vertx_artist.add_color_layer()
    bpy.ops.ed.undo_push(message="added")  # background: operators run from Python push no step of their own
    for o in obs:
        cas = o.data.color_attributes
        assert [a.name for a in cas] == ["Color"] and cas.active_color_name == "Color" and cas.render_color_index == 0
        assert (vx.read_u8(o, "Color") == 255).all(), "new layer not white"
        assert o.data.is_editmode
    bpy.context.view_layer.update()
    t = table.get()
    assert [s.layer for s in t.scans.values()] == ["Color"] * 3 and [e.rgb for e in t.entries] == [(255, 255, 255)]
    assert [s for s in vx.shown_swatches()]
    assert not bpy.ops.vertx_artist.add_color_layer.poll()  # the button is gone once there is a layer
    bpy.ops.ed.undo()
    ob = bpy.context.view_layer.objects.active
    assert ob.data.is_editmode and len(ob.data.color_attributes) == 0, "Ctrl+Z did not remove the layer"


def float_point(o):
    a = o.data.color_attributes.new("Paint", 'FLOAT_COLOR', 'POINT')
    rng = np.random.default_rng(len(o.data.vertices))
    lin = rng.random((len(o.data.vertices), 4)).astype(np.float32)
    lin[:, 3] = 0.5
    a.data.foreach_set("color", lin.ravel())
    o.data.color_attributes.active_color = a


def float_corner(o):
    a = o.data.color_attributes.new("Paint", 'FLOAT_COLOR', 'CORNER')
    a.data.foreach_set("color", np.linspace(0, 1, len(o.data.loops) * 4, dtype=np.float32))
    o.data.color_attributes.active_color = a


def byte_point(o):
    a = o.data.color_attributes.new("Paint", 'BYTE_COLOR', 'POINT')
    a.data.foreach_set("color_srgb", np.tile([0.2, 0.4, 0.6, 1.0], len(o.data.vertices)).astype(np.float32))
    o.data.color_attributes.active_color = a


def reference(o):
    """Display bytes per corner, read in Object Mode with plain Python (no add-on code)."""
    me = o.data
    a = me.color_attributes["Paint"]
    vals = [tuple(round(x * 255) for x in a.data[(l.vertex_index if a.domain == 'POINT' else l.index)].color_srgb)
            for l in me.loops]
    return np.array(vals, np.uint8)


def test_convert_in_edit_mode_keeps_colours():
    for make in (float_point, float_corner, byte_point):
        obs = edit_meshes(2, keep=[(0, make), (1, make)])
        bpy.ops.object.mode_set(mode='OBJECT')
        refs = [reference(o) for o in obs]
        bpy.ops.object.mode_set(mode='EDIT')
        assert table.layer_of(obs[0]) is None and bpy.ops.vertx_artist.convert_color_layer.poll()
        bpy.ops.ed.undo_push(message="base")
        assert 'FINISHED' in bpy.ops.vertx_artist.convert_color_layer()
        bpy.ops.ed.undo_push(message="converted")
        for o, ref in zip(obs, refs):
            a = o.data.color_attributes["Paint"]
            assert attrs.usable(a) and o.data.color_attributes.active_color_name == "Paint" and o.data.is_editmode
            got = vx.read_u8(o, "Paint")
            assert np.abs(got.astype(int) - ref).max() <= 1, (make.__name__, np.abs(got.astype(int) - ref).max())
        bpy.context.view_layer.update()
        assert len(table.get().scans) == 2
        bpy.ops.ed.undo()
        ob = bpy.context.view_layer.objects.active
        assert not attrs.usable(ob.data.color_attributes["Paint"]), "Ctrl+Z did not restore the old layer"


def test_convert_keeps_the_render_layer():
    """Converting a layer that is not the render colour (e.g. a mask) leaves the render colour where it was."""
    def two(o):
        o.data.color_attributes.new("Color", 'BYTE_COLOR', 'CORNER')
        float_corner(o)  # "Paint", made active
        o.data.color_attributes.render_color_index = o.data.color_attributes.find("Color")
    obs = edit_meshes(1, keep=[(0, two)])
    assert 'FINISHED' in bpy.ops.vertx_artist.convert_color_layer()
    cas = obs[0].data.color_attributes
    assert cas.active_color_name == "Paint" and attrs.usable(cas["Paint"])
    assert cas[cas.render_color_index].name == "Color", cas[cas.render_color_index].name


def test_panel_location_preference_switches_live():
    p = prefs.get()
    tools = bpy.types.VIEW3D_PT_tools_active
    funcs = lambda: getattr(tools.draw, "_draw_funcs", [])
    assert p.panel_location == 'TOOLS' and ui.draw_tools in funcs()  # v3.5.3 default
    sidebar = lambda: [c.is_registered for c in ui.SIDEBAR]
    assert sidebar() == [False] * 4 and ui.VERTX_PT_preferences.is_registered  # no empty sidebar tab
    p.panel_location = 'NPANEL'
    assert ui.draw_tools not in funcs() and sidebar() == [True] * 4
    p.panel_location = 'TOOLS'
    assert funcs().count(ui.draw_tools) == 1 and sidebar() == [False] * 4
    assert p.object_color_columns == 4 and p.bl_rna.properties["object_color_columns"].hard_min == 2
