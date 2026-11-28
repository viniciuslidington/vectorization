"""Render an original PDF region in the pipeline worker."""

import resource
import sys
from io import BytesIO

import pymupdf
from PIL import Image

from ..core import BBox, Bounds
from ..extraction._pdf import _authorized_fonts, _ordered_paints, _SelectionDevice
from ..extraction._protocol import Request
from ..ingestion._common import Budget


def _region_transform(
    page: pymupdf.Page, bbox: BBox, width: int, height: int
) -> tuple[pymupdf.Rect, pymupdf.Matrix]:
    x0, y0, x1, y1 = bbox.root
    clip = pymupdf.Rect(
        x0 * page.rect.width,
        y0 * page.rect.height,
        x1 * page.rect.width,
        y1 * page.rect.height,
    )
    sx, sy = width / clip.width, height / clip.height
    return clip, pymupdf.Matrix(sx, 0, 0, sy, -clip.x0 * sx, -clip.y0 * sy)


def render_region(
    page: pymupdf.Page, bbox: BBox, width: int, height: int
) -> Image.Image:
    clip, matrix = _region_transform(page, bbox, width, height)
    pixmap = page.get_pixmap(matrix=matrix, clip=clip, alpha=True, annots=False)
    with Image.open(BytesIO(pixmap.tobytes("png")), formats=["PNG"]) as decoded:
        return decoded.convert("RGBA").crop(
            (-pixmap.x, -pixmap.y, width - pixmap.x, height - pixmap.y)
        )


def _render_selected(
    page: pymupdf.Page, request: Request, width: int, height: int
) -> bytes:
    engine = pymupdf.mupdf
    _, matrix = _region_transform(page, request.logo.bbox, width, height)
    paints, selected = _ordered_paints(request.logo, page, Budget(request.config))
    pixmap = engine.fz_new_pixmap_with_bbox(
        engine.fz_device_rgb(),
        engine.FzIrect(0, 0, width, height),
        engine.FzSeparations(),
        1,
    )
    engine.fz_clear_pixmap(pixmap)
    target = engine.fz_new_draw_device(engine.FzMatrix(), pixmap)
    device = _SelectionDevice(
        target, paints, selected, _authorized_fonts(page, request.config)
    )
    transform = engine.FzMatrix(
        matrix.a, matrix.b, matrix.c, matrix.d, matrix.e, matrix.f
    )
    engine.fz_run_page_contents(page.this, device, transform, engine.FzCookie())
    engine.fz_close_device(device)
    device.validate()
    engine.fz_close_device(target)
    png: bytes = engine.fz_buffer_extract_copy(
        engine.fz_new_buffer_from_pixmap_as_png(pixmap, engine.FzColorParams())
    )
    return png


def _cap(kind: int, limit: int) -> None:
    _, hard = resource.getrlimit(kind)
    value = limit if hard == resource.RLIM_INFINITY else min(limit, hard)
    resource.setrlimit(kind, (value, value))


def main() -> None:
    index, width, height, byte_limit, memory, output_limit, request_size = map(
        int, sys.argv[1:8]
    )
    x0, y0, x1, y1 = map(float, sys.argv[8:])
    Bounds((0, 0, width, height))
    bbox = BBox((x0, y0, x1, y1))
    if sys.platform.startswith("linux"):
        _cap(resource.RLIMIT_AS, memory)
    _cap(resource.RLIMIT_FSIZE, output_limit)
    request = sys.stdin.buffer.read(request_size)
    data = sys.stdin.buffer.read(byte_limit + 1)
    if len(data) > byte_limit:
        raise SystemExit(1)
    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        if request:
            sys.stdout.buffer.write(
                _render_selected(
                    pdf[index], Request.model_validate_json(request), width, height
                )
            )
        else:
            render_region(pdf[index], bbox, width, height).save(
                sys.stdout.buffer, format="PNG"
            )


if __name__ == "__main__":
    main()
