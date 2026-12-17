'''
This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program.  If not, see <http://www.gnu.org/licenses/>.
'''

import bpy

from . import colors, gradients, layers, migrate, palettes, prefs, reduce, stack, ui
from .core import table, undo, watch


# Order: services, preferences, colour tools, gradients, stacks, layers, palettes, Reduce Colors, the upgrade of v3.5
# files, then the UI that reads them all.
def register():
    watch.register()
    undo.register()
    table.register()
    for cls in prefs.classes:
        bpy.utils.register_class(cls)
    colors.register()
    gradients.register()
    stack.register()
    layers.register()
    palettes.register()
    reduce.register()
    migrate.register()
    ui.register()


def unregister():
    ui.unregister()
    migrate.unregister()
    reduce.unregister()
    palettes.unregister()
    layers.unregister()
    stack.unregister()
    gradients.unregister()
    colors.unregister()
    for cls in reversed(prefs.classes):
        bpy.utils.unregister_class(cls)
    table.unregister()
    undo.unregister()
    watch.unregister()
