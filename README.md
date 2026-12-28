![Blender](https://img.shields.io/badge/blender%205.2%20+-%23F5792A.svg?style=for-the-badge&logo=blender&logoColor=white)

![VertX Artist Banner](/gallery/banner_21-9.png)

Color whole models with vertex colors: live gradients and effects, masks, palettes and one-click color cleanup. No UVs, no textures.

| [Superhive (Blender Market)](https://blendermarket.com/products/vertx-artist-vertex-painting-tools) | [Download](https://github.com/Mahrkeenerh/VertXArtist/releases/latest/download/vertx_artist.zip) |
| - | - |

![One plane, four liveries](/docu/hero.webp)

**Version 4.0 needs Blender 5.2 or newer.** On an older Blender, use [version 3.5.3](https://github.com/Mahrkeenerh/VertXArtist/releases).


# Installation

**Upgrading from 3.5 or older? Remove the old VertX Artist first** (Preferences > Add-ons), then restart Blender. Version 4.0 does not replace it, and the two do not work side by side.

1. Download the .zip file (do not unpack it)
2. In Blender: Edit > Preferences > Add-ons > arrow in the top right corner > Install from Disk
3. Select the .zip file

The color tools are in the left toolbar of the 3D View (press `T`), in Object Mode and Edit Mode. You can move them to the sidebar (`N`) in the preferences, behind the gear.
**Color Layers** and **Effects** are in Properties > Object Data.

To see vertex colors in Solid view, set Viewport Shading > Color to **Attribute**.


# Gradients

Shade a whole model with one gradient, without touching its colors. Your model keeps its few clean colors instead of ending up with millions of shades.

![Gradients](/docu/gradients.webp)

- A gradient follows a path in the viewport. Move, extrude or bend the path like any mesh, and the colors follow live
- One gradient runs across every mesh in the collection
- Up to 32 color stops, along a straight, smooth or rounded path
- Works on a selection too


# Effects

Stack gradients, solid colors and color layers over your model. Your own colors stay untouched underneath.

![Effects](/docu/effects.webp)

- Reorder, hide, rename and mask every effect, with its own blend mode and strength
- Set a mask straight from your selection
- Aim an effect at single channels, or at alpha for fades
- Copy a whole stack to another collection
- **Bake** writes the result into a new layer, ready for export. The original layer and the effects stay

If some effects are hidden, Bake asks whether to include them. Pick **Only Visible** to get what you see.


# Object Colors

Every color of the selected objects, in one list. Change one, and it changes everywhere.

![Object Colors](/docu/object_colors.webp)

- Recolor any color live, on several objects at once
- Click the arrow next to a color to select everything that has it, Shift+click to add another color
- Shift hue, saturation and value of the selection with **HSV Adjust**, so light and dark shades stay related


# Palettes

Keep your colors at hand and apply them with one click.

![Palettes](/docu/palettes.webp)

- Drag a palette color onto an Object Color to replace it everywhere
- Or select some faces and click the check mark next to a color
- Import .gpl (GIMP), .ccb (3ds Max) and .colors (Unity)
- Export .gpl and .ccb
- Palettes are saved inside your .blend file


# Color Layers

Keep colors, masks and game data side by side on the same mesh.

![Color Layers](/docu/color_layers.webp)

- Tag a layer with the channels it uses (such as RGB, R or A), and the color tools leave the other channels alone
- View a single channel, or alpha, in grey
- Pack channels from several layers into one, for example roughness, metallic and AO


# Reduce Colors

Turn thousands of colors back into a handful.

![Reduce Colors](/docu/reduce_colors.webp)

- **Clean Up** merges colors that are almost the same
- **Flatten** removes shading and keeps the main colors
- **Auto** groups similar colors, shading included
- **Manual** lets you choose how many colors remain, with a live preview
- **Show Color Space** displays all your colors as points in an RGB cube or HSV cylinder


# Upgrading from 3.5

Your painted colors open as they are. Files made with 3.5 show a red **Upgrade v3.5 File** button in the VertX Artist panel. It brings over your palettes and channel settings. Save a copy of the file first.

- Old color transformation stacks are not carried over. Apply them in 3.5 before you upgrade
- Old alpha layers become real alpha. If a material read such a layer as a color, switch it to the layer's alpha
- **Refresh** and **Checkpoint** are gone: colors refresh by themselves, and undo covers color changes
- The eyedropper and the pie menu are gone. Use the eyedropper built into Blender's color picker


# Known Issues

- In Blender 5.2 and 5.3, undoing right after you delete a gradient or an effect can, in rare cases, crash Blender. This is a [Blender bug](https://projects.blender.org/blender/blender/issues/167406), fixed in Blender 5.4. Save before large changes to your effects.


# Support

**Questions? Issues? Feature ideas?** → [GitHub Issues](https://github.com/Mahrkeenerh/VertXArtist/issues)
