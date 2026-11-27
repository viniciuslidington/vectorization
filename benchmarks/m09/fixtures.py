"""Author deterministic multi-logo sheets and their complete-instance annotations."""

from collections.abc import Iterator
from dataclasses import dataclass
from io import BytesIO

import numpy as np
from PIL import Image, ImageDraw

from logo_vectorization.core import BBox

WIDTH, HEIGHT = 420, 300
EDGE = 78
ANNOTATION_VERSION = 1


@dataclass(frozen=True)
class Family:
    name: str
    split: str
    outline: str
    color: tuple[int, int, int]


FAMILIES = (
    Family("notched-block", "dev", "notch", (27, 66, 137)),
    Family("oval-ring", "dev", "oval", (106, 28, 51)),
    Family("slanted-shield", "dev", "shield", (26, 85, 53)),
    Family("staircase", "held-out", "stair", (39, 59, 140)),
    Family("octagon-ring", "held-out", "octagon", (116, 43, 28)),
    Family("bow-mark", "held-out", "bow", (30, 85, 75)),
    Family("cross-seal", "validation", "cross", (44, 70, 129)),
    Family("notched-pennant", "validation", "pennant", (107, 38, 69)),
    Family("rounded-tab", "validation", "tab", (33, 102, 61)),
)

VARIANTS = (
    "simple-alpha",
    "simple-opaque",
    "irregular",
    "texture",
    "texture-jpeg",
    "nonplanar",
    "near",
    "overlap",
    "detached",
    "jpeg",
    "blank-texture",
    "blank-interior",
)


VALIDATION_VARIANTS = VARIANTS + (
    "shadow-marks",
    "shadow-jpeg",
    "weak-ink",
    "mixed-ink",
    "blank-cast-shadow",
)


@dataclass(frozen=True)
class Annotation:
    box: BBox
    mask: Image.Image
    occluded: bool
    detached: bool


@dataclass(frozen=True)
class Fixture:
    family: Family
    variant: str
    tier: str
    input: bytes
    suffix: str
    annotations: tuple[Annotation, ...]
    size: tuple[int, int] = (WIDTH, HEIGHT)
    render_sha256: str | None = None

    @property
    def name(self) -> str:
        return f"{self.family.name}/{self.variant}"


def _symbol(family: Family, detached: bool) -> Image.Image:
    mask = Image.new("L", (EDGE, EDGE + (24 if detached else 0)))
    draw = ImageDraw.Draw(mask)
    n = EDGE - 1
    if family.outline == "notch":
        draw.polygon(
            [(0, 0), (n, 0), (n, 21), (31, 21), (31, 57), (n, 57), (n, n), (0, n)],
            fill=255,
        )
    elif family.outline == "oval":
        draw.ellipse((0, 0, n, n), fill=255)
        draw.ellipse((21, 14, 61, 62), fill=0)
    elif family.outline == "shield":
        draw.polygon([(0, 10), (54, 0), (n, 21), (57, 68), (23, n), (3, 61)], fill=255)
    elif family.outline == "stair":
        draw.polygon(
            [(0, 0), (n, 0), (n, 23), (54, 23), (54, 51), (28, 51), (28, n), (0, n)],
            fill=255,
        )
    elif family.outline == "octagon":
        draw.polygon(
            [(18, 0), (59, 0), (n, 19), (n, 59), (59, n), (18, n), (0, 59), (0, 19)],
            fill=255,
        )
        draw.polygon([(25, 38), (38, 20), (53, 38), (38, 56)], fill=0)
    elif family.outline == "cross":
        draw.polygon(
            [
                (25, 0),
                (54, 0),
                (54, 23),
                (n, 23),
                (n, 53),
                (54, 53),
                (54, n),
                (25, n),
                (25, 53),
                (0, 53),
                (0, 23),
                (25, 23),
            ],
            fill=255,
        )
        draw.ellipse((33, 32, 47, 46), fill=0)
    elif family.outline == "pennant":
        draw.polygon([(0, 0), (n, 7), (55, 39), (n, 74), (0, n), (12, 46)], fill=255)
    elif family.outline == "tab":
        draw.rounded_rectangle((0, 0, n, n), radius=14, fill=255)
        draw.rectangle((24, 29, 52, n), fill=0)
    else:
        draw.polygon([(0, 0), (38, 26), (n, 0), (n, n), (38, 51), (0, n)], fill=255)
    if detached:
        draw.rectangle((5, 88, 71, 96), fill=255)
    return mask


