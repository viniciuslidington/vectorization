"""Fixed-canvas visual and geometric comparisons."""

import numpy as np
from numpy.typing import NDArray
from PIL import Image
from scipy import ndimage as ndi  # type: ignore[import-untyped]
from skimage.color import deltaE_ciede2000, rgb2lab
from skimage.metrics import structural_similarity

type Mask = NDArray[np.bool_]
type RGBA = NDArray[np.uint8]


def foreground(image: RGBA, reference: RGBA, mask: Mask | None) -> Mask | None:
    alpha = image[..., 3] >= 128
    if mask is None:
        opacity = reference[..., 3]
        border = np.concatenate(
            (opacity[0], opacity[-1], opacity[1:-1, 0], opacity[1:-1, -1])
        )
        return alpha if np.mean(border < 128) >= 0.95 else None
    outside = reference[~mask]
    if len(outside) == 0 or np.mean(outside[:, 3] < 128) >= 0.95:
        return alpha
    background = _opaque_background(outside)
    if background is None:
        return None
    return alpha & (_background_distance(image, background) > 16)


def _opaque_background(outside: RGBA) -> NDArray[np.float64] | None:
    opaque = outside[:, 3] >= 254
    if np.mean(opaque) < 0.95:
        return None
    outside = outside[opaque, :3].astype(np.int16)
    background = np.asarray(np.median(outside, axis=0), dtype=np.float64)
    consistent = np.max(np.abs(outside - background), axis=1) <= 16
    if np.mean(consistent) < 0.95:
        return None
    return background


def _background_distance(
    image: RGBA, background: NDArray[np.float64]
) -> NDArray[np.float64]:
    return np.max(np.abs(image[..., :3].astype(np.int16) - background), axis=2)


def _labels(mask: Mask, *, holes: bool) -> tuple[NDArray[np.int32], int]:
    if holes:
        labels, count = ndi.label(~mask)
        exterior = np.unique(
            np.concatenate((labels[0], labels[-1], labels[:, 0], labels[:, -1]))
        )
        remap = np.ones(count + 1, dtype=np.int32)
        remap[exterior] = 0
        remap[0] = 0
        return remap.cumsum(dtype=np.int32)[labels] * remap[labels], int(remap.sum())
    labels, count = ndi.label(mask, structure=np.ones((3, 3), dtype=bool))
    return labels, count


def _same_regions(
    first: NDArray[np.int32], second: NDArray[np.int32], count: int
) -> bool:
    overlap = (first > 0) & (second > 0)
    paired = first[overlap].astype(np.int64) * (count + 1) + second[overlap]
    pairs = np.unique(paired)
    one_to_one = (
        pairs.size == count
        and np.unique(pairs // (count + 1)).size == count
        and np.unique(pairs % (count + 1)).size == count
    )
    if not one_to_one:
        return False
    # Avoid counting a surviving speck as preservation of a required hole or
    # component. Each paired region must retain half its area in both directions.
    return all(
        np.all(
            2 * np.bincount(labels[overlap], minlength=count + 1)[1:]
            >= np.bincount(labels.ravel(), minlength=count + 1)[1:]
        )
        for labels in (first, second)
    )


def _singleton_holes(mask: Mask) -> Mask:
    enclosed = np.asarray(
        ndi.binary_erosion(mask, structure=np.array(((0, 1, 0), (1, 0, 1), (0, 1, 0)))),
        dtype=np.bool_,
    )
    return ~mask & enclosed


def jpeg_topology_masks(
    expected: Mask, observed: Mask, source: RGBA
) -> tuple[Mask, Mask]:
    """Use source color to corroborate singleton holes in a detected JPEG mask."""
    if expected.all() or not np.all(source[..., 3] == 255):
        return expected, observed
    background = _opaque_background(source[~expected])
    if background is None:
        return expected, observed
    # A detected single pixel only counts as a hole if it still looks like
    # background at half the normal color-contrast tolerance.
    unsupported = _singleton_holes(expected) & (
        _background_distance(source, background) > 8
    )
    return expected | unsupported, observed | (unsupported & _singleton_holes(observed))


def geometry(
    expected: Mask, observed: Mask, *, topology_masks: tuple[Mask, Mask] | None = None
) -> dict[str, float]:
    result: dict[str, float] = {}
    union = expected | observed
    if union.any():
        result["foreground_iou"] = float((expected & observed).sum() / union.sum())
    topology = True
    topology_expected, topology_observed = topology_masks or (expected, observed)
    for name, holes in (("components", False), ("holes", True)):
        original, original_count = _labels(topology_expected, holes=holes)
        candidate, candidate_count = _labels(topology_observed, holes=holes)
        result[f"reference_{name}"] = original_count
        result[f"candidate_{name}"] = candidate_count
        topology &= original_count == candidate_count and _same_regions(
            original, candidate, original_count
        )
    if expected.any():
        result["topology"] = float(topology)
    if expected.any() and observed.any():
        original_edge = expected & ~ndi.binary_erosion(expected)
        candidate_edge = observed & ~ndi.binary_erosion(observed)
        distances = np.concatenate(
            (
                ndi.distance_transform_edt(~original_edge)[candidate_edge],
                ndi.distance_transform_edt(~candidate_edge)[original_edge],
            )
        )
        result["contour_p50_px"], result["contour_p95_px"] = np.percentile(
            distances, [50, 95]
        ).tolist()
    return result


def colors(
    reference: RGBA, candidate: RGBA, expected: Mask, observed: Mask
) -> dict[str, float]:
    opaque = (reference[..., 3] >= 254) & (candidate[..., 3] >= 254)
    interior = ndi.binary_erosion(expected & observed & opaque, iterations=1)
    count = int(interior.sum())
    result: dict[str, float] = {"color_eligible_pixels": count}
    if count:
        original = rgb2lab(reference[interior, :3])
        output = rgb2lab(candidate[interior, :3])
        distances = deltaE_ciede2000(original, output)  # type: ignore[no-untyped-call]
        result["delta_e00_p50"], result["delta_e00_p95"] = np.percentile(
            distances, [50, 95]
        ).tolist()
    return result


def similarity(
    reference: Image.Image,
    candidate: Image.Image,
    roi: Mask | None,
    backgrounds: tuple[tuple[float, float, float], ...],
) -> float | None:
    box = None
    if roi is not None and roi.any():
        box = Image.fromarray(roi).getbbox()
    if box:
        left, top, right, bottom = box
        crop = (
            max(0, left - 3),
            max(0, top - 3),
            min(reference.width, right + 3),
            min(reference.height, bottom + 3),
        )
        reference, candidate = reference.crop(crop), candidate.crop(crop)
    window = min(7, *reference.size)
    window -= (window + 1) % 2
    if window < 3:
        return None
    scores = []
    for background in backgrounds:
        base = Image.new(
            "RGBA", reference.size, (*[round(value * 255) for value in background], 255)
        )
        original = np.asarray(Image.alpha_composite(base, reference).convert("RGB"))
        observed = np.asarray(Image.alpha_composite(base, candidate).convert("RGB"))
        score = structural_similarity(  # type: ignore[no-untyped-call]
            original, observed, win_size=window, channel_axis=-1, data_range=255
        )
        scores.append(score)
    return float(min(scores))
