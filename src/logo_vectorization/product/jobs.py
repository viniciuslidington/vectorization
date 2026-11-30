"""Local job lifecycle, selection snapshots and approved artifact delivery."""

import json
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from io import BytesIO
from re import fullmatch
from threading import RLock
from time import monotonic
from uuid import UUID, uuid4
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
from .contracts import JobStatus, JobView, RegionResult, Selection
from .selected import ProcessedRegion, process_region
from .state import ApiError, Inspected, Registry

_ACTIVE = {JobStatus.QUEUED, JobStatus.RUNNING}
_DELIVERABLE = {JobStatus.COMPLETED, JobStatus.PARTIAL}
_MAX_JOBS = 8
_MAX_ACTIVE = 4
_MAX_ENABLED = 64
_MAX_OUTPUT_BYTES = 32 * 1024**2


def _missing() -> ApiError:
    return ApiError(404, "NOT_FOUND", "Resource not found.")


def _failure(
    code: ErrorCode, identifier: str, *, scope: Scope = Scope.INSTANCE
) -> Issue:
    return Issue.create(code, scope, Stage.PIPELINE, identifier)


@dataclass
class _Job:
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

    def view(self) -> JobView:
        base = f"/v1/jobs/{self.id}"
        deliverable = self.status in _DELIVERABLE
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


