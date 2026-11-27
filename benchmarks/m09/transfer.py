"""Generate an independent synthetic corpus from authored, transformed SVGs."""

from collections.abc import Iterator
from dataclasses import dataclass
from io import BytesIO

import numpy as np
import resvg_py
from PIL import Image, ImageDraw

from logo_vectorization.core import BBox, digest_bytes

from .fixtures import Annotation, Family, Fixture

CANVAS = (540, 340)
SCALES = (0.5, 1.0, 1.5)
_VARIANTS = (
    ("simple-alpha", 1.0, "png"),
    ("simple-opaque", 1.0, "png"),
    ("ramp-png", 1.0, "png"),
    ("ramp-jpeg", 1.0, "jpg"),
    ("ramp-small-png", 0.5, "png"),
    ("ramp-small-jpeg", 0.5, "jpg"),
    ("ramp-large-png", 1.5, "png"),
    ("muted-ink", 1.0, "png"),
    ("nonplanar", 1.0, "png"),
    ("blank-soft-shadow", 1.0, "png"),
    ("blank-sharp-distractor", 1.0, "png"),
    ("logos-and-distractor", 1.0, "png"),
)


@dataclass(frozen=True)
class Mark:
    body: str
    color: str


MARKS = (
    Mark(
        '<path d="M10 8 Q50 -6 90 8 L90 64 Q70 89 50 94 Q30 89 10 64Z M31 28H69V58H31Z" fill-rule="evenodd"/>',
        "#203c75",
    ),
    Mark(
        '<path d="M6 83 L38 14 H57 L39 54 H56 L76 14 H94 L63 83 H45 L52 67 H33 L25 83Z"/>',
        "#8c3d26",
    ),
    Mark(
        '<path d="M4 14C27 87 73 87 96 14V34C74 108 26 108 4 34Z"/><circle cx="50" cy="24" r="12"/>',
        "#234b31",
    ),
    Mark(
        '<path d="M4 64C10 30 75 9 96 21L87 37C68 33 28 50 24 68C25 76 42 79 56 76L62 91C35 99 8 89 4 64Z"/>',
        "#553064",
    ),
    Mark(
        '<path d="M48 3 L60 33 L93 33 L68 55 L78 88 L48 67 L18 88 L28 55 L3 33 L37 33Z"/>',
        "#9e3b51",
    ),
    Mark(
        '<path d="M12 10H88V30H65V70H88V90H12V70H35V30H12Z"/><rect x="5" y="44" width="18" height="12"/><rect x="77" y="44" width="18" height="12"/>',
        "#295a61",
    ),
    Mark(
        '<ellipse cx="50" cy="50" rx="44" ry="39"/><path fill="none" stroke="#ecc452" stroke-width="10" d="M26 55L43 70L76 35"/>',
        "#2a535d",
    ),
    Mark(
        '<path d="M10 77L18 28L42 9L37 41L62 17L84 27L69 78L47 91L54 51L31 72Z"/>',
        "#843522",
    ),
    Mark(
        '<path d="M4 18H35V38H63V18H96V82H66V61H34V82H4Z M13 45H25V61H13Z M76 45H88V61H76Z" fill-rule="evenodd"/>',
        "#393b7c",
    ),
)


def _render(mark: Mark, transform: str, size: tuple[int, int]) -> Image.Image:
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size[0]}" height="{size[1]}" '
        f'viewBox="0 0 {CANVAS[0]} {CANVAS[1]}"><g transform="{transform}" '
        f'fill="{mark.color}">{mark.body}</g></svg>'
    )
    data = resvg_py.svg_to_bytes(svg_string=svg, skip_system_fonts=True)
    with Image.open(BytesIO(data), formats=["PNG"]) as image:
        if image.size != size:
            raise ValueError("transfer fixture renderer returned an unexpected size")
        return image.convert("RGBA")


