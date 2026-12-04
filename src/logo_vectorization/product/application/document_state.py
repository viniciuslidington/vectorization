"""Document state and selection rules shared by the storage adapters."""

from dataclasses import dataclass
from uuid import UUID, uuid4, uuid5

from ...core import (
    BackgroundPolicy,
    BBox,
    ComponentKind,
    ContentType,
    DetectionResult,
    Document,
    InstanceStatus,
    Route,
)
from ...ingestion import MemoryArtifactStore
from ..contracts import (
    CandidateStrategy,
    DocumentView,
    PageView,
    Region,
    RegionDraft,
    Selection,
    SelectionWrite,
)
from .errors import ApiError, _invalid_selection


def _intersects(first: BBox, second: BBox) -> bool:
    a, b = first.root, second.root
    return max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])


def _region(document_id: UUID, draft: RegionDraft) -> Region:
    origins = tuple(sorted(draft.origin_ids))
    coordinates = ",".join(format(value or 0.0, ".17g") for value in draft.bbox.root)
    identifier = uuid5(
        document_id, f"{draft.page_index}/{coordinates}/{'/'.join(origins)}"
    )
    return Region(
        id=identifier,
        page_index=draft.page_index,
        bbox=draft.bbox,
        origin_ids=origins,
        enabled=draft.enabled,
        background=draft.background,
        confirmed=draft.confirmed,
    )


@dataclass(frozen=True)
class Inspected:
    document: Document
    detections: tuple[DetectionResult, ...]
    store: MemoryArtifactStore


@dataclass
class StoredDocument:
    id: UUID
    inspected: Inspected
    selection: Selection

    @classmethod
    def create(
        cls, inspected: Inspected, identifier: UUID | None = None
    ) -> "StoredDocument":
        identifier = identifier or uuid4()
        regions = tuple(
            _region(
                identifier,
                RegionDraft(
                    page_index=page.index,
                    bbox=logo.bbox,
                    origin_ids=(logo.id,),
                    enabled=logo.status == InstanceStatus.DETECTED,
                    background=BackgroundPolicy.PRESERVE,
                ),
            )
            for page, detection in zip(
                inspected.document.pages, inspected.detections, strict=True
            )
            for logo in detection.instances
        )
        if len(regions) > 256:
            raise ApiError(
                413,
                "LIMIT_EXCEEDED",
                "Document has too many candidates for local editing.",
            )
        return cls(identifier, inspected, Selection(revision=0, regions=regions))

    def edit(self, actor: UUID, request: SelectionWrite) -> Selection:
        if self.selection.revision != request.expected_revision:
            raise ApiError(
                409, "REVISION_CONFLICT", "The selection revision has changed."
            )
        origins = {
            logo.id: (page.index, logo.bbox)
            for page, detection in zip(
                self.inspected.document.pages,
                self.inspected.detections,
                strict=True,
            )
            for logo in detection.instances
        }
        regions = []
        seen = set()
        for draft in request.regions:
            if len(set(draft.origin_ids)) != len(draft.origin_ids):
                raise _invalid_selection()
            for origin_id in draft.origin_ids:
                origin = origins.get(origin_id)
                if (
                    origin is None
                    or origin[0] != draft.page_index
                    or not _intersects(origin[1], draft.bbox)
                ):
                    raise _invalid_selection()
            if draft.confirmed:
                page = self.inspected.document.pages[draft.page_index]
                detected = self.inspected.detections[draft.page_index].instances
                if (
                    page.native_units != "pixel"
                    or len(detected) != 1
                    or draft.origin_ids != (detected[0].id,)
                    or detected[0].status != InstanceStatus.NEEDS_REVIEW
                    or draft.bbox != detected[0].bbox
                ):
                    raise _invalid_selection()
            candidate = _region(self.id, draft)
            if candidate.id in seen:
                raise _invalid_selection()
            seen.add(candidate.id)
            regions.append(candidate)
        self.selection = Selection(
            revision=request.expected_revision + 1,
            actor=actor,
            regions=tuple(regions),
        )
        return self.selection

    def view(self) -> DocumentView:
        pages = []
        for page, detection in zip(
            self.inspected.document.pages, self.inspected.detections, strict=True
        ):
            components = {part.id: part.kind for part in page.components}
            strategies = []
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
                strategies.append(CandidateStrategy(origin_id=logo.id, route=route))
            pages.append(
                PageView(
                    index=page.index,
                    width=page.width,
                    height=page.height,
                    detection=detection,
                    preview_url=f"/v1/documents/{self.id}/pages/{page.index}/preview"
                    if page.preview
                    else None,
                    strategies=tuple(strategies),
                )
            )
        return DocumentView(
            id=self.id,
            source_format=self.inspected.document.source_format,
            pages=tuple(pages),
            candidate_count=sum(len(page.detection.instances) for page in pages),
            selection=self.selection,
        )
