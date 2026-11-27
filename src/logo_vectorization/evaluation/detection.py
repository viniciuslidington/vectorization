"""One-to-one matching for annotated page-level detection benchmarks."""

from dataclasses import dataclass

import numpy as np
from scipy.optimize import linear_sum_assignment  # type: ignore[import-untyped]

from ..core.coordinates import BBox


@dataclass(frozen=True)
class DetectionScores:
    matches: tuple[tuple[int, int, float], ...]
    false_positives: tuple[int, ...]
    false_negatives: tuple[int, ...]
    splits: tuple[int, ...]
    merges: tuple[int, ...]
    exact_count: bool

    @property
    def precision(self) -> float | None:
        total = len(self.matches) + len(self.false_positives)
        return len(self.matches) / total if total else None

    @property
    def recall(self) -> float | None:
        total = len(self.matches) + len(self.false_negatives)
        return len(self.matches) / total if total else None

    @property
    def f1(self) -> float | None:
        hits = 2 * len(self.matches)
        total = hits + len(self.false_positives) + len(self.false_negatives)
        return hits / total if total else None


def score_detection(
    expected: tuple[BBox, ...], predicted: tuple[BBox, ...]
) -> DetectionScores:
    """Maximize valid match count, then total IoU, in supplied canonical order."""
    if max(len(expected), len(predicted)) > 2048:
        raise ValueError("detection matching requires at most 2048 boxes per side")
    left = np.asarray([box.root for box in expected], dtype=float).reshape(-1, 4)
    right = np.asarray([box.root for box in predicted], dtype=float).reshape(-1, 4)
    dimensions = np.maximum(
        0,
        np.minimum(left[:, None, 2:], right[None, :, 2:])
        - np.maximum(left[:, None, :2], right[None, :, :2]),
    )
    intersection = dimensions.prod(axis=2)
    areas_a = (left[:, 2:] - left[:, :2]).prod(axis=1)[:, None]
    areas_b = (right[:, 2:] - right[:, :2]).prod(axis=1)[None, :]
    union = areas_a + areas_b - intersection
    iou = np.divide(intersection, union, out=np.zeros_like(union), where=union > 0)
    related = (intersection > 0) & (intersection >= 0.20 * np.minimum(areas_a, areas_b))
    eligible = (iou >= 0.75) | np.isclose(iou, 0.75, rtol=0, atol=1e-12)
    weights = np.where(eligible, max(iou.shape) + 1 + iou, 0)
    rows, cols = linear_sum_assignment(weights, maximize=True)
    matches = tuple(
        (int(i), int(j), float(iou[i, j]))
        for i, j in zip(rows, cols, strict=True)
        if weights[i, j] > 0
    )
    matched_sources = {i for i, _, _ in matches}
    matched_predictions = {j for _, j, _ in matches}
    return DetectionScores(
        matches,
        tuple(i for i in range(len(predicted)) if i not in matched_predictions),
        tuple(i for i in range(len(expected)) if i not in matched_sources),
        tuple(np.flatnonzero(related.sum(axis=1) > 1).tolist()),
        tuple(np.flatnonzero(related.sum(axis=0) > 1).tolist()),
        len(expected) == len(predicted),
    )