def _background(board: int, seed: int, kind: str) -> Image.Image:
    if kind == "simple-alpha":
        return Image.new("RGBA", CANVAS)
    if kind == "simple-opaque":
        return Image.new("RGBA", CANVAS, (231, 234, 221, 255))

    width, height = CANVAS
    x = np.linspace(-0.5, 0.5, width)[None, :]
    y = np.linspace(-0.5, 0.5, height)[:, None]
    rng = np.random.default_rng(
        int.from_bytes(f"m09-transfer:{seed}:{board}".encode(), "big")
    )
    angle = (board + 0.4) * 2.2
    surface = 191 + 81 * (x * np.cos(angle) + y * np.sin(angle))
    grain = rng.normal(0, 1.3, size=surface.shape)
    if kind in {
        "ramp",
        "blank-soft-shadow",
        "blank-sharp-distractor",
        "logos-and-distractor",
        "muted-ink",
    }:
        center_x, center_y = (0.17 - board * 0.11, 0.03 + board * 0.045)
        distance = ((x - center_x) / 0.17) ** 2 + ((y - center_y) / 0.21) ** 2
        surface = surface - 48 * np.exp(-distance)
    if kind == "nonplanar":
        surface = surface + 46 * np.sin(21 * x + 13 * y) + 20 * np.cos(9 * y)
    rgb = np.stack(
        (surface + 7 + grain, surface + grain, surface - 12 - 25 * y + grain),
        axis=-1,
    )
    image = Image.fromarray(np.clip(np.rint(rgb), 0, 255).astype(np.uint8)).convert(
        "RGBA"
    )
    if kind in {"blank-sharp-distractor", "logos-and-distractor"}:
        draw = ImageDraw.Draw(image)
        # Paper swatch deliberately labeled as background scenery.
        draw.polygon(
            ((207, 135), (295, 119), (309, 176), (221, 193)), fill=(83, 85, 83, 255)
        )
    return image


def _layers(board: int, size: tuple[int, int]) -> Iterator[Image.Image]:
    transforms = (
        (
            "translate(36 104) rotate(-14) scale(1.03)",
            "translate(194 35) rotate(9) scale(1.38)",
            "translate(372 201) rotate(-6) scale(0.93)",
        ),
        (
            "translate(53 42) rotate(11) scale(1.29)",
            "translate(207 174) rotate(-8) scale(0.91)",
            "translate(376 69) rotate(5) scale(1.08)",
        ),
        (
            "translate(37 186) rotate(7) scale(0.96)",
            "translate(229 91) rotate(-16) scale(1.26)",
            "translate(385 34) rotate(13) scale(0.84)",
        ),
    )[board]
    for index, transform in enumerate(transforms):
        mark = MARKS[board * len(transforms) + index]
        yield _render(mark, transform, size)


def transfer_fixtures(seed: int) -> Iterator[Fixture]:
    """Render format pairs from the same raster and annotate alpha before encoding."""
    for board in range(3):
        family = Family(f"svg-sheet-{board + 1}", "transfer", "svg", (0, 0, 0))
        rendered_layers = {
            scale: tuple(
                _layers(board, (round(CANVAS[0] * scale), round(CANVAS[1] * scale)))
            )
            for scale in SCALES
        }
        for variant, scale, suffix in _VARIANTS:
            scene = "ramp" if variant.startswith("ramp-") else variant
            size = (round(CANVAS[0] * scale), round(CANVAS[1] * scale))
            page = _background(board, seed, scene)
            if page.size != size:
                page = page.resize(size, Image.Resampling.LANCZOS)
            annotations = []
            if not scene.startswith("blank-"):
                for layer in rendered_layers[scale]:
                    alpha = layer.getchannel("A")
                    mask = alpha.point(lambda amount: 255 if amount >= 128 else 0)
                    bounds = mask.getbbox()
                    assert bounds is not None
                    left, top, right, bottom = bounds
                    width, height = size
                    annotations.append(
                        Annotation(
                            BBox(
                                (
                                    left / width,
                                    top / height,
                                    right / width,
                                    bottom / height,
                                )
                            ),
                            mask,
                            False,
                            False,
                        )
                    )
                    if scene == "muted-ink":
                        layer = layer.copy()
                        layer.putalpha(alpha.point(lambda amount: round(amount * 0.37)))
                    page.alpha_composite(layer)

            buffer = BytesIO()
            if suffix == "jpg":
                page.convert("RGB").save(buffer, "JPEG", quality=44, subsampling=2)
            else:
                page.save(buffer, "PNG")
            tier = "simple" if scene.startswith("simple-") else "hard"
            yield Fixture(
                family,
                variant,
                tier,
                buffer.getvalue(),
                suffix,
                tuple(annotations),
                size,
                digest_bytes(page.tobytes()),
            )
