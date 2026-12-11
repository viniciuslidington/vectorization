"""Sandboxed M01+M02 document inspection and selection validation for /v2 library."""

from __future__ import annotations

import re
from dataclasses import dataclass
from uuid import UUID, uuid5

from ...core import (
    BackgroundPolicy,
    BBox,
    ComponentKind,
    ContentType,
    DetectionResult,
    Document,
    ErrorCode,
    InstanceStatus,
    Route,
    StageError,
    resolve_config,
)
from ...ingestion import MemoryArtifactStore
from ...pipeline import baseline_pipeline
from ..platform.errors import AppError
from .models import (
    CandidateStrategyView,
    PageViewV2,
    RegionDraftV2,
    RegionV2,
    SelectionV2,
    SelectionWriteV2,
)

MAX_DIRECT_UPLOAD_BYTES = 4 * 1024 * 1024
MAX_SELECTION_HISTORY = 50
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")


def sanitize_filename_display(
    filename: str | None, *, fallback: str = "documento"
) -> str:
    """Sanitize a display filename to at most 200 safe characters (LIB-03)."""
    if not filename:
        return fallback
    base = filename.replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = _CONTROL_CHARS_RE.sub("", base).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return fallback
    return cleaned[:200]


def _intersects(first: BBox, second: BBox) -> bool:
    a, b = first.root, second.root
    return max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])


def _make_region(document_id: UUID, draft: RegionDraftV2) -> RegionV2:
    origins = tuple(sorted(draft.origin_ids))
    coordinates = ",".join(format(value or 0.0, ".17g") for value in draft.bbox.root)
    identifier = uuid5(
        document_id, f"{draft.page_index}/{coordinates}/{'/'.join(origins)}"
    )
    return RegionV2(
        id=identifier,
        page_index=draft.page_index,
        bbox=draft.bbox,
        origin_ids=origins,
        enabled=draft.enabled,
        background=draft.background,
        confirmed=draft.confirmed,
    )


@dataclass(frozen=True)
class InspectedDocumentResult:
    """Output of sandboxed M01+M02 document inspection."""

    document: Document
    detections: tuple[DetectionResult, ...]
    artifacts: MemoryArtifactStore
    initial_regions: tuple[RegionV2, ...]


def _map_stage_error(exc: StageError) -> AppError:
    status = {
        ErrorCode.LIMIT_EXCEEDED: 413,
        ErrorCode.INVALID_INPUT: 422,
        ErrorCode.UNSUPPORTED_FEATURE: 422,
        ErrorCode.TIMEOUT: 408,
    }.get(exc.issue.code, 500)
    return AppError(
        status,
        exc.issue.code.value,
        exc.issue.message,
        issue=exc.issue,
    )


def inspect_document_bytes(
    data: bytes,
    *,
    document_id: UUID,
    max_input_bytes: int,
    max_pages: int,
    max_pixels: int,
) -> InspectedDocumentResult:
    """Run M01 (sandboxed subprocess) + M02 detection on untrusted document bytes."""
    decompressed_budget = max(32 * 1024**2, max_input_bytes * 2)
    config = resolve_config(
        {
            "limits.max_input_bytes": max_input_bytes,
            "limits.max_pages": max_pages,
            "limits.max_decoded_pixels_per_page": max_pixels,
            "limits.max_decompressed_bytes_per_document": decompressed_budget,
        }
    )
    store = MemoryArtifactStore(
        max_resident_bytes=max(48 * 1024**2, max_input_bytes * 3)
    )
    try:
        source = store.add_source(data, config=config)
        document, detections = baseline_pipeline(store).inspect(source, config)
    except StageError as exc:
        raise _map_stage_error(exc) from None

    regions = tuple(
        _make_region(
            document_id,
            RegionDraftV2(
                page_index=page.index,
                bbox=logo.bbox,
                origin_ids=(logo.id,),
                enabled=logo.status == InstanceStatus.DETECTED,
                background=BackgroundPolicy.PRESERVE,
            ),
        )
        for page, detection in zip(document.pages, detections, strict=True)
        for logo in detection.instances
    )
    if len(regions) > 256:
        raise AppError(
            413,
            "LIMIT_EXCEEDED",
            "Documento possui candidatos demais para edição.",
        )
    return InspectedDocumentResult(
        document=document,
        detections=detections,
        artifacts=store,
        initial_regions=regions,
    )


