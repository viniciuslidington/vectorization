"""Pillow adapter for the supported single-frame raster inputs."""

from io import BytesIO
from typing import cast

from PIL import Image, ImageOps

from logo_vectorization.core import (
    BackgroundEvidence,
    BBox,
    Bounds,
    ComponentKind,
    ContentType,
    ErrorCode,
    Frame,
    Option,
    Page,
    SourceFormat,
    SourceSelector,
    Support,
    VisualComponent,
    component_id,
    digest_bytes,
    local_to_page,
    source_to_display_pixels,
)
from logo_vectorization.core.coordinates import ExifOrientation

from ._common import _FULL_PAGE, Budget, Preview, ingestion_error


def _background(image: Image.Image) -> tuple[BackgroundEvidence, ...]:
    width, height = image.size
    grid = image.resize((min(32, width), min(32, height)), Image.Resampling.NEAREST)
    color = cast(tuple[int, int, int, int], grid.getpixel((0, 0)))
    if color[3] != 255:
        return ()
    perimeter = (
        (x, y)
        for y in range(grid.height)
        for x in range(grid.width)
        if x in {0, grid.width - 1} or y in {0, grid.height - 1}
    )
    if any(grid.getpixel(point) != color for point in perimeter):
        return ()
    matching = sum(
        grid.getpixel((x, y)) == color
        for y in range(grid.height)
        for x in range(grid.width)
    )
    return (
        BackgroundEvidence(
            bbox=_FULL_PAGE,
            coverage=matching / (grid.width * grid.height),
            srgb=(color[0] / 255, color[1] / 255, color[2] / 255),
            alpha=1,
        ),
    )


def raster_page(
    data: bytes,
    format_: SourceFormat,
    source: SourceSelector,
    identifier: str,
    budget: Budget,
) -> tuple[Page, Preview]:
    with Image.open(BytesIO(data), formats=[format_.value.upper()]) as probe:
        budget.check_pixels(*probe.size)
        if getattr(probe, "n_frames", 1) != 1:
            raise ingestion_error(ErrorCode.UNSUPPORTED_FEATURE)
        # Account for source decode, EXIF transpose and the RGBA working canvas.
        budget.charge(probe.width * probe.height * 12)
        if format_ == SourceFormat.PNG:
            probe.verify()

    with Image.open(BytesIO(data), formats=[format_.value.upper()]) as image:
        width, height = image.size
        orientation = image.getexif().get(274, 1)
        if type(orientation) is not int or not 1 <= orientation <= 8:
            raise ingestion_error(ErrorCode.INVALID_INPUT)
        orientation = cast(ExifOrientation, orientation)
        icc = image.info.get("icc_profile")
        has_alpha = "A" in image.getbands() or "transparency" in image.info
        metadata = [
            Option(key="raster.source_mode", value=image.mode),
            Option(key="raster.has_alpha", value=has_alpha),
            Option(key="raster.exif_orientation", value=orientation),
        ]
        if isinstance(icc, bytes) and icc:
            metadata.append(Option(key="raster.icc_sha256", value=digest_bytes(icc)))
        elif "srgb" in image.info:
            metadata.append(Option(key="raster.color_space", value="srgb"))
        display = ImageOps.exif_transpose(image).convert("RGBA")
    native = Bounds((0, 0, width, height))
    to_display = source_to_display_pixels(width, height, orientation)
    displayed = Bounds((0, 0, display.width, display.height))
    display_to_page = local_to_page(Frame.DISPLAY_PIXELS, displayed, _FULL_PAGE)
    transform = to_display.then(display_to_page)
    visible = display.getbbox(alpha_only=True)
    components: tuple[VisualComponent, ...] = ()
    if visible is not None:
        x0, y0, x1, y1 = display_to_page.bounds(Bounds(visible)).root
        components = (
            VisualComponent(
                id=component_id(identifier, 0),
                page_id=identifier,
                bbox=BBox((max(0.0, x0), max(0.0, y0), min(1.0, x1), min(1.0, y1))),
                native_bbox=native,
                native_frame=Frame.SOURCE_PIXELS,
                kind=ComponentKind.IMAGE,
                source_ref=source,
                paint_order=0,
                support=Support.SUPPORTED,
            ),
        )
    target = budget.preview_dimensions(display.width, display.height)
    budget.charge(target[0] * target[1] * 4)
    preview_image = (
        display.resize(target, Image.Resampling.LANCZOS)
        if target != display.size
        else display
    )
    output = BytesIO()
    # Strip source metadata. The original bytes remain available through the source selector.
    preview_image.info.clear()
    preview_image.save(output, format="PNG")
    preview = Preview.create(output.getvalue(), *target)
    return (
        Page(
            id=identifier,
            index=0,
            width=display.width,
            height=display.height,
            native_units="pixel",
            native_bounds=native,
            content_type=ContentType.RASTER if components else ContentType.EMPTY,
            native_to_page=transform,
            components=components,
            preview=preview.ref,
            backgrounds=()
            if isinstance(icc, bytes) and icc
            else _background(preview_image),
            metadata=tuple(metadata),
        ),
        preview,
    )
