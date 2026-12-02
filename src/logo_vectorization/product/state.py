"""Bounded, expiring workspace state for the single-process local prototype."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from secrets import token_urlsafe
from threading import RLock
from time import monotonic
from uuid import UUID, uuid4, uuid5

from ..core import (
    BackgroundPolicy,
    BBox,
    ComponentKind,
    ContentType,
    DetectionResult,
    Document,
    InstanceStatus,
    Issue,
    Route,
    digest_bytes,
)
from ..ingestion import MemoryArtifactStore
from .contracts import (
    CandidateStrategy,
    DocumentView,
    PageView,
    Region,
    RegionDraft,
    Selection,
    SelectionWrite,
    WorkspaceAccess,
)


class ApiError(Exception):
    def __init__(
        self, status: int, code: str, message: str, *, issue: Issue | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.issue = issue


def _unauthorized() -> ApiError:
    return ApiError(401, "UNAUTHORIZED", "Workspace authentication required.")


def _missing() -> ApiError:
    return ApiError(404, "NOT_FOUND", "Resource not found.")


def _invalid_selection() -> ApiError:
    return ApiError(
        422,
        "INVALID_SELECTION",
        "Selection is inconsistent with the original detections.",
    )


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


@dataclass
class Workspace:
    id: UUID
    expires: float
    documents: dict[UUID, StoredDocument] = field(default_factory=dict)
    pending_uploads: int = 0


class Registry:
    def __init__(
        self,
        *,
        ttl_seconds: int = 3600,
        clock: Callable[[], float] = monotonic,
        max_workspaces: int = 32,
        max_documents: int = 6,
        max_per_workspace: int = 3,
    ) -> None:
        if min(ttl_seconds, max_workspaces, max_documents, max_per_workspace) < 1:
            raise ValueError("workspace limits must be positive")
        self.ttl_seconds = ttl_seconds
        self._clock = clock
        self._max_workspaces = max_workspaces
        self._max_documents = max_documents
        self._max_per_workspace = max_per_workspace
        self._workspaces: dict[str, Workspace] = {}
        self._pending_uploads = 0
        self._lock = RLock()

    def _expire(self) -> None:
        now = self._clock()
        for key in tuple(self._workspaces):
            if self._workspaces[key].expires <= now:
                self._workspaces.pop(key).documents.clear()

    def purge_expired(self) -> None:
        with self._lock:
            self._expire()

    def _lookup(self, key: str) -> Workspace:
        self._expire()
        workspace = self._workspaces.get(key)
        if workspace is None:
            raise _unauthorized()
        return workspace

    def create(self) -> WorkspaceAccess:
        with self._lock:
            self._expire()
            if len(self._workspaces) >= self._max_workspaces:
                raise ApiError(429, "CAPACITY", "Workspace capacity reached.")
            token = token_urlsafe(32)
            key = digest_bytes(token.encode("ascii"))
            workspace = Workspace(uuid4(), self._clock() + self.ttl_seconds)
            self._workspaces[key] = workspace
            return WorkspaceAccess(
                workspace_id=workspace.id, token=token, expires_in=self.ttl_seconds
            )

    def authenticate(self, token: str) -> str:
        if len(token) != 43 or not token.isascii():
            raise _unauthorized()
        key = digest_bytes(token.encode("ascii"))
        with self._lock:
            self._lookup(key)
        return key

    def revoke(self, key: str) -> None:
        with self._lock:
            self._lookup(key)
            self._workspaces.pop(key).documents.clear()

    @contextmanager
    def upload_slot(self, key: str) -> Iterator[None]:
        with self._lock:
            workspace = self._lookup(key)
            stored = sum(len(item.documents) for item in self._workspaces.values())
            if (
                self._pending_uploads >= 2
                or stored + self._pending_uploads >= self._max_documents
                or len(workspace.documents) + workspace.pending_uploads
                >= self._max_per_workspace
            ):
                raise ApiError(429, "CAPACITY", "Document or upload capacity reached.")
            workspace.pending_uploads += 1
            self._pending_uploads += 1
        try:
            yield
        finally:
            with self._lock:
                workspace.pending_uploads -= 1
                self._pending_uploads -= 1

    def add(self, key: str, inspected: Inspected) -> DocumentView:
        with self._lock:
            workspace = self._lookup(key)
            stored = StoredDocument.create(inspected)
            view = stored.view()
            workspace.documents[stored.id] = stored
            return view

    def _document(self, key: str, identifier: UUID) -> StoredDocument:
        stored = self._lookup(key).documents.get(identifier)
        if stored is None:
            raise _missing()
        return stored

    def document(self, key: str, identifier: UUID) -> DocumentView:
        with self._lock:
            return self._document(key, identifier).view()

    def delete(self, key: str, identifier: UUID) -> None:
        with self._lock:
            self._document(key, identifier)
            del self._lookup(key).documents[identifier]

    def preview(self, key: str, identifier: UUID, index: int) -> bytes:
        with self._lock:
            inspected = self._document(key, identifier).inspected
            if not 0 <= index < len(inspected.document.pages):
                raise _missing()
            ref = inspected.document.pages[index].preview
            if ref is None:
                raise _missing()
            return inspected.store.resolve(ref.artifact)

    def edit(self, key: str, identifier: UUID, request: SelectionWrite) -> Selection:
        with self._lock:
            document = self._document(key, identifier)
            return document.edit(self._lookup(key).id, request)

    def capture(
        self, key: str, identifier: UUID, revision: int
    ) -> tuple[Inspected, Selection]:
        with self._lock:
            document = self._document(key, identifier)
            if document.selection.revision != revision:
                raise ApiError(
                    409, "REVISION_CONFLICT", "The selection revision has changed."
                )
            return document.inspected, document.selection

    def owns_document(self, key: str, identifier: UUID) -> bool:
        with self._lock:
            self._expire()
            owner = self._workspaces.get(key)
            return owner is not None and identifier in owner.documents