def validate_and_build_selection(
    *,
    document_id: UUID,
    document: Document,
    detections: tuple[DetectionResult, ...],
    actor_id: UUID,
    request: SelectionWriteV2,
) -> SelectionV2:
    """Validate selection edits against immutable detections (LIB-04)."""
    origins = {
        logo.id: (page.index, logo.bbox)
        for page, detection in zip(document.pages, detections, strict=True)
        for logo in detection.instances
    }
    regions: list[RegionV2] = []
    seen: set[UUID] = set()
    for draft in request.regions:
        if len(set(draft.origin_ids)) != len(draft.origin_ids):
            raise AppError(
                422,
                "INVALID_SELECTION",
                "A seleção contém identificadores de origem duplicados.",
            )
        for origin_id in draft.origin_ids:
            origin = origins.get(origin_id)
            if (
                origin is None
                or origin[0] != draft.page_index
                or not _intersects(origin[1], draft.bbox)
            ):
                raise AppError(
                    422,
                    "INVALID_SELECTION",
                    "A seleção não corresponde às detecções originais.",
                )
        if draft.confirmed:
            if not 0 <= draft.page_index < len(document.pages):
                raise AppError(
                    422,
                    "INVALID_SELECTION",
                    "Página inválida na seleção.",
                )
            page = document.pages[draft.page_index]
            detected = detections[draft.page_index].instances
            if (
                page.native_units != "pixel"
                or len(detected) != 1
                or draft.origin_ids != (detected[0].id,)
                or detected[0].status != InstanceStatus.NEEDS_REVIEW
                or draft.bbox != detected[0].bbox
            ):
                raise AppError(
                    422,
                    "INVALID_SELECTION",
                    "Confirmação manual inválida para esta região.",
                )
        candidate = _make_region(document_id, draft)
        if candidate.id in seen:
            raise AppError(
                422,
                "INVALID_SELECTION",
                "A seleção contém regiões duplicadas.",
            )
        seen.add(candidate.id)
        regions.append(candidate)

    return SelectionV2(
        revision=request.expected_revision + 1,
        actor=actor_id,
        regions=tuple(regions),
    )


def build_page_views(
    *,
    document_id: UUID,
    document: Document,
    detections: tuple[DetectionResult, ...],
    archived: bool,
) -> tuple[PageViewV2, ...]:
    """Build v2 PageView models with strategy annotations and preview URLs."""
    pages: list[PageViewV2] = []
    for page, detection in zip(document.pages, detections, strict=True):
        components = {part.id: part.kind for part in page.components}
        strategies: list[CandidateStrategyView] = []
        for logo in detection.instances:
            kinds = {
                components.get(key)
                for key in (*logo.component_ids, *logo.shared_dependency_ids)
            }
            if logo.status == InstanceStatus.NEEDS_REVIEW:
                route = Route.NEEDS_REVIEW
            elif ComponentKind.IMAGE in kinds:
                route = (
                    Route.HYBRID
                    if kinds & {ComponentKind.PATH, ComponentKind.TEXT}
                    else Route.RASTER_TRACING
                )
            elif kinds & {ComponentKind.PATH, ComponentKind.TEXT}:
                route = Route.NATIVE_EXTRACTION
            elif page.content_type == ContentType.RASTER:
                route = Route.RASTER_TRACING
            else:
                route = Route.NEEDS_REVIEW
            strategies.append(CandidateStrategyView(origin_id=logo.id, route=route))

        preview_url = (
            f"/v2/documents/{document_id}/pages/{page.index}/preview"
            if page.preview is not None and not archived
            else None
        )
        pages.append(
            PageViewV2(
                index=page.index,
                width=page.width,
                height=page.height,
                preview_url=preview_url,
                detection=detection,
                strategies=tuple(strategies),
            )
        )
    return tuple(pages)
