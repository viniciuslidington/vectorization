"""Public domain models and HTTP v2 schemas for multi-user job processing (SPEC-16)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

type JobKind = Literal["process", "inspect", "export"]
type JobStatus = Literal[
    "queued", "running", "completed", "partial", "failed", "cancelled"
]
type JobStage = Literal["isolating", "extracting", "tracing", "evaluating"]
type RegionOutcomeStatus = Literal[
    "approved", "needs_review", "failed", "not_processed"
]


class JobCreateRequest(BaseModel):
    """Request payload for POST /v2/jobs."""

    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)

    document_id: UUID
    revision: int | None = Field(
        default=None,
        ge=0,
        validation_alias=AliasChoices("revision", "selection_revision"),
    )


class JobRegionView(BaseModel):
    """Per-region execution outcome returned inside JobDetailView."""

    model_config = ConfigDict(frozen=True)

    region_id: UUID
    position: int
    status: RegionOutcomeStatus
    outcome: dict[str, Any]
    asset_id: UUID | None = None
    effective_config_digest: str | None = None
    created_at: datetime


class JobSummaryView(BaseModel):
    """Summary representation of a queued/running/finished job."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    document_id: UUID | None = None
    kind: JobKind
    selection_revision: int
    status: JobStatus
    stage: JobStage | None = None
    total: int
    finished: int
    attempt: int
    max_attempts: int
    cancel_requested_at: datetime | None = None
    error_code: str | None = None
    error_message: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    updated_at: datetime
    finished_at: datetime | None = None


class JobDetailView(JobSummaryView):
    """Full job status including per-region outcomes and approved asset links."""

    regions: tuple[JobRegionView, ...] = ()


class PaginatedJobs(BaseModel):
    """Cursor-paginated list of jobs for GET /v2/jobs."""

    model_config = ConfigDict(frozen=True)

    items: tuple[JobSummaryView, ...]
    next_cursor: str | None = None


@dataclass(frozen=True)
class ExportJobTask:
    """Payload passed to the delivery export handler for `kind='export'` jobs."""

    job_id: UUID
    owner_id: UUID
    payload: dict[str, Any]


def compute_job_etag(job: JobSummaryView) -> str:
    """Compute a deterministic ETag from `(status, finished, updated_at)` (PROC-06)."""
    ts_us = int(job.updated_at.timestamp() * 1_000_000)
    return f'"{job.status}:{job.finished}:{ts_us}"'
