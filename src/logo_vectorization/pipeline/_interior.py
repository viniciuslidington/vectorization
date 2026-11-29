"""Reconstruct the flat interior of a framed raster with a circle-and-bar symbol."""

import math
from collections.abc import Callable
from io import BytesIO
from xml.etree import ElementTree as ET

import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageCms
from scipy import ndimage, optimize  # type: ignore[import-untyped]
from skimage.measure import approximate_polygon, find_contours

from ..core import Config, Transform
from ..evaluation._metrics import _labels, _same_regions
from ..evaluation._svg import render_svg
from ._rounded_frame import RoundedRect

_SVG = "{http://www.w3.org/2000/svg}"
type Field = NDArray[np.float64]
type Mask = NDArray[np.bool_]


def _coordinates(points: Field) -> str:
    return " ".join(f"{coordinate:.4f}" for coordinate in points)


def _symbol(field: Field) -> str | None:
    contours = find_contours(np.pad(field, 1), 0.46)  # type: ignore[no-untyped-call]
    rings = sorted(
        (
            np.asarray(points[:, ::-1] - 0.5, dtype=float)
            for points in contours
            if len(points) >= 32
        ),
        key=len,
        reverse=True,
    )
    if len(rings) != 3:
        return None
    outside, first, second = rings
    midpoint = (outside.max(axis=0) + outside.min(axis=0)) / 2
    initial_radius = np.median(np.linalg.norm(outside - midpoint, axis=1))
    if initial_radius < 32 or len(outside) > 8192:
        return None

    def outer_error(params: Field) -> Field:
        return np.asarray(np.linalg.norm(outside - params[:2], axis=1) - params[2])

    outer = optimize.least_squares(
        outer_error, (*midpoint, initial_radius), loss="soft_l1", max_nfev=24
    )
    if not outer.success or np.max(np.abs(outer.fun)) > 1.35:
        return None
    center, outer_radius = outer.x[:2], outer.x[2]
    points = np.concatenate((first, second)) - center
    radii = np.linalg.norm(points, axis=1)
    difference = first.mean(axis=0) - second.mean(axis=0)

    def hole_error(params: Field) -> Field:
        radius, angle, half_bar, offset = params
        projected = points[:, 0] * np.cos(angle) + points[:, 1] * np.sin(angle)
        return np.asarray(
            np.maximum(radii - radius, half_bar - np.abs(projected - offset))
        )

    holes = optimize.least_squares(
        hole_error,
        (
            np.quantile(radii, 0.80),
            np.arctan2(difference[1], difference[0]),
            np.linalg.norm(difference) / 5,
            0,
        ),
        loss="soft_l1",
        max_nfev=32,
    )
    radius, angle, half_bar, offset = holes.x
    if (
        not holes.success
        or np.max(np.abs(holes.fun)) > 1.35
        or not 5 < radius < outer_radius - 4
        or not 1 < half_bar - abs(offset) < half_bar + abs(offset) + 1 < radius
    ):
        return None

    start = _coordinates(center + (outer_radius, 0))
    end = _coordinates(center - (outer_radius, 0))
    arc = f"A {outer_radius:.4f} {outer_radius:.4f} 0 0 1"
    paths = [f"M {start} {arc} {end} {arc} {start} Z"]
    # Each hole is bounded by a circular arc and one straight side of the bar.
    for side in (-1, 1):
        normal = side * np.array((math.cos(angle), math.sin(angle)))
        tangent = np.array((-normal[1], normal[0]))
        distance = half_bar + side * offset
        span = math.sqrt(radius**2 - distance**2)
        chord = center + distance * normal
        start = _coordinates(chord - span * tangent)
        end = _coordinates(chord + span * tangent)
        paths.append(f"M {start} A {radius:.4f} {radius:.4f} 0 0 1 {end} Z")
    return " ".join(paths)


