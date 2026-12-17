"""The "Reduce Colors" block: in the tool region its title folds it (folded by default, a preference: kept across files
and sessions; folded it costs nothing); the sidebar panel folds natively. The three one-click presets, then Manual
(folded by default): the RGB / HSV switch, Separate Greys with its limit, one compression slider per axis with its
midpoint beside it, Apply with its Preview, a row each for the colors and the greys (on / off, Auto or a number,
"before -> after"), Cluster with its Preview, and the Color Space buttons. In Edit Mode with the Color Space shown,
the number of colors selected (Set Color colours them), or Enable Color Selection while the points cannot be selected
yet. Rows keep their place while a slider is dragged."""
from .. import prefs
from ..core import table
from ..reduce import model, preview, view


def shown(context):
    """The block is drawn while the tools can act, and while a Color Space is shown (so it can be removed)."""
    return table.usable_in(context) or view.shown()


def _preview(layout, what):
    layout.operator("vertx_artist.reduce_preview", text="Preview", icon='HIDE_OFF',
                    depress=preview.mode() == what).mode = what


def _set_row(layout, s, on, auto, count, numbers):
    """A set's row: [x] Name | Auto, number | before -> after."""
    split = layout.split(factor=0.34)
    split.prop(s, on)
    right = split.split(factor=0.5)
    row = right.row(align=True)
    row.active = getattr(s, on)
    row.prop(s, auto, toggle=True)
    sub = row.row(align=True)
    sub.active = not getattr(s, auto)
    sub.prop(s, count, text="")
    right.label(text=f"{numbers[0]:,} -> {numbers[1]:,}" if numbers else "-")


def draw_reduce(layout, context, title=True):
    wm = context.window_manager
    s = context.scene.vertx_reduce
    if title:
        p = prefs.get()
        row = layout.row()
        row.alignment = 'LEFT'
        row.prop(p, "reduce_open", emboss=False, icon='DOWNARROW_HLT' if p.reduce_open else 'RIGHTARROW')
        if not p.reduce_open:
            return
    row = layout.row(align=True)
    row.operator("vertx_artist.reduce_clean_up")
    row.operator("vertx_artist.reduce_flatten")
    row.operator("vertx_artist.reduce_auto")
    row = layout.row()
    row.alignment = 'LEFT'
    row.prop(wm, "vertx_reduce_manual", emboss=False, icon='DOWNARROW_HLT' if wm.vertx_reduce_manual else 'RIGHTARROW')
    if not wm.vertx_reduce_manual:
        return
    layout.row().prop(s, "space", expand=True)
    split = layout.split(factor=0.5)
    split.prop(s, "separate_greys")
    sub = split.row()
    sub.enabled = s.separate_greys
    sub.prop(s, "grey_limit", slider=True)
    t = table.peek()
    sets = model.summary(t, s) if t is not None else None  # (first: Hue shows the most used hue it finds)
    col = layout.column(align=True)
    for axis in s.axes():
        row = col.split(factor=0.55, align=True)
        row.prop(s, axis, slider=True)
        row.prop(s, f"{axis}_mid", slider=True)
    row = layout.row(align=True)
    row.operator("vertx_artist.reduce_apply")
    _preview(row, 'APPLY')
    col = layout.column()
    _set_row(col, s, "colors", "color_auto", "color_count", sets and sets[0])
    sub = col.column()
    sub.enabled = s.separate_greys
    _set_row(sub, s, "greys", "grey_auto", "grey_count", s.separate_greys and sets and sets[1])
    row = layout.row(align=True)
    row.operator("vertx_artist.reduce_cluster")
    _preview(row, 'CLUSTER')
    row = layout.row(align=True)
    row.operator("vertx_artist.color_space", icon='POINTCLOUD_DATA', depress=view.shown())
    row.prop(s, "show_groups", text="", icon='STICKY_UVS_LOC')
    on = view.shown() and view.isolated(context.window, context.area)
    row.operator("vertx_artist.color_space_view", text="", icon='VIEW3D', depress=on)
    if context.mode == 'EDIT_MESH' and view.shown():
        if view.joined():
            layout.label(text=f"{view.picked_count():,} of {len(view.mesh().get('vx_keys', ())):,} colors selected")
        else:
            layout.operator("vertx_artist.reduce_select_points", icon='RESTRICT_SELECT_OFF')
