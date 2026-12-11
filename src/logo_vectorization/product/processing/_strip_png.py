"""Encode a large PNG from bounded, overlapping SVG renders."""

import struct
import zlib
from typing import BinaryIO
from xml.etree import ElementTree as ET

from ...evaluation._svg import render_svg

_STRIP_PIXELS = 8_000_000


def _chunk(output: BinaryIO, kind: bytes, data: bytes) -> None:
    output.write(struct.pack(">I", len(data)))
    output.write(kind)
    output.write(data)
    output.write(struct.pack(">I", zlib.crc32(data, zlib.crc32(kind))))


def write_striped_png(
    output: BinaryIO,
    page: ET.Element,
    size: tuple[int, int],
    dpi: int,
) -> None:
    width, height = size
    _, _, page_width, page_height = map(float, page.attrib["viewBox"].split())
    output.write(b"\x89PNG\r\n\x1a\n")
    _chunk(output, b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
    density = round(dpi / 0.0254)
    _chunk(output, b"pHYs", struct.pack(">IIB", density, density, 1))
    compressor = zlib.compressobj(level=3)
    rows = max(1, _STRIP_PIXELS // width)
    stride = width * 4
    for first in range(0, height, rows):
        end = min(first + rows, height)
        # Rows on either side of the strip let the renderer antialias through
        # strip boundaries. Encode only the middle rows.
        top, bottom = max(first - 8, 0), min(end + 8, height)
        count = bottom - top
        page.set(
            "viewBox",
            f"0 {top * page_height / height!r} {page_width!r} {count * page_height / height!r}",
        )
        raw = memoryview(render_svg(page, (width, count)).tobytes())
        for row in range(first - top, end - top):
            encoded = compressor.compress(
                b"\0" + raw[row * stride : (row + 1) * stride].tobytes()
            )
            if encoded:
                _chunk(output, b"IDAT", encoded)
    _chunk(output, b"IDAT", compressor.flush())
    _chunk(output, b"IEND", b"")