def _background(variant: str, rng: np.random.Generator) -> Image.Image:
    if variant == "simple-alpha":
        return Image.new("RGBA", (WIDTH, HEIGHT))
    if variant not in {
        "texture",
        "texture-jpeg",
        "nonplanar",
        "blank-texture",
        "blank-interior",
        "shadow-marks",
        "shadow-jpeg",
        "weak-ink",
        "mixed-ink",
        "blank-cast-shadow",
    }:
        return Image.new("RGBA", (WIDTH, HEIGHT), (249, 248, 245, 255))
    y, x = np.indices((HEIGHT, WIDTH), dtype=np.float64)
    horizontal, vertical = rng.uniform(49, 66, size=2) * rng.choice((-1, 1), size=2)
    plane = (
        182 + horizontal * (x / (WIDTH - 1) - 0.5) + vertical * (y / (HEIGHT - 1) - 0.5)
    )
    phase_x, phase_y = rng.uniform(0, 2 * np.pi, size=2)
    weave = 7 * np.sin(x * 0.43 + phase_x) * np.cos(y * 0.27 + phase_y)
    if variant == "nonplanar":
        weave += 45 * np.sin(x * 0.047 + y * 0.039 + phase_y)
    elif variant == "blank-interior":
        distance = ((x - WIDTH * 0.5) / (WIDTH * 0.14)) ** 2 + (
            (y - HEIGHT * 0.5) / (HEIGHT * 0.12)
        ) ** 2
        weave -= 65 * np.exp(-distance)
    elif variant in {"shadow-marks", "shadow-jpeg"}:
        cx, cy = rng.uniform(0.38, 0.62, size=2)
        distance = ((x / WIDTH - cx) / 0.15) ** 2 + ((y / HEIGHT - cy) / 0.11) ** 2
        weave -= 62 * np.exp(-distance)
    elif variant == "blank-cast-shadow":
        # An interior soft-edged cast shadow has a different profile from the
        # Gaussian control, while keeping the same plausible planar border.
        horizontal = np.maximum(np.abs(x - WIDTH * 0.49) - 66, 0)
        vertical = np.maximum(np.abs(y - HEIGHT * 0.53) - 28, 0)
        weave -= 55 * np.exp(-(horizontal**2 + vertical**2) / 260)
    noise = rng.integers(-3, 4, size=x.shape)
    tone = plane + weave + noise
    rgb = np.stack((tone + 12, tone, tone - 8), axis=-1)
    return Image.fromarray(np.clip(np.rint(rgb), 0, 255).astype(np.uint8)).convert(
        "RGBA"
    )


def _layout(variant: str) -> tuple[tuple[int, int], ...]:
    if variant.startswith("blank-"):
        return ()
    if variant == "near":
        return ((33, 56), (118, 56), (285, 152))
    if variant == "overlap":
        return ((33, 47), (88, 66), (276, 159))
    if variant in {"irregular", "texture-jpeg", "jpeg", "shadow-jpeg"}:
        return ((19, 155), (135, 24), (268, 133), (339, 27))
    return ((27, 43), (176, 137), (326, 63))


def make_fixture(family: Family, variant: str, seed: int) -> Fixture:
    # Seed each case independently so selecting a split does not change its fixtures.
    seed_bytes = f"m09:{seed}:{family.name}:{variant}".encode()
    rng = np.random.default_rng(int.from_bytes(seed_bytes, "big"))
    page = _background(variant, rng)
    detached = variant == "detached"
    symbol = _symbol(family, detached)
    annotations: list[Annotation] = []
    visible_layers: list[np.ndarray[tuple[int, int], np.dtype[np.bool_]]] = []
    for index, (left, top) in enumerate(_layout(variant)):
        dx, dy = rng.integers(-2, 3, size=2)
        x, y = left + int(dx), top + int(dy)
        sheet = Image.new("L", page.size)
        sheet.paste(symbol, (x, y))
        complete_mask = np.asarray(sheet) > 0
        for index, previous in enumerate(visible_layers):
            if np.any(previous & complete_mask):
                old = annotations[index]
                annotations[index] = Annotation(old.box, old.mask, True, old.detached)
            previous &= ~complete_mask
        visible_layers.append(complete_mask)
        ink = (*family.color, 255)
        if variant == "weak-ink" or (variant == "mixed-ink" and index % 2 == 0):
            layer = Image.new("RGBA", page.size, ink)
            ink_layer = Image.blend(page, layer, 0.29)
            page.paste(ink_layer, (0, 0), sheet)
        else:
            page.paste(ink, (0, 0, *page.size), sheet)
        bounds = sheet.getbbox()
        assert bounds is not None
        x0, y0, x1, y1 = bounds
        annotations.append(
            Annotation(
                BBox((x0 / WIDTH, y0 / HEIGHT, x1 / WIDTH, y1 / HEIGHT)),
                sheet,
                False,
                detached,
            )
        )
    suffix = "jpg" if variant in {"jpeg", "texture-jpeg", "shadow-jpeg"} else "png"
    stream = BytesIO()
    if suffix == "jpg":
        page.convert("RGB").save(stream, "JPEG", quality=34, subsampling=2)
    else:
        page.save(stream, "PNG")
    tier = "simple" if variant.startswith("simple-") else "hard"
    return Fixture(family, variant, tier, stream.getvalue(), suffix, tuple(annotations))


def fixtures(split: str, seed: int) -> Iterator[Fixture]:
    for family in FAMILIES:
        if family.split == split:
            for variant in VALIDATION_VARIANTS if split == "validation" else VARIANTS:
                yield make_fixture(family, variant, seed)
