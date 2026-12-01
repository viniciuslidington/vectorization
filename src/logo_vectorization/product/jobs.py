"""In-memory job queue for the local editor."""

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from threading import RLock
from time import monotonic
from uuid import UUID, uuid4

from ..core import Config, ErrorCode, Scope
from .contracts import JobStatus, JobView
from .job_model import (
    ACTIVE_STATUSES,
    DELIVERABLE_STATUSES,
    MAX_ACTIVE_JOBS,
    MAX_JOBS,
    MAX_JOBS_PER_WORKSPACE,
    JobRecord,
    bundle_bytes,
    enabled_region_count,
    job_issue,
    run_region,
    validate_idempotency_key,
)
from .state import ApiError, Registry, _missing


class Jobs:
    def __init__(self, registry: Registry, config: Config) -> None:
        self._registry = registry
        self._config = config
        self._jobs: dict[UUID, JobRecord] = {}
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
        validate_idempotency_key(idempotency)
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
                return current.retry(revision)
            if (
                len(self._queue) + self._busy >= MAX_ACTIVE_JOBS
                or len(self._jobs) >= MAX_JOBS
                or sum(job.key == key for job in self._jobs.values())
                >= MAX_JOBS_PER_WORKSPACE
            ):
                raise ApiError(429, "CAPACITY", "Job capacity reached.")
            inspected, selection = self._registry.capture(key, document_id, revision)
            total = enabled_region_count(selection)
            job = JobRecord(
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

    def _owned(self, key: str, identifier: UUID) -> JobRecord:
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
            if job.status in ACTIVE_STATUSES:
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
            if job.status not in DELIVERABLE_STATUSES or region_id not in job.assets:
                raise _missing()
            return job.assets[region_id]

    def bundle(self, key: str, identifier: UUID) -> bytes:
        with self._lock:
            job = self._owned(key, identifier)
            if job.status not in DELIVERABLE_STATUSES:
                raise _missing()
            return bundle_bytes(job, self._config)

    def pdf_assets(self, key: str, identifier: UUID) -> tuple[bytes, ...]:
        with self._lock:
            job = self._owned(key, identifier)
            if job.status not in DELIVERABLE_STATUSES or not job.assets:
                raise _missing()
            return tuple(
                job.assets[result.region_id]
                for result in job.regions
                if result.region_id in job.assets
            )

    def _running(self, identifier: UUID) -> JobRecord | None:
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
                processed = run_region(
                    inspected, selection, region, self._config, deadline
                )
                with self._lock:
                    current = self._running(identifier)
                    if current is None:
                        return
                    current.record(region.id, processed)
            with self._lock:
                current = self._running(identifier)
                if current is not None:
                    current.finish()
        except Exception:
            with self._lock:
                current = self._running(identifier)
                if current is not None:
                    current.status = (
                        JobStatus.PARTIAL if current.assets else JobStatus.FAILED
                    )
                    current.issue = job_issue(
                        ErrorCode.INTERNAL_ERROR, str(identifier), scope=Scope.DOCUMENT
                    )
