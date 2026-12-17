"""The "Color Palettes" block, laid out as v3.5.3: one box per palette (name, its colours, Import / Export / Remove and
the move arrows), then Import Palette / Create Palette. Colours show as a list with names (Color Grid Columns 1) or a
grid of swatches; each has a check mark that applies it as Set Color does (greyed out where Set Color cannot act)."""
import bpy

from .. import prefs
from ..colors.ops import VERTX_OT_set_color
from ..palettes import model


def tick(layout, palette, index, enabled):
    """Greyed out by the panel, which asks once per draw whether Set Color can act: an operator poll would ask once per
    check mark, each time a walk over the scene's objects when nothing is usable."""
    col = layout.column(align=True)
    col.enabled = enabled
    op = col.operator("vertx_artist.palette_apply", text="", icon='CHECKMARK')
    op.palette, op.index = palette.name, index


class VERTX_UL_palette(bpy.types.UIList):
    can = False  # set by the panel draw

    def draw_item(self, context, layout, data, item, icon, active_data, active_prop, index, flt_flag):
        layout.prop(item, "name", text="", emboss=False)
        row = layout.row(align=True)
        row.prop(item, "color", text="")
        tick(row, data.id_data, index, self.can)


def op(layout, idname, palette, text="", icon='NONE', **props):
    o = layout.operator(idname, text=text, icon=icon)
    o.palette = palette.name
    for k, v in props.items():
        setattr(o, k, v)


def draw_list(box, p):
    """Color Grid Columns 1: the list with names, and add / remove / move up / down beside it."""
    v = p.vertx
    n = len(v.colors)
    row = box.row()
    row.template_list("VERTX_UL_palette", str(p.session_uid), v, "colors", v, "index")  # (own scroll state each)
    col = row.column()
    sub = col.column(align=True)
    op(sub, "vertx_artist.add_palette_color", p, icon='ADD')
    r = sub.row(align=True)
    r.enabled = n != 0
    op(r, "vertx_artist.remove_palette_color", p, icon='REMOVE')
    col.separator(factor=0.25)
    sub = col.column(align=True)
    r = sub.row(align=True)
    r.enabled = n != 0 and v.index != 0
    op(r, "vertx_artist.move_palette_color", p, icon='TRIA_UP', direction=-1)
    r = sub.row(align=True)
    r.enabled = n != 0 and v.index != n - 1
    op(r, "vertx_artist.move_palette_color", p, icon='TRIA_DOWN', direction=1)


def draw_palettes(layout, context):
    pr = prefs.get()
    can = VERTX_UL_palette.can = VERTX_OT_set_color.poll(context)
    pals = model.palettes()
    outer = layout.grid_flow(columns=pr.palette_grid_columns, row_major=True, even_columns=False, even_rows=False,
                             align=False)
    for k, p in enumerate(pals):
        box = outer.box()
        row = box.row()
        row.alignment = 'LEFT'
        o = row.operator("vertx_artist.rename_palette", text=p.name, icon='COLOR', emboss=False, translate=False)
        o.palette = p.name
        if pr.color_grid_columns != 1:
            grid = box.grid_flow(columns=pr.color_grid_columns, row_major=True, even_columns=False, even_rows=False,
                                 align=False)
            for i, c in enumerate(p.vertx.colors):
                row = grid.row(align=True)
                row.prop(c, "color", text="")
                tick(row, p, i, can)
        else:
            draw_list(box, p)
        row = box.row(align=True)
        op(row, "vertx_artist.import_palette", p, text="Import", icon='IMPORT')
        r = row.row(align=True)
        r.enabled = len(p.vertx.colors) != 0
        op(r, "vertx_artist.export_palettes", p, text="Export", icon='EXPORT')
        op(row, "vertx_artist.remove_palette", p, text="Remove", icon='TRASH')
        row.separator(factor=0.25)
        arrows = row.row(align=True)
        r = arrows.row(align=True)
        r.enabled = k != 0
        op(r, "vertx_artist.move_palette", p, icon='TRIA_UP', direction=-1)
        r = arrows.row(align=True)
        r.enabled = k != len(pals) - 1
        op(r, "vertx_artist.move_palette", p, icon='TRIA_DOWN', direction=1)
    row = layout.row(align=True)
    row.operator("vertx_artist.import_palette", text="Import Palette", icon='IMPORT')
    row.operator("vertx_artist.create_palette", text="Create Palette", icon='ADD')