def _outlines(field: Field, tolerance: float) -> str:
    paths = []
    for contour in find_contours(np.pad(field, 1), 0.50):  # type: ignore[no-untyped-call]
        points = approximate_polygon(contour[:, ::-1] - 0.5, tolerance)  # type: ignore[no-untyped-call]
        if len(points) < 4:
            continue
        points = points[:-1]
        following = np.roll(points, -1, axis=0)
        segments = following - points
        lengths = np.linalg.norm(segments, axis=1)
        if np.any(lengths == 0):
            continue
        forward = segments / lengths[:, None]
        previous = np.roll(forward, 1, axis=0)
        corners = (forward * previous).sum(axis=1) < 0.65
        strength = np.minimum(lengths, np.roll(lengths, 1)) / 6
        tangents = (forward + previous) * strength[:, None]
        tangents[corners] = 0
        paths.append(f"M {_coordinates(points[0])}")
        for index, (start, end) in enumerate(zip(points, following, strict=True)):
            before = tangents[index]
            after = tangents[(index + 1) % len(points)]
            direction = forward[index]
            perpendicular = np.array((-direction[1], direction[0]))
            if (not before.any() and not after.any()) or (
                lengths[index] > 12
                and max(abs(before @ perpendicular), abs(after @ perpendicular)) < 0.13
            ):
                paths.append(f"L {_coordinates(end)}")
            else:
                paths.append(
                    f"C {_coordinates(start + before)} {_coordinates(end - after)} {_coordinates(end)}"
                )
        paths.append("Z")
    return " ".join(paths)


def _colors(
    source: Image.Image, interior: Mask, border: str, paper: str
) -> tuple[Field, Field, str, str, Field] | None:
    background = np.array(tuple(bytes.fromhex(paper[1:])), dtype=float)
    ink = np.array(tuple(bytes.fromhex(border[1:])), dtype=float)
    if np.ptp(background) > 24 or np.ptp(ink) > 24 or (background - ink).min() < 145:
        return None
    image = source.convert("RGB")
    if profile := source.info.get("icc_profile"):
        try:
            converted = ImageCms.profileToProfile(
                image,
                BytesIO(profile),
                ImageCms.createProfile("sRGB"),
                outputMode="RGB",
            )
        except (OSError, ValueError, ImageCms.PyCMSError):
            return None
        if converted is None:
            return None
        image = converted
    rgb = np.asarray(image, dtype=float)
    chroma = rgb - rgb.mean(axis=2, keepdims=True)
    strength = np.linalg.norm(chroma, axis=2)
    saturated = strength[interior & (strength > 50)]
    if saturated.size < 512:
        return None
    strong = interior & (strength >= 0.85 * np.percentile(saturated, 95))
    accent = np.rint(np.median(rgb[strong], axis=0))
    direction = accent - accent.mean()
    strength_squared = direction @ direction
    if strength_squared < 50**2:
        return None
    color_weight = (chroma @ direction) / strength_squared
    # Reject another hue rather than assigning it to the inferred accent.
    residual = np.linalg.norm(chroma - color_weight[..., None] * direction, axis=2)
    if (interior & (residual > 45)).any():
        return None

    axis = int(np.argmax(accent))
    shadow = interior & (color_weight < 0.10) & (rgb[..., axis] < ink[axis] + 60)
    if not shadow.any():
        return None
    dark = np.rint(np.median(rgb[shadow], axis=0))
    darkness = (
        background[axis]
        - rgb[..., axis]
        - color_weight * (background[axis] - accent[axis])
    ) / (background[axis] - dark[axis])
    return (
        np.where(interior, darkness, 0.0),
        np.where(interior, color_weight, 0.0),
        "#" + bytes(dark.astype(np.uint8)).hex(),
        "#" + bytes(accent.astype(np.uint8)).hex(),
        rgb,
    )


def _paint_dark(
    group: ET.Element,
    field: Field,
    rgb: Field,
    default_ink: str,
    paper: str,
    accent: str,
    tolerance: float,
) -> bool:
    dark = np.array(tuple(bytes.fromhex(default_ink[1:])), dtype=float)
    background = np.array(tuple(bytes.fromhex(paper[1:])), dtype=float)
    channel = int(np.argmax(tuple(bytes.fromhex(accent[1:]))))
    labels, _ = ndimage.label(field > 0.49, structure=np.ones((3, 3)))
    height, width = field.shape
    regions = ndimage.find_objects(labels)
    if len(regions) > 512:
        return False
    sampled_pixels = 0
    for identifier, region in enumerate(regions, 1):
        y, x = region
        sampled_pixels += (y.stop - y.start + 4) * (x.stop - x.start + 4)
        if sampled_pixels > 3 * field.size:
            return False
        y0, x0 = max(0, y.start - 2), max(0, x.start - 2)
        patch = np.s_[y0 : min(height, y.stop + 2), x0 : min(width, x.stop + 2)]
        mask = labels[patch] == identifier
        samples = rgb[patch][mask & (field[patch] >= 0.80)]
        color = np.rint(np.median(samples, axis=0)) if len(samples) else dark
        if np.ptp(color) > 25 or (background - color).min() < 145:
            color = dark
        layer = np.where((labels[patch] == 0) | mask, field[patch], 0)
        cutoff = (
            0.5
            * (background[channel] - color[channel])
            / (background[channel] - dark[channel])
        )
        d = _outlines(layer * (0.5 / cutoff), tolerance)
        if d:
            ET.SubElement(
                group,
                _SVG + "path",
                {
                    "d": d,
                    "fill": "#" + bytes(color.astype(np.uint8)).hex(),
                    "fill-rule": "evenodd",
                    "transform": f"translate({x0} {y0})",
                },
            )
    return len(group) > 0


