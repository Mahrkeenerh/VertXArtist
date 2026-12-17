"""Enable / disable / re-enable leaves no handlers, timers or WindowManager properties behind."""
import os

import addon_utils
import bpy
import vx

PKG = os.environ["VX_PKG"]


def leftovers():
    out = []
    for name in dir(bpy.app.handlers):
        lst = getattr(bpy.app.handlers, name)
        if isinstance(lst, list):
            out += [f"{name}:{f.__name__}" for f in lst if getattr(f, "__name__", "").startswith("vertx")]
    return out


def state():
    table, undo = vx.mod("core.table"), vx.mod("core.undo")
    return dict(
        handlers=leftovers(),
        timers=[n for n, f in (("rescan", table._debounce._timer), ("undo", undo._push))
                if bpy.app.timers.is_registered(f)],
        wm=[n for n in ("vertx_swatches", "vertx_settings") if hasattr(bpy.types.WindowManager, n)],
        props=[f"{t.__name__}.{n}" for t, n in ((bpy.types.Object, "vertx_gradient"), (bpy.types.NodeTree, "vertx_stack"),
                                                (bpy.types.Collection, "vertx_stack"), (bpy.types.Palette, "vertx"))
               if hasattr(t, n)],
        idprops=[k for k in bpy.context.window_manager.keys() if k.startswith("vertx")],
        tool_region=[f.__name__ for f in getattr(bpy.types.VIEW3D_PT_tools_active.draw, "_draw_funcs", [])
                     if f.__module__.startswith(os.environ["VX_PKG"])],
        classes=[n for n in ALWAYS + SIDEBAR
                 for base in (bpy.types.Panel, bpy.types.Operator, bpy.types.PropertyGroup, bpy.types.AddonPreferences)
                 if base.bl_rna_get_subclass_py(n) is not None],
    )


ALWAYS = ("VERTX_ARTIST_OT_set_color", "VERTX_ARTIST_OT_select_by_color", "VERTX_ARTIST_OT_adjust_hsv",
          "VERTX_ARTIST_OT_add_color_layer", "VERTX_ARTIST_OT_convert_color_layer", "VertXSwatch", "VertXSettings",
          "VertXPreferences", "VERTX_PT_preferences", "VERTX_ARTIST_OT_stack_create", "VERTX_ARTIST_OT_effect_add",
          "VERTX_ARTIST_OT_stop_add", "VertXEffect", "VertXStack", "VertXGradient", "VERTX_PT_effects",
          "VERTX_ARTIST_OT_create_palette", "VERTX_ARTIST_OT_palette_apply", "VERTX_ARTIST_OT_export_palette",
          "VertXPaletteColor", "VertXPalette")
SIDEBAR = ("VERTX_PT_header", "VERTX_PT_palettes", "VERTX_PT_hsv", "VERTX_PT_object_colors")


def test_enable_disable_cycles():
    """Disabled in Edit Mode, with a live swatch session and every timer armed; in both panel locations."""
    for location in ('TOOLS', 'NPANEL', 'TOOLS'):
        vx.mod("prefs").get().panel_location = location
        bpy.ops.wm.open_mainfile(filepath=vx.ROOT + "/docu/crocodile_demo.blend", load_ui=False)  # Edit Mode
        table, live = vx.mod("core.table"), vx.mod("colors.live")
        bpy.context.view_layer.update()
        table.get()
        s = state()
        assert len(s["handlers"]) == 7 and s["wm"] == ["vertx_swatches", "vertx_settings"] and len(s["props"]) == 4, s
        if location == 'TOOLS':  # the tool region's draw function, no sidebar panels
            assert s["tool_region"] == ["draw_tools"] and s["classes"] == list(ALWAYS), s
        else:
            assert s["tool_region"] == [] and s["classes"] == list(ALWAYS + SIDEBAR), s
        bpy.context.window_manager.vertx_swatches[1].color = (0.3, 0.2, 0.1)  # live session + undo timer
        table.mark_selection()
        assert live._session is not None and state()["timers"] == ["rescan", "undo"]
        addon_utils.disable(PKG, default_set=False)
        s = state()
        assert s == dict(handlers=[], timers=[], wm=[], props=[], idprops=[], tool_region=[], classes=[]), s
        assert addon_utils.enable(PKG, default_set=False) is not None
    assert len(state()["handlers"]) == 7, state()
    vx.mod("core.table").get()  # works again after the cycles
    assert len([s for s in vx.shown_swatches()]) == 7


def test_disabling_ends_a_preview():
    """A Reduce Colors Preview left on would stay on the model with no button to turn it off."""
    bpy.ops.wm.open_mainfile(filepath=vx.ROOT + "/docu/crocodile_demo.blend", load_ui=False)
    bpy.ops.object.mode_set(mode='OBJECT')
    vx.activate(bpy.data.objects["Crocodile Ce 6/8"])
    vx.mod("core.table").get()
    assert bpy.ops.vertx_artist.reduce_preview(mode='CLUSTER') == {'FINISHED'}
    name = vx.mod("reduce.preview").NAME
    assert any(md.name == name for ob in bpy.data.objects for md in ob.modifiers)
    addon_utils.disable(PKG, default_set=False)
    assert not any(md.name == name for ob in bpy.data.objects for md in ob.modifiers)
    assert name not in bpy.data.node_groups
    assert addon_utils.enable(PKG, default_set=False) is not None
