"""Estimate flat color and opacity layers without smoothing source geometry."""

from collections import Counter
from dataclasses import dataclass
from math import ceil
from time import monotonic
from typing import cast

from PIL import Image, ImageChops, ImageFilter

from logo_vectorization.core import ErrorCode
from logo_vectorization.detection._geometry import DetectionLimit
from logo_vectorization.detection._raster import regions

from ._protocol import Settings, TraceError

type RGB = tuple[int, int, int]
type RGBA = tuple[int, int, int, int]


@dataclass(frozen=True)
class IndexedCrop:
    indices: Image.Image
    alpha: Image.Image
    palette: tuple[RGB, ...]
    alpha_levels: tuple[int, ...]
    review: bool


def _difference(image: Image.Image, other: Image.Image) -> Image.Image:
    r, g, b = ImageChops.difference(image, other).split()
    return ImageChops.lighter(ImageChops.lighter(r, g), b)


def _alpha_layers(alpha: Image.Image) -> tuple[Image.Image, tuple[int, ...]]:
    histogram = alpha.histogram()
    if not any(histogram[1:]):
        raise TraceError(ErrorCode.INVALID_INPUT)
    stable = ImageChops.difference(
        alpha.filter(ImageFilter.MaxFilter(3)), alpha.filter(ImageFilter.MinFilter(3))
    )
    interior = stable.point([255] + [0] * 255)
    seeds = alpha.histogram(mask=interior)
    ordered = sorted(
        range(1, 256), key=lambda level: (-seeds[level], -histogram[level], level)
    )
    levels: list[int] = []
    minimum = max(1, sum(histogram) // 4096)
    for level in ordered:
        if seeds[level] >= minimum and all(abs(level - item) >= 24 for item in levels):
            levels.append(level)
            if len(levels) == 3:
                break
    if not levels:
        levels.append(max(range(1, 256), key=lambda level: (histogram[level], level)))
    # An isolated opaque accent need not be large enough to have an interior.
    if (
        histogram[255]
        and all(abs(255 - level) >= 24 for level in levels)
        and len(levels) < 3
    ):
        levels.append(255)
    ordered_levels = (0, *sorted(levels))
    lut = [
        min(ordered_levels, key=lambda level: (abs(level - value), -level))
        for value in range(256)
    ]
    return alpha.point(lut), ordered_levels


def _color_samples(image: Image.Image) -> tuple[Counter[RGB], bool]:
    colors = cast(list[tuple[int, RGBA]] | None, image.getcolors(512))
    if colors is not None:
        exact: Counter[RGB] = Counter()
        for count, (r, g, b, alpha) in colors:
            if alpha:
                exact[(r, g, b)] += count
        if len(exact) <= 32:
            return exact, True
    raw = image.tobytes()
    steps = max(1, ceil(image.width * image.height / 32_768))
    stride = 4 * steps
    samples = Counter(
        (r, g, b)
        for r, g, b, alpha in zip(
            raw[0::stride], raw[1::stride], raw[2::stride], raw[3::stride], strict=True
        )
        if alpha
    )
    if not samples and colors:
        fallback: Counter[RGB] = Counter()
        for count, (r, g, b, alpha) in colors:
            if alpha:
                fallback[(r, g, b)] += count
        return fallback, True
    return samples, False


def _palette(samples: Counter[RGB], exact: bool, settings: Settings) -> tuple[RGB, ...]:
    if not samples:
        raise TraceError(ErrorCode.EXTRACTION_FAILED)
    if exact and len(samples) <= settings.max_colors:
        return tuple(sorted(samples))
    # Bucket JPEG variation before selecting representative, original colors.
    weights: Counter[RGB] = Counter()
    representatives: dict[RGB, RGB] = {}
    for color, count in sorted(samples.items(), key=lambda item: (-item[1], item[0])):
        bucket = (color[0] // 12, color[1] // 12, color[2] // 12)
        weights[bucket] += count
        representatives.setdefault(bucket, color)
    threshold = settings.color_merge_distance**2
    palette: list[RGB] = []
    for bucket in sorted(weights, key=lambda key: (-weights[key], key)):
        color = representatives[bucket]
        if all(
            sum((a - b) ** 2 for a, b in zip(color, selected, strict=True)) >= threshold
            for selected in palette
        ):
            palette.append(color)
        if len(palette) == settings.max_colors:
            break
    return tuple(sorted(palette))


def _quantize(rgb: Image.Image, palette: tuple[RGB, ...]) -> Image.Image:
    entries = palette + (palette[-1],) * (256 - len(palette))
    reference = Image.new("P", (1, 1))
    reference.putpalette([value for color in entries for value in color])
    return rgb.quantize(palette=reference, dither=Image.Dither.NONE)


def _median(histogram: list[int], count: int) -> float:
    low, high = (count - 1) // 2, count // 2
    lower = None
    total = 0
    for value, occurrences in enumerate(histogram):
        total += occurrences
        if lower is None and total > low:
            lower = value
        if total > high:
            assert lower is not None
            return (lower + value) / 2
    raise TraceError(ErrorCode.UNSUPPORTED_FEATURE)


def _masked_indices(
    rgb: Image.Image, mask: Image.Image, palette: tuple[RGB, ...]
) -> Image.Image:
    outside = ImageChops.invert(mask)
    count = outside.histogram()[255]
    if not 0 < count < rgb.width * rgb.height:
        raise TraceError(ErrorCode.UNSUPPORTED_FEATURE)
    background = tuple(
        _median(channel.histogram(mask=outside), count) for channel in rgb.split()
    )
    # Match the opaque-background classification used by the quality evaluator.
    limit = 16
    near = Image.new("L", rgb.size, 255)
    for channel, value in zip(rgb.split(), background, strict=True):
        near = ImageChops.darker(
            near,
            channel.point(
                [255 if abs(level - value) <= limit else 0 for level in range(256)]
            ),
        )
    if near.histogram(mask=outside)[255] < 0.95 * count:
        raise TraceError(ErrorCode.UNSUPPORTED_FEATURE)

    foreground: list[int] = []
    backdrop: list[int] = []
    for index, color in enumerate(palette):
        membership = max(
            abs(channel - value)
            for channel, value in zip(color, background, strict=True)
        )
        (foreground if membership > limit else backdrop).append(index)
    if not foreground or not backdrop:
        raise TraceError(ErrorCode.UNSUPPORTED_FEATURE)

    def remap(group: list[int]) -> Image.Image:
        indexed = _quantize(rgb, tuple(palette[index] for index in group))
        return Image.frombytes("L", indexed.size, indexed.tobytes()).point(
            group + [group[-1]] * (256 - len(group))
        )

    return Image.composite(remap(foreground), remap(backdrop), mask)


def _merge_dark_components(
    indices: Image.Image, palette: tuple[RGB, ...], deadline: float
) -> Image.Image:
    neutral = {
        index
        for index, color in enumerate(palette)
        if max(color) <= 24 and max(color) - min(color) <= 12
    }
    if len(neutral) < 2:
        raise TraceError(ErrorCode.UNSUPPORTED_FEATURE)
    width, height = indices.size
    dark = indices.point([255 if index in neutral else 0 for index in range(256)])
    try:
        components = regions(dark, 10_000, deadline)
    except DetectionLimit as error:
        raise TraceError(error.code) from None
    original = indices.tobytes()
    merged = bytearray(original)
    changed = False
    for component in components:
        if monotonic() >= deadline:
            raise TraceError(ErrorCode.TIMEOUT)
        left, top, right, bottom = component.bounds
        if (
            component.pixel_count < max(128, width * height // 200)
            or left == 0
            or top == 0
            or right == width
            or bottom == height
        ):
            continue
        counts: Counter[int] = Counter()
        for run in component.runs:
            counts.update(original[run.y * width + run.start : run.y * width + run.end])
        dominant = max(counts, key=counts.__getitem__)
        if len(counts) < 2 or counts[dominant] < 0.6 * component.pixel_count:
            continue
        if any(
            max(
                abs(a - b)
                for a, b in zip(palette[index], palette[dominant], strict=True)
            )
            > 16
            for index in counts
        ):
            continue
        for run in component.runs:
            merged[run.y * width + run.start : run.y * width + run.end] = bytes(
                [dominant]
            ) * (run.end - run.start)
        changed = True
    if not changed:
        raise TraceError(ErrorCode.UNSUPPORTED_FEATURE)
    return Image.frombytes("L", indices.size, bytes(merged))


def index_crop(
    image: Image.Image,
    settings: Settings,
    mask: Image.Image | None = None,
    *,
    dark_merge_deadline: float | None = None,
) -> IndexedCrop:
    rgb = image.convert("RGB")
    source_alpha = image.getchannel("A")
    alpha, levels = _alpha_layers(source_alpha)
    samples, exact = _color_samples(image)
    palette = _palette(samples, exact, settings)
    if mask is None:
        indexed = _quantize(rgb, palette)
        indices = Image.frombytes("L", indexed.size, indexed.tobytes()).point(
            [min(index, len(palette) - 1) for index in range(256)]
        )
        decoded = indexed.convert("RGB")
    else:
        if source_alpha.getextrema() != (255, 255):
            raise TraceError(ErrorCode.UNSUPPORTED_FEATURE)
        indices = _masked_indices(rgb, mask, palette)
        indexed = Image.frombytes("P", indices.size, indices.tobytes())
        indexed.putpalette([value for color in palette for value in color])
        decoded = indexed.convert("RGB")
    if dark_merge_deadline is not None:
        if source_alpha.getextrema() != (255, 255):
            raise TraceError(ErrorCode.UNSUPPORTED_FEATURE)
        indices = _merge_dark_components(indices, palette, dark_merge_deadline)
        indexed = Image.frombytes("P", indices.size, indices.tobytes())
        indexed.putpalette([value for color in palette for value in color])
        decoded = indexed.convert("RGB")
    visible = source_alpha.point([0] + [255] * 255)
    colors = _difference(rgb, decoded).histogram(mask=visible)
    volume = sum(colors)
    alpha_error = ImageChops.difference(source_alpha, alpha).histogram(mask=visible)
    review = bool(
        sum(colors[25:]) > 0.03 * volume
        or (not exact and sum(colors[8:]) > 0.20 * volume)
        or sum(alpha_error[33:]) > 0.03 * volume
    )
    return IndexedCrop(indices, alpha, palette, levels, review)
