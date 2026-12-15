"""The region a new effect spans, and where a new gradient goes in it.

Region R (world space, base vertex positions, hidden vertices left out, only meshes of the stack receiving the effect):
- Edit Mode, something selected, Selection Only on: the selected vertices of the stack's meshes in Edit Mode;
- Edit Mode, nothing selected or Selection Only off: all vertices of the stack's meshes in Edit Mode;
- Object Mode: the selected meshes of the stack, or all of them when none is selected.
If R has no extent (one vertex), the next wider region is used (the meshes in Edit Mode, then the whole stack).
"""
import numpy as np

from ..core import attrs
from . import members


def _points(obs, selected_only=False):
    """(n, 3) world positions of the visible (and, if asked, selected) vertices of these meshes."""
    out = [np.zeros((0, 3))]
    for ob in obs:
        with attrs.snapshot(ob) as me:
            n = len(me.vertices)
            co, hide, sel = np.empty(n * 3), np.empty(n, bool), np.empty(n, bool)
            me.vertices.foreach_get("co", co)
            me.vertices.foreach_get("hide", hide)
            me.vertices.foreach_get("select", sel)
        keep = ~hide & sel if selected_only else ~hide
        m = np.array(ob.matrix_world)
        out.append(co.reshape(-1, 3)[keep] @ m[:3, :3].T + m[:3, 3])
    return np.concatenate(out)


def region(context, ng, selection_only):
    """(n, 3) world positions of the vertices of R (see the module docstring)."""
    stack = members.members(ng)
    if context.mode == 'EDIT_MESH':
        edited = [ob for ob in stack if ob.mode == 'EDIT']  # (not a linked duplicate of an edited mesh)
        tries = (lambda: _points(edited), lambda: _points(stack))
        if selection_only:
            tries = (lambda: _points(edited, selected_only=True), *tries)
    else:
        chosen = [ob for ob in context.selected_objects if ob in stack]
        tries = (lambda: _points(chosen), lambda: _points(stack))
    for get in tries:
        pts = get()
        if len(pts) and np.ptp(pts, axis=0).max() > 0:
            break
    return pts


def gradient_path(pts):
    """(start, end) of a new gradient over R: along world Z through the middle of R's bounding box, bottom to top;
    along R's longest axis instead when R is flat (Z extent under 1% of the largest)."""
    if not len(pts):
        pts = np.zeros((1, 3))
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    ext = hi - lo
    axis = 2 if ext[2] >= 0.01 * ext.max() else int(np.argmax(ext))
    start, end = (lo + hi) / 2, (lo + hi) / 2
    start[axis], end[axis] = lo[axis], hi[axis]
    if not ext.max():  # nothing has any extent: a unit path upwards
        end[2] += 1.0
    return start, end
