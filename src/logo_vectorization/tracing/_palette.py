"""Estimate flat color and opacity layers without smoothing source geometry."""

from collections import Counter
from dataclasses import dataclass
from itertools import accumulate
from math import ceil
from typing import cast

from PIL import Image, ImageChops, ImageFilter

from logo_vectorization.core import ErrorCode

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


def grayscale_bands(
    image: Image.Image, mask: Image.Image
) -> tuple[Image.Image, tuple[int, ...], int]:
    """Index a light-backed ink drawing, keeping its foreground mask exact."""
    gray = image.convert("L")
    if image.getchannel("A").getextrema() != (255, 255):
        raise TraceError(ErrorCode.UNSUPPORTED_FEATURE)
    if any(_difference(image.convert("RGB"), gray.convert("RGB")).histogram()[9:]):
        raise TraceError(ErrorCode.UNSUPPORTED_FEATURE)

    ink = gray.histogram(mask=mask)
    outside = gray.histogram(mask=ImageChops.invert(mask))
    inside_count, outside_count = sum(ink), sum(outside)
    if not inside_count or not outside_count:
        raise TraceError(ErrorCode.UNSUPPORTED_FEATURE)
    background = round(_median(outside, outside_count))
    if background < 200 or sum(outside[background - 16 : background + 17]) < (
        0.95 * outside_count
    ):
        raise TraceError(ErrorCode.UNSUPPORTED_FEATURE)
    dark = next(
        value
        for value, count in enumerate(accumulate(ink))
        if count * 10 >= inside_count * 3
    )
    if dark > 64 or background - dark < 128:
        raise TraceError(ErrorCode.UNSUPPORTED_FEATURE)

    # Nested bands share the dark interior, so thin gray rims do not need
    # separate inner and outer contours. Keep the lightest band in the ink mask.
    colors = tuple(
        round(dark + fraction * (background - dark))
        for fraction in (0, 0.25, 0.55, 0.83)
    )
    indices = gray.point(
        [
            min(range(len(colors)), key=lambda slot: abs(value - colors[slot]))
            for value in range(256)
        ]
    )
    return (
        Image.composite(indices, Image.new("L", gray.size, len(colors)), mask),
        colors,
        background,
    )


def opaque_backdrop(rgb: Image.Image, mask: Image.Image) -> tuple[float, ...]:
    """Require a reliably uniform color outside the detected foreground."""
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
    return background


def _masked_indices(
    rgb: Image.Image, mask: Image.Image, palette: tuple[RGB, ...]
) -> Image.Image:
    background = opaque_backdrop(rgb, mask)
    limit = 16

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


def index_crop(
    image: Image.Image, settings: Settings, mask: Image.Image | None = None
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
