"""HTTP v1 contracts for local workspace inspection and editable selections."""

from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from ..core import (
    BackgroundPolicy,
    BBox,
    DetectionResult,
    InstanceOutcome,
    Issue,
    Route,
    SourceFormat,
)

type PageIndex = Annotated[int, Field(ge=0)]
type OriginID = Annotated[str, Field(min_length=1, max_length=128)]
type OutlineStyle = Literal["none", "white", "black"]

STANDARD_PRINT_PIXELS = 40_000_000
OUTLINE_SUFFIX: dict[OutlineStyle, str] = {
    "none": "",
    "white": "-contorno-branco",
    "black": "-contorno-preto",
}
OUTLINE_BUDGET_EXIT = 70


class ProductModel(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")


class WorkspaceAccess(ProductModel):
    workspace_id: UUID
    token: str
    expires_in: int


class PrintRequest(ProductModel):
    width_mm: Annotated[int, Field(ge=10, le=2000)]
    height_mm: Annotated[int, Field(ge=10, le=2000)]
    margin_mm: Annotated[int, Field(ge=0, lt=1000)] = 0
    format: Literal["pdf", "png", "svg"]
    dpi: Literal[150, 300, 600] = 300
    outline: OutlineStyle = "none"


class ErrorDetail(ProductModel):
    code: str
    message: str
    issue: Issue | None


class ErrorEnvelope(ProductModel):
    error: ErrorDetail


class RegionDraft(ProductModel):
    page_index: PageIndex
    bbox: BBox
    origin_ids: Annotated[tuple[OriginID, ...], Field(min_length=1, max_length=64)]
    enabled: bool
    background: BackgroundPolicy
    confirmed: bool = False


class Region(RegionDraft):
    id: UUID


class Selection(ProductModel):
    revision: int
    actor: UUID | None = None
    regions: tuple[Region, ...]


class SelectionWrite(ProductModel):
    expected_revision: Annotated[int, Field(ge=0)]
    regions: Annotated[tuple[RegionDraft, ...], Field(max_length=256)]


class CandidateStrategy(ProductModel):
    origin_id: str
    route: Route


class PageView(ProductModel):
    index: int
    width: float
    height: float
    preview_url: str | None
    detection: DetectionResult
    strategies: tuple[CandidateStrategy, ...]


class DocumentView(ProductModel):
    id: UUID
    source_format: SourceFormat
    pages: tuple[PageView, ...]
    candidate_count: int
    selection: Selection


class JobStart(ProductModel):
    selection_revision: Annotated[int, Field(ge=0)]


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"


class RegionResult(ProductModel):
    region_id: UUID
    outcome: InstanceOutcome
    effective_config_digest: str | None = None
    asset_url: str | None = None


class JobView(ProductModel):
    id: UUID
    document_id: UUID
    selection_revision: int
    status: JobStatus
    total: int
    finished: int
    regions: tuple[RegionResult, ...]
    bundle_url: str | None = None
    pdf_url: str | None = None
    issue: Issue | None = None