class Jobs:
    def __init__(self, registry: Registry, config: Config) -> None:
        self._registry = registry
        self._config = config
        self._jobs: dict[UUID, _Job] = {}
        self._queue: deque[UUID] = deque()
        self._draining = False
        self._busy = False
        self._lock = RLock()
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="logo-job"
        )

    def close(self) -> None:
        with self._lock:
            self._queue.clear()
            self._jobs.clear()
        self._executor.shutdown(wait=True, cancel_futures=True)

    def purge(self) -> None:
        with self._lock:
            for identifier, job in tuple(self._jobs.items()):
                if not self._registry.owns_document(job.key, job.document_id):
                    self._remove_from_queue(identifier)
                    del self._jobs[identifier]

    def _remove_from_queue(self, identifier: UUID) -> None:
        if identifier in self._queue:
            self._queue.remove(identifier)

    def start(
        self, key: str, document_id: UUID, revision: int, idempotency: str
    ) -> JobView:
        if not fullmatch(r"[A-Za-z0-9_-]{1,128}", idempotency):
            raise ApiError(
                422,
                "INVALID_IDEMPOTENCY_KEY",
                "A valid Idempotency-Key header is required.",
            )
        with self._lock:
            self.purge()
            if not self._registry.owns_document(key, document_id):
                raise _missing()
            for current in self._jobs.values():
                if (current.key, current.document_id, current.idempotency) != (
                    key,
                    document_id,
                    idempotency,
                ):
                    continue
                if revision != current.selection.revision:
                    raise ApiError(
                        409,
                        "IDEMPOTENCY_CONFLICT",
                        "This key belongs to a different request.",
                    )
                return current.view()
            if (
                len(self._queue) + self._busy >= _MAX_ACTIVE
                or len(self._jobs) >= _MAX_JOBS
                or sum(job.key == key for job in self._jobs.values()) >= 3
            ):
                raise ApiError(429, "CAPACITY", "Job capacity reached.")
            inspected, selection = self._registry.capture(key, document_id, revision)
            total = sum(region.enabled for region in selection.regions)
            if not 1 <= total <= _MAX_ENABLED:
                raise ApiError(
                    422, "INVALID_SELECTION", "Enable between 1 and 64 regions."
                )
            job = _Job(
                uuid4(),
                key,
                document_id,
                selection,
                inspected.document.sha256,
                idempotency,
                inspected,
                total,
            )
            self._jobs[job.id] = job
            self._queue.append(job.id)
            if not self._draining:
                try:
                    self._executor.submit(self._drain)
                except RuntimeError:
                    self._queue.pop()
                    del self._jobs[job.id]
                    raise ApiError(
                        503, "UNAVAILABLE", "Processing is unavailable."
                    ) from None
                self._draining = True
            return job.view()

    def _owned(self, key: str, identifier: UUID) -> _Job:
        job = self._jobs.get(identifier)
        if (
            job is None
            or job.key != key
            or not self._registry.owns_document(key, job.document_id)
        ):
            raise _missing()
        return job

    def status(self, key: str, identifier: UUID) -> JobView:
        with self._lock:
            return self._owned(key, identifier).view()

    def cancel(self, key: str, identifier: UUID) -> JobView:
        with self._lock:
            job = self._owned(key, identifier)
            if job.status in _ACTIVE:
                self._remove_from_queue(identifier)
                job.status = JobStatus.CANCELLED
                job.inspected = None
                job.assets.clear()
                job.output_bytes = 0
            return job.view()

    def delete(self, key: str, identifier: UUID) -> None:
        with self._lock:
            self._owned(key, identifier)
            self._remove_from_queue(identifier)
            del self._jobs[identifier]

    def asset(self, key: str, identifier: UUID, region_id: UUID) -> bytes:
        with self._lock:
            job = self._owned(key, identifier)
            if job.status not in _DELIVERABLE or region_id not in job.assets:
                raise _missing()
            return job.assets[region_id]

    def bundle(self, key: str, identifier: UUID) -> bytes:
        with self._lock:
            job = self._owned(key, identifier)
            if job.status not in _DELIVERABLE:
                raise _missing()
            assets = {
                f"logo-{region}.svg": payload for region, payload in job.assets.items()
            }
            manifest = {
                "schema_version": 1,
                "job": job.view().model_dump(mode="json"),
                "source_sha256": job.source_sha256,
                "config_digest": self._config.digest,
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

    def pdf_assets(self, key: str, identifier: UUID) -> tuple[bytes, ...]:
        with self._lock:
            job = self._owned(key, identifier)
            if job.status not in _DELIVERABLE or not job.assets:
                raise _missing()
            return tuple(
                job.assets[result.region_id]
                for result in job.regions
                if result.region_id in job.assets
            )

    def _running(self, identifier: UUID) -> _Job | None:
        job = self._jobs.get(identifier)
        if job is None or job.status != JobStatus.RUNNING:
            return None
        if not self._registry.owns_document(job.key, job.document_id):
            del self._jobs[identifier]
            return None
        return job

    def _drain(self) -> None:
        while True:
            with self._lock:
                if not self._queue:
                    self._draining = False
                    return
                identifier = self._queue.popleft()
                self._busy = True
            try:
                self._run(identifier)
            finally:
                with self._lock:
                    self._busy = False

    def _run(self, identifier: UUID) -> None:
        try:
            with self._lock:
                job = self._jobs.get(identifier)
                if job is None or job.status != JobStatus.QUEUED:
                    return
                if not self._registry.owns_document(job.key, job.document_id):
                    del self._jobs[identifier]
                    return
                inspected = job.inspected
                selection = job.selection
                job.inspected = None
                job.status = JobStatus.RUNNING
            assert inspected is not None
            deadline = monotonic() + self._config.limits.max_document_seconds
            for region in selection.regions:
                if not region.enabled:
                    continue
                with self._lock:
                    if self._running(identifier) is None:
                        return
                try:
                    if monotonic() >= deadline:
                        raise StageError(
                            _failure(ErrorCode.TIMEOUT, f"region:{region.id}")
                        )
                    processed = process_region(
                        inspected, selection, region, self._config, deadline
                    )
                except Exception as error:
                    code = (
                        error.issue.code
                        if isinstance(error, StageError)
                        else ErrorCode.INTERNAL_ERROR
                    )
                    synthetic = f"region:{region.id}"
                    processed = ProcessedRegion(
                        InstanceOutcome(
                            logo_id=synthetic,
                            status=ProcessingStatus.FAILED,
                            issues=(_failure(code, synthetic),),
                        )
                    )
                with self._lock:
                    current = self._running(identifier)
                    if current is None:
                        return
                    outcome, svg = processed.outcome, processed.svg
                    if outcome.status == ProcessingStatus.APPROVED and svg is None:
                        outcome = outcome.model_copy(
                            update={
                                "status": ProcessingStatus.FAILED,
                                "issues": (
                                    *outcome.issues,
                                    _failure(ErrorCode.INTERNAL_ERROR, outcome.logo_id),
                                ),
                            }
                        )
                    if outcome.status == ProcessingStatus.APPROVED and svg is not None:
                        if current.output_bytes + len(svg) <= _MAX_OUTPUT_BYTES:
                            current.assets[region.id] = svg
                            current.output_bytes += len(svg)
                        else:
                            outcome = outcome.model_copy(
                                update={
                                    "status": ProcessingStatus.FAILED,
                                    "issues": (
                                        *outcome.issues,
                                        _failure(
                                            ErrorCode.LIMIT_EXCEEDED, outcome.logo_id
                                        ),
                                    ),
                                }
                            )
                    current.regions.append(
                        RegionResult(
                            region_id=region.id,
                            outcome=outcome,
                            effective_config_digest=processed.config_digest,
                        )
                    )
            with self._lock:
                current = self._running(identifier)
                if current is not None:
                    approved = len(current.assets)
                    current.status = (
                        JobStatus.COMPLETED
                        if approved == current.total
                        else JobStatus.PARTIAL
                        if approved
                        else JobStatus.FAILED
                    )
        except Exception:
            with self._lock:
                current = self._running(identifier)
                if current is not None:
                    current.status = (
                        JobStatus.PARTIAL if current.assets else JobStatus.FAILED
                    )
                    current.issue = _failure(
                        ErrorCode.INTERNAL_ERROR, str(identifier), scope=Scope.DOCUMENT
                    )
