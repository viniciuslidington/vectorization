"""Recover circular edges between two opaque paints in a traced raster frame."""

import math
import re
from collections import Counter
from collections.abc import Callable
from itertools import groupby
from xml.etree import ElementTree as ET

import numpy as np
from scipy.ndimage import label  # type: ignore[import-untyped]

from ..core import Config
from ..evaluation._svg import render_svg
from ..geometry._contours import parse_rings

_SVG = "{http://www.w3.org/2000/svg}"
_BAND = 3.5
_SECTORS = 32
_TRANSLATE = re.compile(r"translate\(([-\d.]+) ([-\d.]+)\)")


def _fit(path: str) -> tuple[float, float, float] | None:
    try:
        outer, *_ = parse_rings(path)
    except ValueError:
        return None
    if len(outer) < 80:
        return None
    points = np.asarray(outer)
    lo, hi = points.min(axis=0), points.max(axis=0)
    width, height = hi - lo
    if min(width, height) < 64 or abs(width - height) > 3:
        return None
    midpoint = (lo + hi) / 2
    centered = points - midpoint
    squared = (centered**2).sum(axis=1)
    offsets = np.linalg.lstsq(
        np.column_stack((2 * centered, np.ones(len(points)))), squared, rcond=None
    )[0]
    center = midpoint + offsets[:2]
    radius = math.sqrt(offsets[2] + (offsets[:2] ** 2).sum())
    residual = np.abs(np.linalg.norm(points - center, axis=1) - radius)
    if residual.max() > 1.5 or np.quantile(residual, 0.99) > 1.1:
        return None
    return float(center[0]), float(center[1]), radius


def circular_edge(
    root: ET.Element, size: tuple[int, int], remaining: Callable[[], Config]
) -> ET.Element | None:
    """Repaint only a narrow band whose two seams match the existing flat colors."""
    width, height = size
    if width * height > 2_000_000 or len(root) != 1 or root[0].tag != _SVG + "g":
        return None
    fits = []
    for path in root[0]:
        data, paint = path.get("d", ""), path.get("fill", "")
        translation = _TRANSLATE.fullmatch(path.get("transform", ""))
        if (
            len(data) < 600
            or translation is None
            or path.get("fill-opacity") is not None
            or not paint.startswith("#")
            or len(paint) != 7
        ):
            continue
        remaining()
        fit = _fit(data)
        if fit is None:
            continue
        tx, ty = map(float, translation.groups())
        x, y, radius = fit
        x, y = x + tx, y + ty
        reach = radius + _BAND + 1
        if reach < min(x, y, width - x, height - y):
            fits.append((radius, x, y, paint))
    if not fits:
        return None

    preview = ET.Element(root.tag, root.attrib)
    preview.extend(root)
    try:
        image = np.asarray(render_svg(preview, size))
    except (OSError, RuntimeError, ValueError):
        return None
    for radius, x, y, paint in sorted(fits, reverse=True):
        remaining()
        # Sample on both sides of each seam to reject interrupted circles and
        # rings too thin to repaint without covering their interior artwork.
        samples_per_sector = max(8, math.ceil(2 * math.pi * radius / _SECTORS))
        angles = np.arange(samples_per_sector * _SECTORS) * (
            2 * math.pi / (samples_per_sector * _SECTORS)
        )
        rows = []
        cos, sin = np.cos(angles), np.sin(angles)
        for offset in (-_BAND - 0.5, -_BAND + 0.5, _BAND - 0.5, _BAND + 0.5):
            xs = (x + (radius + offset) * cos).astype(int)
            ys = (y + (radius + offset) * sin).astype(int)
            rows.append(image[ys, xs])
        inside = (*bytes.fromhex(paint[1:]), 255)
        outside, _ = Counter(map(tuple, np.concatenate(rows[2:]).tolist())).most_common(
            1
        )[0]
        if (
            outside[3] != 255
            or outside == inside
            or any(
                (row == color).all(axis=1).reshape(_SECTORS, -1).mean(axis=1).min()
                < 0.95
                for row, color in zip(
                    rows, (inside, inside, outside, outside), strict=True
                )
            )
        ):
            continue

        # Keep the trace's radial color transition, including the fringe of
        # antialiased or compressed inputs. Contiguous bins of one color share
        # a stroke, and each stroke covers the inner edge of the preceding one.
        yy, xx = np.ogrid[:height, :width]
        distance = np.hypot(xx + 0.5 - x, yy + 0.5 - y) - radius
        steps = np.arange(_BAND, -_BAND, -0.5)
        colors = []
        for boundary in steps:
            samples = image[(distance < boundary) & (distance >= boundary - 0.5), :3]
            colors.append(bytes(np.rint(np.median(samples, axis=0)).astype(np.uint8)))
        colors[0] = bytes(outside[:3])
        colors[-1] = bytes(inside[:3])

        # A distinct connected detail within the band may never touch its
        # seams. Keep the trace if the radial palette would erase that detail.
        band = (distance >= -_BAND) & (distance < _BAND)
        swatches = np.array([tuple(color) for color in set(colors)], dtype=np.int16)
        pixels = image[band].astype(np.int16)
        differences = np.abs(pixels[:, None, :3] - swatches)
        off_profile = np.zeros_like(band)
        off_profile[band] = (pixels[:, 3] != 255) | (
            differences.max(axis=2).min(axis=1) > 48
        )
        labels, _ = label(off_profile, structure=np.ones((3, 3)))
        if (np.bincount(labels.ravel())[1:] >= 8).any():
            continue

        overlay = ET.Element(_SVG + "g", root[0].attrib)
        for color, group in groupby(
            zip(colors, steps, strict=True), key=lambda pair: pair[0]
        ):
            _, outer = next(group)
            inner = max(-_BAND, min((step for _, step in group), default=outer) - 1.25)
            stroke_width = outer - inner
            centerline = radius + (outer + inner) / 2
            ET.SubElement(
                overlay,
                _SVG + "circle",
                {
                    "cx": f"{x:.6f}",
                    "cy": f"{y:.6f}",
                    "r": f"{centerline:.6f}",
                    "fill": "none",
                    "stroke": "#" + color.hex(),
                    "stroke-width": str(stroke_width),
                },
            )
        return overlay
    return None
