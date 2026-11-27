"""A benchmark-only classical foreground experiment for textured opaque sheets."""

from dataclasses import dataclass
from io import BytesIO
from typing import Literal

import numpy as np
from numpy.typing import NDArray
from PIL import Image
from scipy import ndimage as ndi  # type: ignore[import-untyped]

from logo_vectorization.core import ArtifactRef, Page, digest_bytes
from logo_vectorization.ingestion import MemoryArtifactStore


@dataclass(frozen=True)
class PlaneSettings:
    minimum_border_span: float = 34
    maximum_border_error: float = 14
    foreground_margin: float = 16
    minimum_foreground_delta: float = 28


@dataclass(frozen=True)
class EdgeSettings:
    minimum_boundary_contrast: float = 26
    minimum_supported_fraction: float = 0.35
    minimum_core_delta: float = 46


type ExperimentalMethod = Literal["plane", "plane-edges", "plane-edges-core"]
type Method = Literal[
    "baseline", "plane", "plane-edges", "plane-edges-core", "plane-edges-guarded"
]

SETTINGS = PlaneSettings()
EDGE_SETTINGS = EdgeSettings()
_NEIGHBORS = np.ones((3, 3), dtype=bool)


def _estimate_plane(
    image: Image.Image, settings: PlaneSettings
) -> tuple[NDArray[np.float64] | None, str, float]:
    if (
        image.mode != "RGBA"
        or min(image.size) < 8
        or image.width * image.height > 2_000_000
    ):
        return None, "unsupported_canvas", 0.0
    pixels: NDArray[np.uint8] = np.asarray(image)
    if np.any(pixels[..., 3] != 255):
        return None, "existing_alpha", 0.0
    width, height = image.size
    edge_x = np.rint(np.linspace(0, width - 1, 96)).astype(np.intp)
    edge_y = np.rint(np.linspace(1, height - 2, 96)).astype(np.intp)
    x = np.concatenate(
        (edge_x, edge_x, np.zeros_like(edge_y), np.full_like(edge_y, width - 1))
    )
    y = np.concatenate(
        (np.zeros_like(edge_x), np.full_like(edge_x, height - 1), edge_y, edge_y)
    )
    rgb = pixels[y, x, :3]
    low, high = np.percentile(rgb, (10, 90), axis=0)
    if np.max(high - low) < settings.minimum_border_span:
        return None, "low_border_span", 0.0
    design = np.column_stack((np.ones_like(x), x / (width - 1), y / (height - 1)))
    coefficients, _, _, _ = np.linalg.lstsq(design, rgb, rcond=None)
    errors = np.max(np.abs(rgb - design @ coefficients), axis=1)
    edge_error = float(np.percentile(errors, 95))
    if edge_error > settings.maximum_border_error:
        return None, "nonplanar_border", 0.0
    threshold = max(
        settings.minimum_foreground_delta, edge_error + settings.foreground_margin
    )
    gx = np.linspace(0.0, 1.0, width)[None, :, None]
    gy = np.linspace(0.0, 1.0, height)[:, None, None]
    background = coefficients[0] + gx * coefficients[1] + gy * coefficients[2]
    deviation = np.max(np.abs(pixels[..., :3] - background), axis=2)
    foreground = deviation > threshold
    # The experimental preview may only replace a backdrop. A border obstruction
    # or a near-full-page response has insufficient evidence for this approach.
    edge_ink = (
        foreground[0].any()
        or foreground[-1].any()
        or foreground[:, 0].any()
        or foreground[:, -1].any()
    )
    if edge_ink or np.mean(foreground) > 0.65:
        return None, "foreground_touches_border_or_fills_canvas", 0.0
    return deviation, "applied", threshold


def _edge_supported(
    rgb: NDArray[np.uint8],
    foreground: NDArray[np.bool_],
    settings: EdgeSettings,
) -> NDArray[np.bool_]:
    # Compare source colors on opposite sides of a four-pixel span. A threshold
    # on the binary mask alone would treat the edge of every smooth shadow as ink.
    smooth = ndi.gaussian_filter(rgb.astype(np.float32), sigma=(0.65, 0.65, 0))
    contrast = np.zeros(foreground.shape, dtype=np.float32)
    contrast[:, 2:-2] = np.max(np.abs(smooth[:, 4:] - smooth[:, :-4]), axis=2)
    vertical = np.max(np.abs(smooth[4:] - smooth[:-4]), axis=2)
    np.maximum(contrast[2:-2], vertical, out=contrast[2:-2])
    labels: NDArray[np.int32]
    labels, count = ndi.label(foreground, structure=_NEIGHBORS)
    boundary = foreground & ~ndi.binary_erosion(foreground, structure=_NEIGHBORS)
    totals = np.bincount(labels[boundary], minlength=count + 1)
    strong = boundary & (contrast >= settings.minimum_boundary_contrast)
    hits = np.bincount(labels[strong], minlength=count + 1)
    supported: NDArray[np.bool_] = hits >= settings.minimum_supported_fraction * totals
    supported[0] = False
    return supported[labels]


def plane_foreground(
    image: Image.Image,
    settings: PlaneSettings,
    method: ExperimentalMethod = "plane",
) -> tuple[Image.Image | None, str]:
    deviation, reason, threshold = _estimate_plane(image, settings)
    if deviation is None:
        return None, reason

    foreground = deviation > threshold
    has_foreground = bool(foreground.any())
    if method != "plane":
        # Classify components using the original boundary before tightening
        # the mask, so its new interior edges cannot manufacture support.
        foreground = _edge_supported(
            np.asarray(image)[..., :3], foreground, EDGE_SETTINGS
        )
    if method == "plane-edges-core":
        core = foreground & (
            deviation > max(EDGE_SETTINGS.minimum_core_delta, threshold)
        )
        labels: NDArray[np.int32]
        labels, count = ndi.label(foreground, structure=_NEIGHBORS)
        has_core = np.zeros(count + 1, dtype=bool)
        has_core[labels[core]] = True
        # Tighten only the components with core evidence. A separate component
        # with supported boundaries can be a real mark with lower contrast.
        foreground &= ~has_core[labels] | ndi.binary_dilation(
            core, structure=_NEIGHBORS
        )
    if has_foreground and not foreground.any():
        return None, "no_supported_foreground"
    return Image.fromarray(foreground.astype(np.uint8) * 255), reason


def experimental_page(
    page: Page,
    store: MemoryArtifactStore,
    method: ExperimentalMethod = "plane",
) -> tuple[Page, str]:
    preview = page.preview
    if preview is None or preview.width * preview.height > 2_000_000:
        return page, "unsupported_canvas"
    raw = store.resolve(preview.artifact)
    with Image.open(BytesIO(raw), formats=["PNG"]) as source:
        if source.size != (preview.width, preview.height):
            raise ValueError("preview dimensions disagree with page")
        mask, reason = plane_foreground(source.convert("RGBA"), SETTINGS, method)
    if mask is None:
        return page, reason
    preview_image = Image.new("RGBA", mask.size, (0, 0, 0, 255))
    preview_image.putalpha(mask)
    buffer = BytesIO()
    preview_image.save(buffer, "PNG")
    data = buffer.getvalue()
    digest = digest_bytes(data)
    ref = ArtifactRef(
        key=f"experimental/{digest}.png",
        content_type="image/png",
        sha256=digest,
        size_bytes=len(data),
    )
    store.publish({ref: data})
    return page.model_copy(
        update={"preview": preview.model_copy(update={"artifact": ref})}
    ), reason