def _regions(mask: Mask, holes: bool, minimum: int) -> tuple[NDArray[np.int32], int]:
    labels, _ = _labels(mask, holes=holes)
    keep = np.bincount(labels.ravel()) >= minimum
    keep[0] = False
    return np.asarray((keep.cumsum() * keep)[labels], dtype=np.int32), int(keep.sum())


def _topology(expected: Mask, observed: Mask, *, holes: bool, minimum: int) -> bool:
    first, count = _regions(expected, holes=holes, minimum=minimum)
    second, found = _regions(observed, holes=holes, minimum=minimum)
    return count == found and _same_regions(first, second, count)


def _strong_ink_preserved(original: Field, candidate: Field) -> bool:
    # At this resolution an edge pixel can connect or split two regions.
    # Inspect the high-coverage pixels of each component, including tiny marks.
    labels, count = _regions(original > 0.5, holes=False, minimum=1)
    core = original >= 0.75
    expected = np.bincount(labels[core], minlength=count + 1)[1:]
    matched = np.bincount(labels[core & (candidate >= 0.5)], minlength=count + 1)[1:]
    return bool(np.all(matched >= 0.70 * expected))


def reconstruct_interior(
    source: Image.Image,
    frame: tuple[RoundedRect, RoundedRect, str, str],
    to_raster: Transform,
    crop_to_svg: Transform,
    remaining: Callable[[], Config],
) -> ET.Element | None:
    width, height = source.size
    sx, skew_y, skew_x, sy, tx, ty = to_raster.coefficients
    if width * height > 1_000_000 or min(sx, sy) <= 0 or skew_x or skew_y:
        return None
    _, inner, border, paper = frame
    clip = inner.inset(2)
    xx = (np.arange(width, dtype=float)[None, :] + 0.5 - tx) / sx
    yy = (np.arange(height, dtype=float)[:, None] + 0.5 - ty) / sy
    inside = clip.contains(xx, yy)
    palette = _colors(source, inside, border, paper)
    if palette is None:
        return None
    dark, accent, ink, paint, rgb = palette
    remaining()
    outline = _symbol(ndimage.gaussian_filter(accent, 0.38))
    if outline is None:
        return None

    preview = ET.Element(_SVG + "svg", {"viewBox": f"0 0 {width} {height}"})
    art = ET.SubElement(preview, _SVG + "g")
    ET.SubElement(
        art, _SVG + "rect", {"width": str(width), "height": str(height), "fill": paper}
    )
    shadows = ET.SubElement(art, _SVG + "g")
    ET.SubElement(
        art, _SVG + "path", {"d": outline, "fill": paint, "fill-rule": "evenodd"}
    )
    dark_field = ndimage.gaussian_filter(dark, 0.38)
    expected_dark, expected_accent = (dark >= 0.5), (accent >= 0.5)
    for tolerance in (0.26, 0.16):
        remaining()
        shadows.clear()
        if not _paint_dark(shadows, dark_field, rgb, ink, paper, paint, tolerance):
            return None
        try:
            rendered = render_svg(preview, source.size)
        except (OSError, RuntimeError, ValueError):
            return None
        observed = _colors(rendered, inside, border, paper)
        if observed is None:
            continue
        observed_dark, observed_accent = (observed[0] >= 0.5), (observed[1] >= 0.5)
        if (
            np.count_nonzero(expected_accent & observed_accent)
            < 0.98 * np.count_nonzero(expected_accent | observed_accent)
            or np.count_nonzero(expected_dark & observed_dark)
            < 0.975 * np.count_nonzero(expected_dark | observed_dark)
            or not _topology(expected_dark, observed_dark, holes=True, minimum=3)
            or not _topology(expected_dark, observed_dark, holes=False, minimum=32)
            or not _strong_ink_preserved(dark, observed[0])
            or not _strong_ink_preserved(observed[0], dark)
            or not _topology(expected_accent, observed_accent, holes=True, minimum=1)
            or not _topology(expected_accent, observed_accent, holes=False, minimum=3)
        ):
            continue
        art.set(
            "transform", "matrix(" + " ".join(map(repr, crop_to_svg.coefficients)) + ")"
        )
        return art
    return None
