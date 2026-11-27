"""Detect an ambiguous attachment in a confirmed experimental raster group."""

from dataclasses import dataclass
from io import BytesIO
from math import hypot

import numpy as np
from numpy.typing import NDArray
from PIL import Image
from scipy import ndimage as ndi  # type: ignore[import-untyped]

from logo_vectorization.core import (
    DetectionResult,
    DetectionStatus,
    ErrorCode,
    InstanceStatus,
    Issue,
    Scope,
    Severity,
    Stage,
)
from logo_vectorization.ingestion import MemoryArtifactStore


@dataclass(frozen=True)
class AttachmentSettings:
    minimum_ink_fraction: float = 0.025
    minimum_component_fill: float = 0.25
    minimum_aspect_ratio: float = 0.55
    maximum_area_ratio: float = 0.20
    minimum_separation: float = 0.25


SETTINGS = AttachmentSettings()
_NEIGHBORS = np.ones((3, 3), dtype=bool)


def has_ambiguous_attachment(
    mask: NDArray[np.bool_], settings: AttachmentSettings = SETTINGS
) -> bool:
    """Identify a compact, separated mark attached to a much larger component."""
    labels: NDArray[np.int32]
    labels, count = ndi.label(mask, structure=_NEIGHBORS)
    if count < 2:
        return False
    ink = np.bincount(labels.ravel(), minlength=count + 1)
    components = []
    for label, box in enumerate(ndi.find_objects(labels), start=1):
        if box is None or ink[label] < settings.minimum_ink_fraction * mask.size:
            continue
        rows, columns = box
        width = columns.stop - columns.start
        height = rows.stop - rows.start
        area = width * height
        components.append((area, int(ink[label]), rows, columns, width, height))
    if len(components) < 2:
        return False
    dominant = max(components, key=lambda item: item[0])
    dominant_area, _, dominant_rows, dominant_cols, _, _ = dominant
    for area, pixels, rows, cols, width, height in components:
        if area > dominant_area * settings.maximum_area_ratio:
            continue
        shortest, longest = sorted((width, height))
        if (
            shortest < settings.minimum_aspect_ratio * longest
            or pixels < settings.minimum_component_fill * area
        ):
            continue
        dx = max(0, dominant_cols.start - cols.stop, cols.start - dominant_cols.stop)
        dy = max(0, dominant_rows.start - rows.stop, rows.start - dominant_rows.stop)
        if hypot(dx, dy) >= settings.minimum_separation * longest:
            return True
    return False


def require_attachment_review(
    result: DetectionResult, store: MemoryArtifactStore
) -> tuple[DetectionResult, tuple[str, ...]]:
    """Retain IDs and masks, and move only uncertain confirmations to review."""
    instances = []
    affected = []
    for logo in result.instances:
        if logo.status == InstanceStatus.DETECTED and logo.mask is not None:
            reference = logo.mask
            with Image.open(
                BytesIO(store.resolve(reference.artifact)), formats=["PNG"]
            ) as image:
                if image.size != (reference.width, reference.height):
                    raise ValueError(
                        "detector mask dimensions disagree with the artifact"
                    )
                if has_ambiguous_attachment(np.asarray(image.convert("L")) >= 128):
                    issue = Issue.create(
                        ErrorCode.DETECTION_AMBIGUOUS,
                        Scope.INSTANCE,
                        Stage.DETECTION,
                        logo.id,
                        severity=Severity.WARNING,
                    )
                    affected.append(logo.id)
                    logo = logo.model_copy(
                        update={
                            "status": InstanceStatus.NEEDS_REVIEW,
                            "issues": (*logo.issues, issue),
                        }
                    )
        instances.append(logo)
    if not affected:
        return result, ()
    warning = Issue.create(
        ErrorCode.DETECTION_AMBIGUOUS,
        Scope.PAGE,
        Stage.DETECTION,
        result.page_id,
        severity=Severity.WARNING,
    )
    issues = result.issues if warning in result.issues else (*result.issues, warning)
    return DetectionResult(
        page_id=result.page_id,
        status=DetectionStatus.NEEDS_REVIEW,
        instances=tuple(instances),
        issues=issues,
    ), tuple(affected)
