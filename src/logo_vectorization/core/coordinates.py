"""Named coordinate frames and pure geometry utilities."""

from __future__ import annotations

from enum import StrEnum
from math import ceil, floor, isfinite
from typing import Annotated, Literal, Self

from pydantic import BeforeValidator, FiniteFloat, model_validator

from ._wire import Index, PositiveInt, UnitFloat, WireModel, WireRoot, require_integer

type Point = tuple[float, float]
type Rotation = Annotated[Literal[0, 90, 180, 270], BeforeValidator(require_integer)]
type ExifOrientation = Literal[1, 2, 3, 4, 5, 6, 7, 8]
type Affine = tuple[
    FiniteFloat, FiniteFloat, FiniteFloat, FiniteFloat, FiniteFloat, FiniteFloat
]


class Frame(StrEnum):
    PDF_USER = "pdf_user"
    SOURCE_PIXELS = "source_pixels"
    DISPLAY_PIXELS = "display_pixels"
    PREVIEW_PIXELS = "preview_pixels"
    CROP_PIXELS = "crop_pixels"
    SVG_LOCAL = "svg_local"
    PAGE_NORMALIZED = "page_normalized"


class Bounds(WireRoot[tuple[FiniteFloat, FiniteFloat, FiniteFloat, FiniteFloat]]):
    @model_validator(mode="after")
    def positive_area(self) -> Self:
        xmin, ymin, xmax, ymax = self.root
        if xmin >= xmax or ymin >= ymax:
            raise ValueError("bounds must have positive area")
        return self


class BBox(WireRoot[tuple[UnitFloat, UnitFloat, UnitFloat, UnitFloat]]):
    @model_validator(mode="after")
    def positive_area(self) -> Self:
        Bounds(self.root)
        return self


class PixelBounds(WireRoot[tuple[Index, Index, Index, Index]]):
    @model_validator(mode="after")
    def positive_area(self) -> Self:
        left, top, right, bottom = self.root
        if left >= right or top >= bottom:
            raise ValueError("half-open pixel bounds must contain pixels")
        return self


class Transform(WireModel):
    source: Frame
    target: Frame
    coefficients: Affine

    @model_validator(mode="after")
    def invertible(self) -> Self:
        if not all(isfinite(value) for value in self._inverse_coefficients()):
            raise ValueError("inverse affine must be finite")
        return self

    def point(self, point: Point) -> Point:
        a, b, c, d, e, f = self.coefficients
        x, y = point
        result = (a * x + c * y + e, b * x + d * y + f)
        if not all(isfinite(value) for value in result):
            raise ValueError("transformed point must be finite")
        return result

    def bounds(self, bounds: Bounds | BBox) -> Bounds:
        xmin, ymin, xmax, ymax = bounds.root
        corners = [self.point((x, y)) for x in (xmin, xmax) for y in (ymin, ymax)]
        xs, ys = zip(*corners, strict=True)
        return Bounds((min(xs), min(ys), max(xs), max(ys)))

    def _inverse_coefficients(self) -> Affine:
        a, b, c, d, e, f = self.coefficients
        det = a * d - b * c
        if det == 0 or not isfinite(det):
            raise ValueError("affine determinant must be finite and nonzero")
        ia, ib, ic, id_ = d / det, -b / det, -c / det, a / det
        return ia, ib, ic, id_, -(ia * e + ic * f), -(ib * e + id_ * f)

    def inverse(self) -> Transform:
        return Transform(
            source=self.target,
            target=self.source,
            coefficients=self._inverse_coefficients(),
        )

    def then(self, following: Transform) -> Transform:
        """Apply this map, then the following map in its destination frame."""
        if self.target != following.source:
            raise ValueError("affine frames do not join")
        a, b, c, d, e, f = self.coefficients
        g, h, i, j, translate_x, translate_y = following.coefficients
        return Transform(
            source=self.source,
            target=following.target,
            coefficients=(
                g * a + i * b,
                h * a + j * b,
                g * c + i * d,
                h * c + j * d,
                g * e + i * f + translate_x,
                h * e + j * f + translate_y,
            ),
        )


