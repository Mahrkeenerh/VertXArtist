"""Palette files, RGB only, colour values as shown (sRGB): import .ccb (3ds Max colour clipboard), .gpl (GIMP), .colors
(Unity colour preset library); export .ccb and .gpl. Colour names are kept as they are."""
import os
import re

from ..core import attrs

CCB_HEADER = os.path.join(os.path.dirname(os.path.dirname(__file__)), "ccb_header.txt")  # the 24 lines before the count


def palette_name(path):
    """A palette's name from its file name, as v3.5.3 made it (underscores as spaces)."""
    return os.path.splitext(os.path.basename(path))[0].replace("_", " ")


def file_name(name):
    """The file name offered for a palette: its name, without the characters a file name cannot hold."""
    return re.sub(r'[\\/:*?"<>|]', "_", name)


def read(path):
    """[(name, rgb)] from a palette file. Raises OSError, UnicodeError or ValueError when it cannot be read."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".ccb":
        return read_ccb(path)
    if ext == ".gpl":
        return read_gpl(path)
    if ext == ".colors":
        return read_colors(path)
    raise ValueError(f"Unknown file extension: {ext or path}")


def rgb(parts, scale):
    """The first three numbers of a colour line, divided by `scale`."""
    if len(parts) < 3:
        raise ValueError(f"not a color: {' '.join(parts)}")
    return tuple(float(x) / scale for x in parts[:3])


def read_ccb(path):
    """Lines "r g b a name" (floats 0-1; the name may hold spaces or be empty) after the header and the count."""
    with open(path, encoding="utf-16") as f:
        lines = f.read().splitlines()[25:]
    out = []
    for line in lines:
        parts = line.split(None, 4)
        if parts:
            out.append((parts[4].strip() if len(parts) > 4 else "", rgb(parts, 1.0)))
    return out


def read_gpl(path):
    """Lines "r g b name" (bytes 0-255; the name may hold spaces or be empty), after the header lines; # comments."""
    out = []
    with open(path, encoding="utf-8-sig") as f:  # (a byte-order mark, as Windows editors write, is not text)
        for line in f:
            line = line.strip()
            if not line or line.startswith(("#", "GIMP Palette", "Name:", "Columns:", "Channels:")):
                continue
            parts = line.split(None, 3)
            out.append((parts[3].strip() if len(parts) > 3 else "", rgb(parts, 255)))
    return out


PRESET = re.compile(r"- m_Name: ?(.*)\n\s*m_Color: \{r: ([^,]+), g: ([^,]+), b: ([^,]+), a: [^}]+\}")


def read_colors(path):
    """Unity's preset entries "- m_Name: name" followed by "m_Color: {r: .., g: .., b: .., a: ..}" (floats 0-1),
    after the first nine."""
    with open(path, encoding="utf-8") as f:
        text = f.read().replace("\r\n", "\n")
    presets = PRESET.findall(text)[9:]  # the first nine are the owner's verification samples (as v3.5.3)
    return [(name.strip(), (float(r), float(g), float(b))) for name, r, g, b in presets]


def write_ccb(path, name, colors):
    with open(CCB_HEADER, encoding="utf-8") as f:
        header = f.read()
    with open(path, "w", encoding="utf-16") as out:
        out.write(header)
        out.write(f"{len(colors)}\n")
        for c in colors:
            r, g, b = c.color
            out.write(f"{r:.6f} {g:.6f} {b:.6f} 1.000000 {c.name}\n")


def write_gpl(path, name, colors):
    with open(path, "w", encoding="utf-8") as out:
        out.write(f"GIMP Palette\nName: {name}\nColumns: 0\n")
        for c in colors:
            r, g, b = attrs.to_u8(c.color).tolist()
            out.write(f"{r} {g} {b} {c.name}\n")
