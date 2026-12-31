"""Encode a large PNG from bounded, overlapping SVG renders."""

import struct
import zlib
from typing import BinaryIO
from xml.etree import ElementTree as ET

from ...evaluation._svg import render_svg

# The renderer gives every clipped or translucent group a layer of up to 25 times
# the canvas when its artwork extends past it. One million pixels keeps nested
# layers inside the worker's address-space cap.
STRIP_PIXELS = 1_000_000
_SVG = "{http://www.w3.org/2000/svg}"


def _chunk(output: BinaryIO, kind: bytes, data: bytes) -> None:
    output.write(struct.pack(">I", len(data)))
    output.write(kind)
    output.write(data)
    output.write(struct.pack(">I", zlib.crc32(data, zlib.crc32(kind))))


def drop_viewport_clip(root: ET.Element) -> None:
    """Remove top-level clips that only repeat the edges of the SVG viewport.

    The canvas already cuts there, and the renderer would otherwise allocate a
    layer for all the artwork outside it.
    """
    left, top, width, height = _view_box(root)
    covering = set()
    for clip in root.iter(_SVG + "clipPath"):
        if len(clip) != 1 or clip[0].tag != _SVG + "rect":
            continue
        rect = clip[0]
        if clip.attrib.keys() - {"id"} or rect.attrib.keys() - {
            "x",
            "y",
            "width",
            "height",
        }:
            continue
        try:
            x, y = float(rect.get("x", 0)), float(rect.get("y", 0))
            right, bottom = (
                x + float(rect.get("width", 0)),
                y + float(rect.get("height", 0)),
            )
        except ValueError:
            continue
        if x <= left and y <= top and right >= left + width and bottom >= top + height:
            covering.add(f"url(#{clip.get('id')})")
    for group in root.findall(_SVG + "g"):
        if group.get("clip-path") in covering and "transform" not in group.attrib:
            del group.attrib["clip-path"]


def _view_box(root: ET.Element) -> tuple[float, float, float, float]:
    left, top, width, height = map(
        float, root.attrib["viewBox"].replace(",", " ").split()
    )
    return left, top, width, height


def write_striped_png(
    output: BinaryIO,
    svg: ET.Element,
    size: tuple[int, int],
    dpi: int,
    box: tuple[int, int, int, int] | None = None,
) -> None:
    """Write a transparent page of `size` with `svg` filling `box` (x, y, w, h)."""
    page_width, page_height = size
    x, y, width, height = box or (0, 0, page_width, page_height)
    left, top, view_width, view_height = _view_box(svg)
    output.write(b"\x89PNG\r\n\x1a\n")
    _chunk(
        output,
        b"IHDR",
        struct.pack(">IIBBBBB", page_width, page_height, 8, 6, 0, 0, 0),
    )
    density = round(dpi / 0.0254)
    _chunk(output, b"pHYs", struct.pack(">IIB", density, density, 1))
    compressor = zlib.compressobj(level=3)

    def write_row(row: bytes) -> None:
        encoded = compressor.compress(row)
        if encoded:
            _chunk(output, b"IDAT", encoded)

    # Each row starts with its filter type, always "none".
    blank = bytes(1 + page_width * 4)
    before, after = bytes(1 + x * 4), bytes((page_width - x - width) * 4)
    for _ in range(y):
        write_row(blank)
    rows = max(1, STRIP_PIXELS // width)
    stride = width * 4
    for first in range(0, height, rows):
        end = min(first + rows, height)
        # Rows on either side of the strip let the renderer antialias through
        # strip boundaries. Encode only the middle rows.
        start, stop = max(first - 8, 0), min(end + 8, height)
        count = stop - start
        svg.set(
            "viewBox",
            f"{left!r} {top + start * view_height / height!r} "
            f"{view_width!r} {count * view_height / height!r}",
        )
        raw = memoryview(render_svg(svg, (width, count)).tobytes())
        for row in range(first - start, end - start):
            write_row(b"".join((before, raw[row * stride : (row + 1) * stride], after)))
    for _ in range(page_height - y - height):
        write_row(blank)
    _chunk(output, b"IDAT", compressor.flush())
    _chunk(output, b"IEND", b"")
