"""Build an editable border around the visible exterior of an approved SVG."""

from copy import deepcopy
from math import ceil, floor
from typing import Literal
from xml.etree import ElementTree as ET

import numpy as np
from scipy.ndimage import (  # type: ignore[import-untyped]
    binary_dilation,
    binary_fill_holes,
    distance_transform_edt,
    maximum_filter,
)
from skimage.measure import approximate_polygon, find_contours

from ...evaluation._svg import SvgBudgetExceeded, inspect_svg, render_svg
from ...geometry._contours import Ring, path_data, same_topology

_NAMESPACE = "http://www.w3.org/2000/svg"
_SVG = f"{{{_NAMESPACE}}}"
_SAMPLE_EDGE = 2048
_MAX_SEGMENTS = 250_000


def outline_svg(
    svg: bytes,
    color: Literal["white", "black"],
    byte_limit: int,
    *,
    max_nodes: int = 50_000,
    max_segments: int = _MAX_SEGMENTS,
) -> bytes:
    if len(svg) > byte_limit:
        raise SvgBudgetExceeded("Outline SVG input budget")
    root, _ = inspect_svg(svg, max_nodes, max_segments)
    x, y, width, height = map(float, root.attrib["viewBox"].replace(",", " ").split())
    radius = 0.02 * min(width, height)
    scale = _SAMPLE_EDGE / max(width, height)
    columns, rows = floor(width * scale), floor(height * scale)
    if radius * min(columns / width, rows / height) < 2:
        raise ValueError("Outline would be undersampled")
    dx, dy = width / columns, height / rows
    pad_x, pad_y = ceil(radius / dx) + 2, ceil(radius / dy) + 2

    alpha = np.pad(
        np.asarray(render_svg(deepcopy(root), (columns, rows)).getchannel("A")),
        ((pad_y, pad_y), (pad_x, pad_x)),
    )
    if not alpha.any():
        raise ValueError("Empty logo")
    ink = alpha > 0
    solid = binary_fill_holes(ink)
    exterior = ~solid
    distance = distance_transform_edt(exterior, sampling=(dy, dx))
    band = exterior & (distance <= radius)
    # Join the sampled edge under opaque paint and the antialiased fringe.
    # Keep the band out of the interior of translucent paint, where coverage
    # matches the local alpha.
    nearby_alpha = maximum_filter(alpha, size=3)
    next_to_exterior = binary_dilation(exterior, structure=np.ones((3, 3), dtype=bool))
    band |= ink & next_to_exterior & ((nearby_alpha == 255) | (alpha < nearby_alpha))
    if not band.any():
        raise ValueError("Empty outline")

    offset_x, offset_y = pad_x * dx, pad_y * dy
    outline = _band_path(band)
    expanded_width, expanded_height = width + 2 * offset_x, height + 2 * offset_y
    attributes = {
        "viewBox": f"{x - offset_x} {y - offset_y} {expanded_width} {expanded_height}",
        "width": str(float(root.get("width", str(width))) * (expanded_width / width)),
        "height": str(
            float(root.get("height", str(height))) * (expanded_height / height)
        ),
    }
    expanded = ET.Element(_SVG + "svg", attributes)
    used_ids = {node.get("id") for node in root.iter()}
    clip_id = "outline-original-viewport"
    suffix = 0
    while clip_id in used_ids:
        suffix += 1
        clip_id = f"outline-original-viewport-{suffix}"
    defs = ET.SubElement(expanded, _SVG + "defs")
    clip = ET.SubElement(defs, _SVG + "clipPath", {"id": clip_id})
    ET.SubElement(
        clip,
        _SVG + "rect",
        {"x": str(x), "y": str(y), "width": str(width), "height": str(height)},
    )
    ET.SubElement(
        expanded,
        _SVG + "path",
        {
            "d": outline,
            "fill": "#FFFFFF" if color == "white" else "#000000",
            "fill-rule": "evenodd",
            "transform": f"matrix({dx / 2} 0 0 {dy / 2} {x - offset_x} {y - offset_y})",
        },
    )
    viewport = ET.SubElement(expanded, _SVG + "g", {"clip-path": f"url(#{clip_id})"})
    viewport_attributes = {
        "viewBox",
        "width",
        "height",
        "version",
        "overflow",
        "preserveAspectRatio",
    }
    artwork = ET.SubElement(
        viewport,
        _SVG + "g",
        {
            key: value
            for key, value in root.attrib.items()
            if key not in viewport_attributes
        },
    )
    artwork.extend(root)
    ET.register_namespace("", _NAMESPACE)
    result: bytes = ET.tostring(expanded, encoding="utf-8")
    if len(result) > byte_limit:
        raise SvgBudgetExceeded("Outline SVG output budget")
    inspect_svg(result, max_nodes, max_segments)
    return result


def _band_path(
    band: np.ndarray[tuple[int, int], np.dtype[np.bool_]],
) -> str:
    edge_count = np.count_nonzero(band[1:] != band[:-1]) + np.count_nonzero(
        band[:, 1:] != band[:, :-1]
    )
    if edge_count > _MAX_SEGMENTS:
        raise SvgBudgetExceeded("Outline contour segment budget")

    def to_ring(samples: np.ndarray[tuple[int, int], np.dtype[np.float64]]) -> Ring:
        # Marching squares uses half-sample steps. Store doubled coordinates
        # as integers and apply the viewBox mapping once on the SVG path.
        return tuple(
            (2 * float(column) + 1, 2 * float(row) + 1) for row, column in samples[:-1]
        )

    def remove_collinear(
        contour: np.ndarray[tuple[int, int], np.dtype[np.float64]],
    ) -> np.ndarray[tuple[int, int], np.dtype[np.float64]]:
        points = contour[:-1]
        outgoing = np.roll(points, -1, axis=0) - points
        incoming = np.roll(outgoing, 1, axis=0)
        keep = (incoming[:, 0] * outgoing[:, 1] != incoming[:, 1] * outgoing[:, 0]) | (
            np.sum(incoming * outgoing, axis=1) <= 0
        )
        corners = points[keep]
        closed: np.ndarray[tuple[int, int], np.dtype[np.float64]] = np.vstack(
            (corners, corners[:1])
        )
        return closed

    contours = find_contours(band, 0.5)  # type: ignore[no-untyped-call]
    simplified = tuple(
        to_ring(approximate_polygon(contour, tolerance=0.5))  # type: ignore[no-untyped-call]
        for contour in contours
    )
    original = tuple(to_ring(remove_collinear(contour)) for contour in contours)
    rings = simplified if same_topology(original, simplified) else original
    return path_data(rings)
