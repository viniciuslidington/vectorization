"""Preview foreground masks and bounded run-length connected components."""

import re
from collections import Counter
from dataclasses import dataclass
from io import BytesIO
from time import monotonic
from typing import cast

from PIL import Image, ImageChops, ImageDraw

from logo_vectorization.core import (
    ArtifactRef,
    BBox,
    Bounds,
    ErrorCode,
    Frame,
    RasterRef,
    Transform,
    digest_bytes,
)

from ._geometry import DetectionLimit, Options

_ON = re.compile(rb"\xff+")
type PixelRect = tuple[int, int, int, int]
type RGBA = tuple[int, int, int, int]


class UnknownBackdrop(Exception):
    """The border does not support a stable foreground estimate."""


@dataclass(frozen=True)
class Run:
    y: int
    start: int
    end: int
    label: int


@dataclass(frozen=True)
class Region:
    bounds: PixelRect
    runs: tuple[Run, ...]
    pixel_count: int


def _border(image: Image.Image) -> tuple[RGBA, ...]:
    # Uniform steps keep the decision independent of the requested preview size.
    width, height = image.size
    xs = [round((width - 1) * index / 31) for index in range(32)]
    ys = [round((height - 1) * index / 31) for index in range(32)]
    points = {(x, y) for x in xs for y in (0, height - 1)}
    points.update((x, y) for y in ys for x in (0, width - 1))
    return tuple(cast(RGBA, image.getpixel(point)) for point in sorted(points))


def foreground(data: bytes, preview: RasterRef, options: Options) -> Image.Image:
    with Image.open(BytesIO(data), formats=["PNG"]) as source:
        if (
            source.size != (preview.width, preview.height)
            or getattr(source, "n_frames", 1) != 1
        ):
            raise ValueError("preview does not match its declared canvas")
        image = source.convert("RGBA")
    border = _border(image)
    r, g, b, alpha = image.split()
    transparent = sum(pixel[3] <= 12 for pixel in border)
    if transparent >= 0.7 * len(border):
        return alpha.point(lambda value: 255 if value > 12 else 0)
    opaque = Counter(pixel[:3] for pixel in border if pixel[3] >= 243)
    if not opaque:
        raise UnknownBackdrop
    background = min(opaque, key=lambda color: (-opaque[color], color))
    support = sum(
        count
        for color, count in opaque.items()
        if max(
            abs(channel - target)
            for channel, target in zip(color, background, strict=True)
        )
        <= options.foreground_tolerance
    )
    if support < 0.72 * len(border):
        raise UnknownBackdrop
    deviations = [
        ImageChops.difference(channel, Image.new("L", image.size, value))
        for channel, value in zip((r, g, b), background, strict=True)
    ]
    difference = ImageChops.lighter(
        ImageChops.lighter(deviations[0], deviations[1]), deviations[2]
    )
    visible_difference = ImageChops.multiply(difference, alpha)
    return visible_difference.point(
        lambda value: 255 if value > options.foreground_tolerance else 0
    )


def regions(
    mask: Image.Image, max_regions: int, deadline: float, *, diagonal: bool = True
) -> tuple[Region, ...]:
    width, height = mask.size
    pixels = mask.tobytes()
    runs: list[Run] = []
    parents: list[int] = []
    previous: list[Run] = []

    def root(label: int) -> int:
        while parents[label] != label:
            parents[label] = parents[parents[label]]
            label = parents[label]
        return label

    slack = int(diagonal)
    for y in range(height):
        if monotonic() >= deadline:
            raise DetectionLimit(ErrorCode.TIMEOUT)
        current: list[Run] = []
        previous_index = 0
        for match in _ON.finditer(pixels, y * width, (y + 1) * width):
            start, end = match.start() - y * width, match.end() - y * width
            while (
                previous_index < len(previous)
                and previous[previous_index].end + slack <= start
            ):
                previous_index += 1
            label = len(parents)
            parents.append(label)
            for adjacent_index in range(previous_index, len(previous)):
                adjacent = previous[adjacent_index]
                if adjacent.start >= end + slack:
                    break
                parents[root(label)] = root(adjacent.label)
            current.append(Run(y, start, end, label))
            if len(runs) + len(current) > 300_000:
                raise DetectionLimit(ErrorCode.LIMIT_EXCEEDED)
        runs.extend(current)
        previous = current
    grouped: dict[int, list[Run]] = {}
    for index, run in enumerate(runs):
        if index % 1024 == 0 and monotonic() >= deadline:
            raise DetectionLimit(ErrorCode.TIMEOUT)
        grouped.setdefault(root(run.label), []).append(run)
        if len(grouped) > max_regions:
            raise DetectionLimit(ErrorCode.LIMIT_EXCEEDED)
    return tuple(
        Region(
            (
                min(run.start for run in connected),
                connected[0].y,
                max(run.end for run in connected),
                connected[-1].y + 1,
            ),
            tuple(connected),
            sum(run.end - run.start for run in connected),
        )
        for connected in grouped.values()
    )


