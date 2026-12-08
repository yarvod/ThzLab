"""Draw the ThzLab pixel icon and write it for Windows, macOS and the window.

A sibling of ThzDAQ's icon: the same dark tile and THz lettering, but over an open
lab notebook page (spiral binding, ruled lines, the terahertz chirp written on it
in orange) with a teal "digitized" light where ThzDAQ has its recording light.

Two hand-made grids: 32x32 and a simpler 16x16 for small sizes. Every size is an
integer nearest-neighbour scale of one of them, so pixels stay sharp: 16, 48 from
the small grid; 32, 64, 128, 256, 512, 1024 from the large.

    uv run python assets/make_icon.py

writes assets/thzlab.ico, assets/thzlab.icns, assets/thzlab.png and the PNGs
the application loads (packages/thzlab-gui/src/thzlab_gui/resources/icon/).
"""

import io
import math
import struct
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
RESOURCES = ROOT / "packages/thzlab-gui/src/thzlab_gui/resources/icon"

PALETTE = {
    "K": (14, 14, 14, 255),  # outline
    "B": (38, 38, 38, 255),  # body
    "b": (52, 52, 52, 255),  # body highlight (top edge)
    "P": (222, 214, 194, 255),  # page, warm off-white
    "p": (176, 168, 150, 255),  # page shadow (bottom and right edges)
    "l": (196, 188, 170, 255),  # ruled lines
    "m": (150, 150, 150, 255),  # spiral ring
    "n": (96, 96, 96, 255),  # spiral ring, shaded side
    "h": (24, 24, 24, 255),  # binding hole
    "O": (243, 156, 18, 255),  # accent orange (theme.ACCENT)
    "W": (236, 236, 236, 255),  # lettering
    "C": (32, 201, 176, 255),  # digitized light, teal
    "c": (16, 120, 104, 255),
}

# 3x5 pixel font for the lettering (ThzDAQ's)
GLYPHS = {
    "T": ["WWW", ".W.", ".W.", ".W.", ".W."],
    "H": ["W.W", "W.W", "WWW", "W.W", "W.W"],
    "z": ["....", "WWWW", "..WW", "WW..", "WWWW"],
}


def blank(size):
    return [["." for _ in range(size)] for _ in range(size)]


def body(grid, inset, radius):
    """Rounded square with an outline and a lighter top edge."""
    size = len(grid)
    lo, hi = inset, size - 1 - inset

    def inside(x, y, shrink=0):
        a, b, r = lo + shrink, hi - shrink, max(radius - shrink, 0)
        if not (a <= x <= b and a <= y <= b):
            return False
        cx = min(max(x, a + r), b - r)
        cy = min(max(y, a + r), b - r)
        return (x - cx) ** 2 + (y - cy) ** 2 <= r * r + r * 0.6

    for y in range(size):
        for x in range(size):
            if inside(x, y, 1):
                grid[y][x] = "b" if y == lo + 1 else "B"
            elif inside(x, y):
                grid[y][x] = "K"


def page(grid, x0, y0, x1, y1, rule_step, rule_from):
    """The notebook page: off-white with ruled lines and a shadowed edge."""
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            edge = y == y1 or x == x1
            ruled = y >= rule_from and (y - rule_from) % rule_step == 0
            grid[y][x] = "p" if edge else ("l" if ruled and x > x0 + 1 else "P")


def spiral(grid, x, rows):
    """Rings through holes along the page's left edge: x is the hole's column."""
    for y in rows:
        grid[y][x] = "h"
        grid[y][x - 1] = "m"
        grid[y][x - 2] = "m"
        grid[y + 1][x - 2] = "n"
        grid[y - 1][x - 1] = "m"


def chirp(grid, x0, x1, center, amplitude, cycles_start, cycles_end):
    """A wave whose frequency grows to the right (a terahertz sweep), written by
    hand: a line one pixel thick, each column joined to the last by a staircase."""
    columns = {}
    width = x1 - x0
    for i in range(width * 8 + 1):
        t = i / (width * 8)
        cycles = cycles_start * t + (cycles_end - cycles_start) * t * t / 2
        phase = 2 * math.pi * cycles
        envelope = 0.55 + 0.45 * t  # it grows as well
        x = round(x0 + t * width)
        y = round(center - amplitude * envelope * math.sin(phase))
        columns.setdefault(x, []).append(y)
    previous = None
    for x in sorted(columns):
        ys = columns[x]
        top, bottom = min(ys), max(ys)
        if previous is not None:
            # Reach the last column's end without repeating its row
            if previous < top:
                top = previous + 1
            elif previous > bottom:
                bottom = previous - 1
        for y in range(top, bottom + 1):
            grid[y][x] = "O"
        previous = ys[-1]


