from subprocess import TimeoutExpired
from xml.etree import ElementTree as ET

import numpy as np
import pytest

from logo_vectorization.core import resolve_config
from logo_vectorization.evaluation._svg import inspect_svg, render_svg
from logo_vectorization.product.platform.errors import AppError
from logo_vectorization.product.processing import printing
from logo_vectorization.product.processing._outline import outline_svg

SVG = "{http://www.w3.org/2000/svg}"
BYTE_LIMIT = 8 * 1024**2
RECTANGLE = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 80">'
    b'<rect width="100" height="80" fill="#435698"/></svg>'
)


@pytest.mark.parametrize(("color", "rgb"), [("white", 255), ("black", 0)])
def test_outline_respects_original_viewport_clip_holes_and_paint(color, rgb):
    source = f"""
<svg xmlns="{SVG[1:-1]}" viewBox="10 20 100 80">
  <defs>
    <clipPath id="outline-original-viewport"><rect x="10" y="20" width="70" height="80"/></clipPath>
  </defs>
  <g clip-path="url(#outline-original-viewport)">
    <path fill-rule="evenodd" fill="#435698" d="M5 15H85V105H5Z M30 40H55V65H30Z"/>
    <rect x="60" y="30" width="20" height="40" fill="#ee7733"/>
  </g>
  <rect x="95" y="45" width="20" height="25" opacity=".5" fill="#00ff00"/>
</svg>
""".encode()
    result = outline_svg(source, color, BYTE_LIMIT)
    assert result == outline_svg(source, color, BYTE_LIMIT)
    root, _ = inspect_svg(result)
    x, y, w, h = map(float, root.get("viewBox").split())
    output = render_svg(root, (1040, 840))

    def sample(sx, sy):
        return output.getpixel(
            (int((sx - x) * output.width / w), int((sy - y) * output.height / h))
        )

    border = (rgb, rgb, rgb, 255)
    for point in [(9, 50), (60, 19), (60, 101), (111, 55), (94, 55)]:
        assert sample(*point) == border
    for point in [(8.5, 18.5), (40, 50), (40, 41), (88, 55), (111, 75)]:
        assert sample(*point)[3] == 0
    assert sample(20, 50) == (67, 86, 152, 255)
    assert sample(59, 55) == (67, 86, 152, 255)
    assert sample(61, 55) == (238, 119, 51, 255)
    assert sample(96, 55) == sample(105, 55) == (0, 255, 0, 128)
    assert len(root.findall(f".//{SVG}svg")) == 0
    assert len(root.findall(f".//{SVG}image")) == 0


@pytest.mark.parametrize(
    ("opacity", "interior"), [("1", 255), (".99", 252), (".4", 102)]
)
def test_curves_do_not_leave_a_gap_or_lose_opacity_at_high_resolution(
    opacity, interior
):
    svg = (
        f'<svg xmlns="{SVG[1:-1]}" viewBox="0 0 100 100" opacity="{opacity}">'
        '<circle cx="50" cy="50" r="37" fill="#ff0000"/></svg>'
    ).encode()
    data = outline_svg(svg, "black", BYTE_LIMIT)
    root = ET.fromstring(data)
    x, _, width, _ = map(float, root.get("viewBox").split())
    edge = 4096
    alpha = np.asarray(render_svg(root, (edge, edge)).getchannel("A"))
    squared = (x + (np.arange(edge) + 0.5) * width / edge - 50) ** 2
    distance = squared[:, None] + squared[None, :]
    assert not ((distance < 38.5**2) & (alpha == 0)).any()
    assert (alpha[distance < 36.8**2] == interior).all()


def test_outline_worker_classifies_svg_budgets_and_recovers(monkeypatch):
    config = resolve_config()
    limit = resolve_config({"limits.max_decompressed_bytes_per_document": 200})
    geometry = resolve_config({"limits.max_path_segments_per_page": 5})
    for restricted in (limit, geometry):
        with pytest.raises(AppError) as rejected:
            printing.render_outline(RECTANGLE, "black", restricted)
        assert (rejected.value.status, rejected.value.code) == (422, "LIMIT_EXCEEDED")
    deep = (
        b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 80">'
        + b"<g>" * 63
        + b'<rect width="100" height="80"/>'
        + b"</g>" * 63
        + b"</svg>"
    )
    inspect_svg(deep)
    with pytest.raises(AppError) as rejected:
        printing.render_outline(deep, "black", config)
    assert (rejected.value.status, rejected.value.code) == (422, "LIMIT_EXCEEDED")

    def expire(command, *, timeout, **kwargs):
        raise TimeoutExpired(command, timeout)

    with monkeypatch.context() as replace:
        replace.setattr(printing, "run", expire)
        with pytest.raises(AppError) as rejected:
            printing.render_outline(RECTANGLE, "black", config)
        assert (rejected.value.status, rejected.value.code) == (503, "OUTLINE_FAILED")
        assert printing.render_outline(RECTANGLE, "none", config) == RECTANGLE
    assert printing.render_outline(RECTANGLE, "white", config).startswith(b"<svg")