def pdf_to_page(crop: Bounds, rotation: Rotation) -> Transform:
    """Map the effective PDF CropBox to displayed normalized page space."""
    left, bottom, right, top = crop.root
    width, height = right - left, top - bottom
    if not isfinite(width) or not isfinite(height):
        raise ValueError("PDF crop dimensions must be finite")
    unrotated = Transform(
        source=Frame.PDF_USER,
        target=Frame.PAGE_NORMALIZED,
        coefficients=(1 / width, 0, 0, -1 / height, -left / width, top / height),
    )
    rotations: dict[Rotation, Affine] = {
        0: (1, 0, 0, 1, 0, 0),
        90: (0, 1, -1, 0, 1, 0),
        180: (-1, 0, 0, -1, 1, 1),
        270: (0, -1, 1, 0, 0, 1),
    }
    return unrotated.then(
        Transform(
            source=Frame.PAGE_NORMALIZED,
            target=Frame.PAGE_NORMALIZED,
            coefficients=rotations[rotation],
        )
    )


def source_to_display_pixels(
    width: PositiveInt, height: PositiveInt, orientation: ExifOrientation
) -> Transform:
    """Map source pixel edges through the EXIF orientation to displayed edges."""
    _require_pixel_canvas(width, height)
    orientations: dict[ExifOrientation, Affine] = {
        1: (1, 0, 0, 1, 0, 0),
        2: (-1, 0, 0, 1, width, 0),
        3: (-1, 0, 0, -1, width, height),
        4: (1, 0, 0, -1, 0, height),
        5: (0, 1, 1, 0, 0, 0),
        6: (0, 1, -1, 0, height, 0),
        7: (0, -1, -1, 0, height, width),
        8: (0, -1, 1, 0, 0, width),
    }
    return Transform(
        source=Frame.SOURCE_PIXELS,
        target=Frame.DISPLAY_PIXELS,
        coefficients=orientations[orientation],
    )


def local_to_page(frame: Frame, local: Bounds, page: BBox) -> Transform:
    """Map an axis-aligned local canvas or pixel rectangle to page space."""
    if frame not in {
        Frame.DISPLAY_PIXELS,
        Frame.PREVIEW_PIXELS,
        Frame.CROP_PIXELS,
        Frame.SVG_LOCAL,
    }:
        raise ValueError(
            "frame must refer to displayed, preview, crop or local SVG coordinates"
        )
    left, top, right, bottom = local.root
    x0, y0, x1, y1 = page.root
    sx, sy = (x1 - x0) / (right - left), (y1 - y0) / (bottom - top)
    return Transform(
        source=frame,
        target=Frame.PAGE_NORMALIZED,
        coefficients=(sx, 0, 0, sy, x0 - sx * left, y0 - sy * top),
    )


class ClipWarning(StrEnum):
    PIXEL_BOUNDS_CLIPPED = "PIXEL_BOUNDS_CLIPPED"


class PixelClip(WireModel):
    bounds: PixelBounds
    warning: ClipWarning | None = None


def pixel_bounds(
    bounds: Bounds, width: PositiveInt, height: PositiveInt, *, clip: bool = False
) -> PixelClip:
    """Round outwards in pixel space and clip only when requested."""
    _require_pixel_canvas(width, height)
    xmin, ymin, xmax, ymax = bounds.root
    rounded = (floor(xmin), floor(ymin), ceil(xmax), ceil(ymax))
    left, top, right, bottom = rounded
    clamped = (max(0, left), max(0, top), min(width, right), min(height, bottom))
    if rounded == clamped:
        return PixelClip(bounds=PixelBounds(rounded))
    if not clip:
        raise ValueError("pixel bounds are outside the canvas")
    return PixelClip(
        bounds=PixelBounds(clamped), warning=ClipWarning.PIXEL_BOUNDS_CLIPPED
    )


def _require_pixel_canvas(width: int, height: int) -> None:
    if type(width) is not int or type(height) is not int or width <= 0 or height <= 0:
        raise ValueError("pixel canvas must have positive integer dimensions")
