"""Render an original PDF region in the pipeline worker."""

import resource
import sys
from io import BytesIO

import pymupdf
from PIL import Image

from ..core import BBox, Bounds


def render_region(
    page: pymupdf.Page, bbox: BBox, width: int, height: int
) -> Image.Image:
    x0, y0, x1, y1 = bbox.root
    clip = pymupdf.Rect(
        x0 * page.rect.width,
        y0 * page.rect.height,
        x1 * page.rect.width,
        y1 * page.rect.height,
    )
    sx, sy = width / clip.width, height / clip.height
    matrix = pymupdf.Matrix(sx, 0, 0, sy, -clip.x0 * sx, -clip.y0 * sy)
    pixmap = page.get_pixmap(matrix=matrix, clip=clip, alpha=True, annots=False)
    with Image.open(BytesIO(pixmap.tobytes("png")), formats=["PNG"]) as decoded:
        return decoded.convert("RGBA").crop(
            (-pixmap.x, -pixmap.y, width - pixmap.x, height - pixmap.y)
        )


def _cap(kind: int, limit: int) -> None:
    _, hard = resource.getrlimit(kind)
    value = limit if hard == resource.RLIM_INFINITY else min(limit, hard)
    resource.setrlimit(kind, (value, value))


def main() -> None:
    index, width, height, byte_limit, memory, output_limit = map(int, sys.argv[1:7])
    x0, y0, x1, y1 = map(float, sys.argv[7:])
    Bounds((0, 0, width, height))
    bbox = BBox((x0, y0, x1, y1))
    if sys.platform.startswith("linux"):
        _cap(resource.RLIMIT_AS, memory)
    _cap(resource.RLIMIT_FSIZE, output_limit)
    data = sys.stdin.buffer.read(byte_limit + 1)
    if len(data) > byte_limit:
        raise SystemExit(1)
    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        render_region(pdf[index], bbox, width, height).save(
            sys.stdout.buffer, format="PNG"
        )


if __name__ == "__main__":
    main()
