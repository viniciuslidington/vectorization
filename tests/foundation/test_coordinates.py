from itertools import product

import pytest
from pydantic import ValidationError

from logo_vectorization.core import (
    BBox,
    Bounds,
    ClipWarning,
    Frame,
    Transform,
    local_to_page,
    pdf_to_page,
    pixel_bounds,
    source_to_display_pixels,
)


@pytest.mark.parametrize(
    ("rotation", "expected"),
    [
        (0, ((0, 0), (1, 0), (1, 1), (0, 1))),
        (90, ((1, 0), (1, 1), (0, 1), (0, 0))),
        (180, ((1, 1), (0, 1), (0, 0), (1, 0))),
        (270, ((0, 1), (0, 0), (1, 0), (1, 1))),
    ],
)
@pytest.mark.parametrize(
    "crop",
    [
        (10, 20, 210, 120),
        (-30, -90, 17_007.873, 4_251.968),
        (0.0001, -0.0002, 0.0005, 0.0001),
        (500_000_000, -2_000_000_000, 500_017_000, -1_999_995_000),
    ],
)
def test_pdf_crop_rotation_landmarks(rotation, expected, crop):
    left, bottom, right, top = crop
    native = ((left, top), (right, top), (right, bottom), (left, bottom))
    transform = pdf_to_page(Bounds(crop), rotation)
    inverse = transform.inverse()
    for corner, display in zip(native, expected, strict=True):
        assert transform.point(corner) == pytest.approx(display, abs=1e-10)
        tolerance = max(1e-8, 1e-10 * max(map(abs, corner)))
        assert inverse.point(transform.point(corner)) == pytest.approx(
            corner, abs=tolerance, rel=0
        )


@pytest.mark.parametrize(
    ("orientation", "top_left", "bottom_right"),
    [
        (1, (0, 0), (20, 10)),
        (2, (20, 0), (0, 10)),
        (3, (20, 10), (0, 0)),
        (4, (0, 10), (20, 0)),
        (5, (0, 0), (10, 20)),
        (6, (10, 0), (0, 20)),
        (7, (10, 20), (0, 0)),
        (8, (0, 20), (10, 0)),
    ],
)
def test_frame_chaining(orientation, top_left, bottom_right):
    source = source_to_display_pixels(20, 10, orientation)
    assert source.point((0, 0)) == top_left
    assert source.point((20, 10)) == bottom_right
    display_bounds = Bounds((0, 0, 20, 10) if orientation < 5 else (0, 0, 10, 20))
    canvas = BBox((0, 0, 1, 1))
    display = local_to_page(Frame.DISPLAY_PIXELS, display_bounds, canvas)
    preview = local_to_page(Frame.PREVIEW_PIXELS, Bounds((0, 0, 100, 50)), canvas)
    source_to_preview = source.then(display).then(preview.inverse())
    for point in product((0, 20), (0, 10)):
        assert source_to_preview.inverse().point(
            source_to_preview.point(point)
        ) == pytest.approx(point)

    view_box = Bounds((-2, 4, 18, 14))
    logo = BBox((0.25, 0.5, 0.75, 1))
    svg = local_to_page(Frame.SVG_LOCAL, view_box, logo)
    assert svg.bounds(view_box).root == pytest.approx(logo.root)
    assert svg.inverse().point((0.75, 1)) == pytest.approx((18, 14))
    with pytest.raises(ValueError, match="frames"):
        source.then(svg)


def test_pixel_bounds_are_half_open_and_clipped_only_explicitly():
    assert pixel_bounds(Bounds((1, 2, 3, 4)), 3, 4).bounds.root == (1, 2, 3, 4)
    assert pixel_bounds(Bounds((0.9, 2.2, 2.1, 3.1)), 3, 4).bounds.root == (0, 2, 3, 4)
    outside = Bounds((-0.1, 2.2, 3.1, 3.2))
    with pytest.raises(ValueError, match="outside"):
        pixel_bounds(outside, 3, 4)
    result = pixel_bounds(outside, 3, 4, clip=True)
    assert result.bounds.root == (0, 2, 3, 4)
    assert result.warning == ClipWarning.PIXEL_BOUNDS_CLIPPED
    with pytest.raises(ValueError, match="must contain pixels"):
        pixel_bounds(Bounds((3.1, 2, 4, 4)), 3, 4, clip=True)


@pytest.mark.parametrize(
    "values",
    [
        (1, 0, 0, 1),
        (0, 0, 0, 1),
        (0, 0, float("nan"), 1),
        (0, 0, 1, float("inf")),
        (-0.1, 0, 1, 1),
    ],
)
def test_invalid_geometry(values):
    with pytest.raises(ValidationError):
        BBox(values)


def test_singular_transform_and_all_corner_bounds():
    with pytest.raises(ValidationError, match="determinant"):
        Transform(
            source=Frame.SVG_LOCAL,
            target=Frame.PAGE_NORMALIZED,
            coefficients=(1, 1, 1, 1, 0, 0),
        )
    transform = Transform(
        source=Frame.SVG_LOCAL,
        target=Frame.PAGE_NORMALIZED,
        coefficients=(1, 0, -1, 1, 0, 0),
    )
    assert transform.bounds(Bounds((0, 0, 2, 1))).root == (-1, 0, 2, 1)
