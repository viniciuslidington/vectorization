"""Public domain models and HTTP v2 schemas for library, documents, selections, and assets."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

from ...core import (
    BackgroundPolicy,
    BBox,
    DetectionResult,
    Route,
    SourceFormat,
)

type PageIndex = Annotated[int, Field(ge=0)]
type OriginID = Annotated[str, Field(min_length=1, max_length=128)]
type DocumentStatus = Literal["inspecting", "ready", "archived", "failed"]


class ProjectCreateRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1, max_length=160)


class ProjectUpdateRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1, max_length=160)


class ProjectSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    name: str
    document_count: int
    asset_count: int
    thumbnail_url: str | None = None
    created_at: datetime
    updated_at: datetime


class DocumentSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    project_id: UUID
    filename_display: str
    source_format: SourceFormat
    size_bytes: int
    status: DocumentStatus
    page_count: int
    created_at: datetime
    expires_at: datetime | None = None


class AssetSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    project_id: UUID
    document_id: UUID | None
    name: str
    preview_url: str
    svg_url: str
    strategy: str
    size_bytes: int
    sha256: str
    created_at: datetime


class AssetDetail(AssetSummary):
    job_id: UUID | None = None
    region_id: UUID | None = None
    view_box: dict[str, Any] = Field(default_factory=dict)
    quality: dict[str, Any] = Field(default_factory=dict)


class AssetUpdateRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1, max_length=160)


class JobSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    document_id: UUID
    kind: Literal["process", "inspect", "export"]
    status: Literal["queued", "running", "completed", "partial", "failed", "cancelled"]
    total: int
    finished: int
    stage: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    created_at: datetime
    finished_at: datetime | None = None


class ProjectDetail(ProjectSummary):
    documents: tuple[DocumentSummary, ...]
    assets: tuple[AssetSummary, ...]
    jobs: tuple[JobSummary, ...] = ()
    last_job: JobSummary | None = None


class PaginatedProjects(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: tuple[ProjectSummary, ...]
    next_cursor: str | None = None


class PaginatedAssets(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: tuple[AssetSummary, ...]
    next_cursor: str | None = None


class UploadCreateRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    project_id: UUID
    size: Annotated[int, Field(ge=1)]
    sha256: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-fA-F]{64}$")
    filename: str = Field(default="documento", max_length=256)


class UploadCreateResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    upload_id: UUID
    url: str
    headers: dict[str, str]
    expires_at: datetime


class CandidateStrategyView(BaseModel):
    model_config = ConfigDict(frozen=True)

    origin_id: str
    route: Route


class PageViewV2(BaseModel):
    model_config = ConfigDict(frozen=True)

    index: int
    width: float
    height: float
    preview_url: str | None
    detection: DetectionResult
    strategies: tuple[CandidateStrategyView, ...]


class RegionDraftV2(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    page_index: PageIndex
    bbox: BBox
    origin_ids: Annotated[tuple[OriginID, ...], Field(min_length=1, max_length=64)]
    enabled: bool
    background: BackgroundPolicy
    confirmed: bool = False

    @field_validator("bbox", mode="before")
    @classmethod
    def _coerce_bbox_list(cls, value: object) -> object:
        if isinstance(value, list):
            return tuple(value)
        return value


class RegionV2(RegionDraftV2):
    id: UUID


class SelectionV2(BaseModel):
    model_config = ConfigDict(frozen=True)

    revision: int
    actor: UUID | None = None
    regions: tuple[RegionV2, ...]


class SelectionWriteV2(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)

    expected_revision: Annotated[
        int,
        Field(
            ge=0,
            validation_alias=AliasChoices("expected_revision", "revision"),
        ),
    ]
    regions: Annotated[tuple[RegionDraftV2, ...], Field(max_length=256)]


class SelectionHistoryEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    revision: int
    actor_id: UUID | None
    created_at: datetime
    regions: tuple[RegionV2, ...]


class SelectionHistoryView(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: tuple[SelectionHistoryEntry, ...]


class DocumentDetailView(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    project_id: UUID
    filename_display: str
    source_format: SourceFormat
    size_bytes: int
    sha256: str
    status: DocumentStatus
    page_count: int
    pages: tuple[PageViewV2, ...]
    candidate_count: int
    selection: SelectionV2
    created_at: datetime
    expires_at: datetime | None = None


@dataclass(frozen=True)
class PurgeStats:
    """Counters reported by one retention/purge cycle (SPEC-15 LIB-08)."""

    projects_purged: int = 0
    documents_purged: int = 0
    assets_purged: int = 0
    uploads_purged: int = 0
    sources_archived: int = 0
    users_purged: int = 0
    orphan_blobs_deleted: int = 0
    bytes_purged: int = 0