def text(grid, word, x, y):
    for glyph_name in word:
        glyph = GLYPHS[glyph_name]
        for dy, row in enumerate(glyph):
            for dx, cell in enumerate(row):
                if cell == "W":
                    grid[y + dy][x + dx] = "W"
        x += len(glyph[0]) + 1


def light(grid, x, y):
    grid[y][x] = "C"
    grid[y][x + 1] = "C"
    grid[y + 1][x] = "c"
    grid[y + 1][x + 1] = "C"


def large():
    grid = blank(32)
    body(grid, inset=1, radius=5)
    text(grid, "THz", 5, 4)
    light(grid, 24, 5)
    page(grid, 7, 11, 27, 28, rule_step=3, rule_from=14)
    spiral(grid, 7, rows=(13, 17, 21, 25))
    chirp(grid, 10, 25, center=20, amplitude=5.0, cycles_start=1.0, cycles_end=3.4)
    return grid


def small():
    grid = blank(16)
    body(grid, inset=0, radius=3)
    page(grid, 4, 4, 13, 13, rule_step=3, rule_from=6)
    for y in (6, 9, 12):
        grid[y][4] = "h"
        grid[y][3] = "m"
    # Too few pixels for the formula: the sweep drawn by hand, every step joined
    sweep = (
        (5, 9), (6, 9), (6, 8), (7, 8), (7, 7), (8, 7), (8, 8), (9, 8), (9, 9),
        (9, 10), (10, 10), (10, 11), (11, 11), (11, 10), (11, 9), (12, 9),
        (12, 8), (12, 7),
    )  # fmt: skip
    for x, y in sweep:
        grid[y][x] = "O"
    grid[2][11] = "C"
    grid[2][12] = "C"
    return grid


def image(grid, scale):
    size = len(grid)
    picture = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    for y, row in enumerate(grid):
        for x, cell in enumerate(row):
            if cell != ".":
                picture.putpixel((x, y), PALETTE[cell])
    return picture.resize((size * scale, size * scale), Image.NEAREST)


def sizes():
    small_grid, large_grid = small(), large()
    return {
        16: image(small_grid, 1),
        "16@2x": image(small_grid, 2),
        32: image(large_grid, 1),
        48: image(small_grid, 3),
        64: image(large_grid, 2),
        128: image(large_grid, 4),
        256: image(large_grid, 8),
        512: image(large_grid, 16),
        1024: image(large_grid, 32),
    }


# macOS icon types: PNG of each point size at 1x and 2x
ICNS_TYPES = (
    (b"icp4", 16), (b"ic11", "16@2x"), (b"icp5", 32), (b"ic12", 64),
    (b"ic07", 128), (b"ic13", 256), (b"ic08", 256), (b"ic14", 512),
    (b"ic09", 512), (b"ic10", 1024),
)  # fmt: skip


def write_icns(path: Path, images) -> None:
    """Every entry written (Pillow leaves out 16 and 32 at 1x, so macOS would
    shrink a larger picture and blur the pixels)."""
    chunks = []
    for kind, size in ICNS_TYPES:
        buffer = io.BytesIO()
        images[size].save(buffer, format="PNG")
        data = buffer.getvalue()
        chunks.append(kind + struct.pack(">I", len(data) + 8) + data)
    body = b"".join(chunks)
    path.write_bytes(b"icns" + struct.pack(">I", len(body) + 8) + body)


def main() -> None:
    images = sizes()
    RESOURCES.mkdir(parents=True, exist_ok=True)
    for size in (16, 32, 48, 64, 128, 256):
        images[size].save(RESOURCES / f"thzlab_{size}.png")
    images[256].save(ASSETS / "thzlab.png")
    # Windows: every size in one .ico, each drawn for its size
    ico_sizes = (16, 32, 48, 64, 128, 256)
    images[256].save(
        ASSETS / "thzlab.ico",
        sizes=[(s, s) for s in ico_sizes],
        append_images=[images[s] for s in ico_sizes if s != 256],
    )
    write_icns(ASSETS / "thzlab.icns", images)
    print("written", ASSETS / "thzlab.ico", ASSETS / "thzlab.icns", RESOURCES)


if __name__ == "__main__":
    main()
