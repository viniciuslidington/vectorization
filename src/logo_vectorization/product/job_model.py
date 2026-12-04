"""Job state, region processing and publication rules shared by both queues."""

import json
from dataclasses import dataclass, field
from io import BytesIO
from re import fullmatch
from time import monotonic
from uuid import UUID
from zipfile import ZIP_DEFLATED, ZipFile

from ..core import (
    Config,
    ErrorCode,
    InstanceOutcome,
    Issue,
    ProcessingStatus,
    Scope,
    Stage,
    StageError,
    digest_bytes,
)
from .application.document_state import Inspected
from .application.errors import ApiError
from .contracts import JobStatus, JobView, Region, RegionResult, Selection
from .selected import ProcessedRegion, process_region

ACTIVE_STATUSES = {JobStatus.QUEUED, JobStatus.RUNNING}
DELIVERABLE_STATUSES = {JobStatus.COMPLETED, JobStatus.PARTIAL}
MAX_JOBS = 8
MAX_ACTIVE_JOBS = 4
_MAX_ENABLED = 64
MAX_JOBS_PER_WORKSPACE = 3
_MAX_OUTPUT_BYTES = 32 * 1024**2


def validate_idempotency_key(key: str) -> None:
    if not fullmatch(r"[A-Za-z0-9_-]{1,128}", key):
        raise ApiError(
            422,
            "INVALID_IDEMPOTENCY_KEY",
            "A valid Idempotency-Key header is required.",
        )


def enabled_region_count(selection: Selection) -> int:
    count = sum(region.enabled for region in selection.regions)
    if not 1 <= count <= _MAX_ENABLED:
        raise ApiError(422, "INVALID_SELECTION", "Enable between 1 and 64 regions.")
    return count


def job_issue(
    code: ErrorCode, identifier: str, *, scope: Scope = Scope.INSTANCE
) -> Issue:
    return Issue.create(code, scope, Stage.PIPELINE, identifier)


@dataclass
class JobRecord:
    id: UUID
    key: str
    document_id: UUID
    selection: Selection
    source_sha256: str
    idempotency: str
    inspected: Inspected | None
    total: int
    status: JobStatus = JobStatus.QUEUED
    regions: list[RegionResult] = field(default_factory=list)
    assets: dict[UUID, bytes] = field(default_factory=dict)
    output_bytes: int = 0
    issue: Issue | None = None

    def retry(self, revision: int) -> JobView:
        if revision != self.selection.revision:
            raise ApiError(
                409, "IDEMPOTENCY_CONFLICT", "This key belongs to a different request."
            )
        return self.view()

    def record(self, region_id: UUID, processed: ProcessedRegion) -> None:
        outcome, svg = processed.outcome, processed.svg
        if outcome.status == ProcessingStatus.APPROVED and svg is None:
            outcome = outcome.model_copy(
                update={
                    "status": ProcessingStatus.FAILED,
                    "issues": (
                        *outcome.issues,
                        job_issue(ErrorCode.INTERNAL_ERROR, outcome.logo_id),
                    ),
                }
            )
        if outcome.status == ProcessingStatus.APPROVED and svg is not None:
            if self.output_bytes + len(svg) <= _MAX_OUTPUT_BYTES:
                self.assets[region_id] = svg
                self.output_bytes += len(svg)
            else:
                outcome = outcome.model_copy(
                    update={
                        "status": ProcessingStatus.FAILED,
                        "issues": (
                            *outcome.issues,
                            job_issue(ErrorCode.LIMIT_EXCEEDED, outcome.logo_id),
                        ),
                    }
                )
        self.regions.append(
            RegionResult(
                region_id=region_id,
                outcome=outcome,
                effective_config_digest=processed.config_digest,
            )
        )

    def finish(self) -> None:
        approved = len(self.assets)
        self.status = (
            JobStatus.COMPLETED
            if approved == self.total
            else JobStatus.PARTIAL
            if approved
            else JobStatus.FAILED
        )

    def view(self) -> JobView:
        base = f"/v1/jobs/{self.id}"
        deliverable = self.status in DELIVERABLE_STATUSES
        return JobView(
            id=self.id,
            document_id=self.document_id,
            selection_revision=self.selection.revision,
            status=self.status,
            total=self.total,
            finished=len(self.regions),
            issue=self.issue,
            regions=tuple(
                result.model_copy(
                    update={"asset_url": f"{base}/assets/{result.region_id}"}
                )
                if deliverable and result.region_id in self.assets
                else result
                for result in self.regions
            ),
            bundle_url=f"{base}/bundle" if deliverable else None,
            pdf_url=f"{base}/pdf" if deliverable and self.assets else None,
        )


def run_region(
    inspected: Inspected,
    selection: Selection,
    region: Region,
    config: Config,
    deadline: float,
) -> ProcessedRegion:
    try:
        if monotonic() >= deadline:
            raise StageError(job_issue(ErrorCode.TIMEOUT, f"region:{region.id}"))
        return process_region(inspected, selection, region, config, deadline)
    except Exception as error:
        code = (
            error.issue.code
            if isinstance(error, StageError)
            else ErrorCode.INTERNAL_ERROR
        )
        synthetic = f"region:{region.id}"
        return ProcessedRegion(
            InstanceOutcome(
                logo_id=synthetic,
                status=ProcessingStatus.FAILED,
                issues=(job_issue(code, synthetic),),
            )
        )


def bundle_bytes(job: JobRecord, config: Config) -> bytes:
    assets = {f"logo-{region}.svg": payload for region, payload in job.assets.items()}
    manifest = {
        "schema_version": 1,
        "job": job.view().model_dump(mode="json"),
        "source_sha256": job.source_sha256,
        "config_digest": config.digest,
        "selection": job.selection.model_dump(mode="json"),
        "assets": [
            {
                "file": name,
                "sha256": digest_bytes(payload),
                "size_bytes": len(payload),
            }
            for name, payload in assets.items()
        ],
    }
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr(
            "manifest.json", json.dumps(manifest, ensure_ascii=True, sort_keys=True)
        )
        for filename, payload in assets.items():
            archive.writestr(filename, payload)
    return output.getvalue()
