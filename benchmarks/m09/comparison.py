"""Run the same raster experiment for annotated benchmarks and local inspection."""

from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

from logo_vectorization.core import Config, DetectionResult, Page
from logo_vectorization.core.interfaces import LogoDetector
from logo_vectorization.ingestion import MemoryArtifactStore

from .attachment_review import require_attachment_review
from .experiment import Method, experimental_page

INSPECTION_METHODS: tuple[Method, ...] = (
    "baseline",
    "plane-edges",
    "plane-edges-guarded",
)


@dataclass(frozen=True)
class MethodResult:
    view: Page
    detections: DetectionResult
    reason: str
    reviewed_ids: tuple[str, ...] = ()


class ReviewMask(TypedDict):
    id: str
    mask: str
    raster: dict[str, object]


def compare_method(
    method: Method,
    page: Page,
    config: Config,
    store: MemoryArtifactStore,
    detector: LogoDetector,
) -> MethodResult:
    if method == "baseline":
        return MethodResult(
            page, detector.detect_logos(page, config), "original_preview"
        )
    foreground = "plane-edges" if method == "plane-edges-guarded" else method
    view, reason = experimental_page(page, store, foreground)
    detections = detector.detect_logos(view, config)
    if method == "plane-edges-guarded" and reason == "applied":
        detections, reviewed = require_attachment_review(detections, store)
        return MethodResult(view, detections, reason, reviewed)
    return MethodResult(view, detections, reason)


def write_attachment_masks(
    output: Path, result: MethodResult, store: MemoryArtifactStore
) -> list[ReviewMask]:
    attachments: list[ReviewMask] = []
    reviewed = set(result.reviewed_ids)
    for logo in result.detections.instances:
        if logo.id not in reviewed:
            continue
        assert logo.mask is not None
        name = f"attachment-review-{len(attachments) + 1:02}-mask.png"
        (output / name).write_bytes(store.resolve(logo.mask.artifact))
        attachments.append(
            {"id": logo.id, "mask": name, "raster": logo.mask.model_dump(mode="json")}
        )
    return attachments