def page_box(bounds: PixelRect, preview: RasterRef) -> BBox:
    x0, y0, x1, y1 = preview.to_page.bounds(Bounds(bounds)).root
    return BBox((max(0.0, x0), max(0.0, y0), min(1.0, x1), min(1.0, y1)))


def _paint(
    draw: ImageDraw.ImageDraw, part: Region, origin: tuple[int, int], fill: int
) -> None:
    x, y = origin
    for run in part.runs:
        draw.line((run.start - x, run.y - y, run.end - x - 1, run.y - y), fill=fill)


def _image_edge_line(part: Region, width: int, height: int) -> bool:
    x0, y0, x1, y1 = part.bounds
    return (y1 - y0 == 1 and (y0 == 0 or y1 == height) and x0 == 0 and x1 == width) or (
        x1 - x0 == 1 and (x0 == 0 or x1 == width) and y0 == 0 and y1 == height
    )


def framed_indices(
    parts: tuple[Region, ...], canvas: tuple[int, int], deadline: float
) -> tuple[int, ...]:
    """Group one inset rectangular frame with the ink it encloses."""
    width, height = canvas
    candidates = []
    for index, part in enumerate(parts):
        x0, y0, x1, y1 = part.bounds
        w, h = x1 - x0, y1 - y0
        if (
            w >= 0.75 * width
            and h >= 0.75 * height
            and min(x0, width - x1) >= max(2, width // 100)
            and min(y0, height - y1) >= max(2, height // 100)
            and part.pixel_count < 0.35 * w * h
        ):
            candidates.append((w * h, index))

    for _, index in sorted(candidates, reverse=True):
        if monotonic() >= deadline:
            raise DetectionLimit(ErrorCode.TIMEOUT)
        frame = parts[index]
        x0, y0, x1, y1 = frame.bounds
        w, h = x1 - x0, y1 - y0
        mask = Image.new("L", (w, h))
        _paint(ImageDraw.Draw(mask), frame, (x0, y0), 255)
        dx, dy = max(1, w // 25), max(1, h // 25)
        horizontal = ((0, dy), (h - dy, h))
        vertical = ((0, dx), (w - dx, w))
        if any(
            sum(mask.crop((w // 4, start, w - w // 4, end)).getprojection()[0])
            < 0.95 * (w - 2 * (w // 4))
            for start, end in horizontal
        ) or any(
            sum(mask.crop((start, h // 4, end, h - h // 4)).getprojection()[1])
            < 0.95 * (h - 2 * (h // 4))
            for start, end in vertical
        ):
            continue
        try:
            empty_parts = regions(ImageChops.invert(mask), 64, deadline)
        except DetectionLimit as error:
            if error.code == ErrorCode.LIMIT_EXCEEDED:
                continue
            raise
        inside = next(
            (
                part
                for part in empty_parts
                if part.pixel_count > 0.5 * w * h
                and 0 < part.bounds[0] < part.bounds[2] < w
                and 0 < part.bounds[1] < part.bounds[3] < h
            ),
            None,
        )
        if inside is None:
            continue
        interior = Image.new("1", (w, h))
        _paint(ImageDraw.Draw(interior), inside, (0, 0), 1)
        members = [index]
        for other_index, part in enumerate(parts):
            if other_index == index:
                continue
            first = part.runs[0]
            x, y = first.start - x0, first.y - y0
            if 0 <= x < w and 0 <= y < h and interior.getpixel((x, y)):
                members.append(other_index)
            elif not _image_edge_line(part, width, height):
                break
        else:
            if len(members) > 1:
                return tuple(members)
    return ()


def encode_mask(
    parts: tuple[Region, ...], preview: RasterRef, deadline: float
) -> tuple[RasterRef, bytes]:
    x0 = min(part.bounds[0] for part in parts)
    y0 = min(part.bounds[1] for part in parts)
    x1 = max(part.bounds[2] for part in parts)
    y1 = max(part.bounds[3] for part in parts)
    width, height = x1 - x0, y1 - y0
    result = Image.new("1", (width, height))
    draw = ImageDraw.Draw(result)
    for part in parts:
        if monotonic() >= deadline:
            raise DetectionLimit(ErrorCode.TIMEOUT)
        _paint(draw, part, (x0, y0), 1)
    buffer = BytesIO()
    result.save(buffer, format="PNG")
    content = buffer.getvalue()
    digest = digest_bytes(content)
    artifact = ArtifactRef(
        key=f"mask/{digest}.png",
        content_type="image/png",
        sha256=digest,
        size_bytes=len(content),
    )
    to_preview = Transform(
        source=Frame.CROP_PIXELS,
        target=Frame.PREVIEW_PIXELS,
        coefficients=(1, 0, 0, 1, x0, y0),
    )
    return RasterRef(
        artifact=artifact,
        width=width,
        height=height,
        to_page=to_preview.then(preview.to_page),
    ), content
