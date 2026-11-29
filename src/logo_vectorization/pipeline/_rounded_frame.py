"""Fit a uniform rounded frame only when its source geometry supports it."""

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from PIL import Image
from scipy import ndimage, optimize  # type: ignore[import-untyped]
from skimage.measure import find_contours

from ..core import Transform

type Mask = NDArray[np.bool_]


@dataclass(frozen=True)
class RoundedRect:
    cx: float
    cy: float
    half_width: float
    half_height: float
    radius: float

    def inset(self, pixels: float) -> "RoundedRect":
        return RoundedRect(
            self.cx,
            self.cy,
            self.half_width - pixels,
            self.half_height - pixels,
            max(0, self.radius - pixels),
        )

    def contains(self, x: NDArray[np.float64], y: NDArray[np.float64]) -> Mask:
        params = np.array(
            (self.cx, self.cy, self.half_width, self.half_height, self.radius)
        )
        return _distance(params, x, y) <= 0

    def svg_attributes(self, transform: Transform) -> dict[str, str]:
        sx, _, _, sy, tx, ty = transform.coefficients
        values = {
            "x": sx * (self.cx - self.half_width) + tx,
            "y": sy * (self.cy - self.half_height) + ty,
            "width": 2 * sx * self.half_width,
            "height": 2 * sy * self.half_height,
            "rx": sx * self.radius,
            "ry": sy * self.radius,
        }
        return {key: f"{value:.6f}" for key, value in values.items()}


def _distance(
    params: NDArray[np.float64], x: NDArray[np.float64], y: NDArray[np.float64]
) -> NDArray[np.float64]:
    cx, cy, w, h, radius = params
    dx = np.abs(x - cx) - w + radius
    dy = np.abs(y - cy) - h + radius
    distance: NDArray[np.float64] = (
        np.hypot(np.maximum(dx, 0), np.maximum(dy, 0))
        + np.minimum(np.maximum(dx, dy), 0)
        - radius
    )
    return distance


def _fit(
    mask: Mask, xx: NDArray[np.float64], yy: NDArray[np.float64]
) -> tuple[RoundedRect, Mask] | None:
    contours = find_contours(np.pad(mask, 1), 0.5)  # type: ignore[no-untyped-call]
    if len(contours) != 1:
        return None
    y, x = (contours[0] - 0.5).T
    w, h = (x.max() - x.min()) / 2, (y.max() - y.min()) / 2
    if min(w, h) < 16:
        return None
    cx, cy = (x.max() + x.min()) / 2, (y.max() + y.min()) / 2
    radius_limit = min(w, h) * 0.6
    step = (len(x) + 4095) // 4096
    fit = optimize.least_squares(
        _distance,
        (cx, cy, w, h, min(w, h) * 0.18),
        args=(x[::step], y[::step]),
        bounds=(
            (cx - 2, cy - 2, w - 2, h - 2, 2),
            (cx + 2, cy + 2, w + 2, h + 2, radius_limit),
        ),
        loss="soft_l1",
        max_nfev=24,
    )
    if not fit.success or np.quantile(np.abs(_distance(fit.x, x, y)), 0.99) > 1:
        return None
    return RoundedRect(*map(float, fit.x)), _distance(fit.x, xx, yy) <= 0


def fit_rounded_frame(
    ink: Mask, source: Image.Image, to_raster: Transform
) -> tuple[RoundedRect, RoundedRect, str, str] | None:
    a, b, c, d, e, f = to_raster.coefficients
    if (
        ink.size > 2_000_000
        or b
        or c
        or min(a, d) <= 0
        or source.getchannel("A").getextrema() != (255, 255)
    ):
        return None
    labels, count = ndimage.label(ink)
    height, width = ink.shape
    frame = None
    for index, region in enumerate(ndimage.find_objects(labels), 1):
        if region == (slice(0, height), slice(0, width)):
            if frame is not None:
                return None
            frame = labels == index
    if frame is None or count < 2:
        return None
    outside = ndimage.binary_fill_holes(frame)
    inside = outside & ~frame
    yy = np.arange(height, dtype=float)[:, None] + 0.5
    xx = np.arange(width, dtype=float)[None, :] + 0.5
    outer_fit = _fit(outside, xx, yy)
    inner_fit = _fit(inside, xx, yy)
    if outer_fit is None or inner_fit is None:
        return None
    outer, outer_mask = outer_fit
    inner, inner_mask = inner_fit
    fitted = outer_mask & ~inner_mask
    overlap = np.count_nonzero(fitted & frame) / np.count_nonzero(fitted | frame)
    if (
        overlap < 0.99
        or np.any(inner_mask & ~outer_mask)
        or np.any(ink & ~frame & ~inner_mask)
    ):
        return None
    inner_distance = _distance(
        np.array(
            [inner.cx, inner.cy, inner.half_width, inner.half_height, inner.radius]
        ),
        xx,
        yy,
    )
    if np.any(frame & (inner_distance < -1.25)):
        return None
    core = ndimage.binary_erosion(frame, iterations=2)
    interior_band = ndimage.binary_erosion(inside) & ~ndimage.binary_erosion(
        inside, iterations=4
    )
    art_clip = inner.inset(2)
    art_distance = _distance(
        np.array(
            [
                art_clip.cx,
                art_clip.cy,
                art_clip.half_width,
                art_clip.half_height,
                art_clip.radius,
            ]
        ),
        xx,
        yy,
    )
    if np.any(ink & (interior_band | (~frame & (art_distance > 0)))):
        return None
    aligned = source.convert("RGB").transform(
        (width, height), Image.Transform.AFFINE, (a, 0, e, 0, d, f)
    )
    pixels = np.asarray(aligned).astype(np.int16)
    colors = []
    for mask in (core, interior_band):
        if not mask.any():
            return None
        sample = pixels[mask]
        rgb = np.rint(np.median(sample, axis=0)).astype(int)
        agreeing = np.max(np.abs(sample - rgb), axis=1) <= 24
        if float(agreeing.mean()) < 0.95:
            return None
        colors.append(rgb)
    border, interior = colors
    difference = interior - border
    contrast = difference @ difference
    if contrast < 32**2:
        return None
    # Guard the entire strip being repainted, including accents connected to
    # the frame. Antialiasing may blend the two expected paints at the edge.
    repaint = frame | (inside & (art_distance > 0))
    offsets = pixels[repaint] - border
    mixture = np.clip((offsets @ difference) / contrast, 0, 1)
    if np.any(np.max(np.abs(offsets - mixture[:, None] * difference), axis=1) > 48):
        return None
    if np.any(np.max(np.abs(pixels[core] - border), axis=1) > 48):
        return None
    return (
        outer,
        inner,
        "#" + "".join(f"{channel:02x}" for channel in border),
        "#" + "".join(f"{channel:02x}" for channel in interior),
    )
