"""Draws the program's icon as a Windows .ico file.

The same picture as web/static/icon.svg, in the colours of hirler.works: a dark green
tile with a sound wave of five bars, white with a gold one in the middle and teal ends.
launcher/windows/call-assistant.ico is the output of this file, so the binary in the
repository can be made again: ``python -m local_call_assistant.desktop.icon <file.ico>``.
"""

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

UNITS = 32.0  # the drawing is 32 units wide, as in the SVG
CORNER = 2.5
PAPER = (0x17, 0x1E, 0x1B)
INK = (0xE6, 0xEA, 0xE5)
GOLD = (0xE0, 0xAC, 0x4A)
TEAL = (0x5F, 0xB8, 0xA8)
HALF_STROKE = 1.5
# x, top, bottom of the line in the SVG (its square ends reach half a stroke further), colour.
BARS = ((6.0, 15.5, 16.5, TEAL), (11.0, 11.0, 21.0, INK), (16.0, 7.0, 25.0, GOLD),
        (21.0, 12.0, 20.0, INK), (26.0, 15.5, 16.5, TEAL))
SIZES = (16, 20, 24, 32, 40, 48, 64, 256)
PNG_FROM = 256  # Windows wants plain bitmaps for the small sizes


def pixels(size: int) -> list[tuple[int, int, int, int]]:
    """The picture as rows of (red, green, blue, alpha), top row first."""
    scale = size / UNITS
    result = []
    for row in range(size):
        for column in range(size):
            x, y = (column + 0.5) / scale, (row + 0.5) / scale
            colour: tuple[float, ...] = PAPER
            for bar_x, top, bottom, ink in BARS:
                covered = _covered(_to_bar(x, y, bar_x, top, bottom) * scale)
                colour = tuple(c + (i - c) * covered for c, i in zip(colour, ink))
            square = _covered(_to_square(x, y) * scale)
            result.append((*(round(c) for c in colour), round(255 * square)))
    return result


def _covered(distance: float) -> float:
    """How much of a pixel is inside a shape whose edge is this far away (in pixels)."""
    return min(1.0, max(0.0, 0.5 - distance))


def _to_square(x: float, y: float) -> float:
    """Distance to the rounded square; negative inside."""
    half = UNITS / 2
    dx, dy = abs(x - half) - (half - CORNER), abs(y - half) - (half - CORNER)
    outside = (max(dx, 0.0) ** 2 + max(dy, 0.0) ** 2) ** 0.5
    return outside + min(max(dx, dy), 0.0) - CORNER


def _to_bar(x: float, y: float, bar_x: float, top: float, bottom: float) -> float:
    """Distance to an upright bar with square ends; negative inside."""
    dx = abs(x - bar_x) - HALF_STROKE
    dy = abs(y - (top + bottom) / 2) - ((bottom - top) / 2 + HALF_STROKE)
    outside = (max(dx, 0.0) ** 2 + max(dy, 0.0) ** 2) ** 0.5
    return outside + min(max(dx, dy), 0.0)


def png(size: int) -> bytes:
    picture = pixels(size)
    rows = b"".join(b"\x00" + b"".join(bytes(p) for p in picture[r * size:(r + 1) * size])
                    for r in range(size))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))


def bitmap(size: int) -> bytes:
    """The picture the way an .ico stores small sizes: bottom row first, blue first."""
    picture = pixels(size)
    header = struct.pack("<IiiHHIIiiII", 40, size, 2 * size, 1, 32, 0, 0, 0, 0, 0, 0)
    colour = b"".join(bytes((b, g, r, a)) for row in reversed(range(size))
                      for r, g, b, a in picture[row * size:(row + 1) * size])
    mask = bytes(((size + 31) // 32) * 4) * size  # unused: the alpha above decides
    return header + colour + mask


def ico(sizes: tuple[int, ...] = SIZES) -> bytes:
    pictures = [png(size) if size >= PNG_FROM else bitmap(size) for size in sizes]
    offset = 6 + 16 * len(sizes)
    entries = b""
    for size, picture in zip(sizes, pictures):
        entries += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32,
                               len(picture), offset)
        offset += len(picture)
    return struct.pack("<HHH", 0, 1, len(sizes)) + entries + b"".join(pictures)


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if len(arguments) != 1:
        print("usage: python -m local_call_assistant.desktop.icon <file.ico>", file=sys.stderr)
        return 2
    Path(arguments[0]).write_bytes(ico())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
