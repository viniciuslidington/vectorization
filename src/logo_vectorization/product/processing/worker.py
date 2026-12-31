"""Durable multi-user worker loop with fair claim, heartbeat lease renewal, and crash recovery."""

from __future__ import annotations

import logging
import os
import socket
import threading
from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

from ..._local_worker import CancellationHandle, WorkerCancelledError
from ...core import Config
from ..entitlements.service import StaticEntitlements
from ..library.service import LibraryService
from ..platform.clock import Clock, SystemClock
from ..platform.db import DatabasePool
from ..platform.observability import ProductMetrics, get_product_logger, log_structured
from ..storage.models import BlobStore
from .models import ExportJobTask
from .queue import DEFAULT_POLL_INTERVAL_SECONDS, DirectJobNotifier
from .repository import JobRow, ProcessingRepository
from .runner import JobRunner, ProcessedRegionResult, product_config

DEFAULT_LEASE_TTL_SECONDS = 60.0
DEFAULT_HEARTBEAT_INTERVAL_SECONDS = 20.0
DEFAULT_CANCEL_CHECK_INTERVAL_SECONDS = 1.0
DEFAULT_RECOVERY_INTERVAL_SECONDS = 10.0

ExportJobHandler = Callable[[ExportJobTask, CancellationHandle], None]
InspectJobHandler = Callable[[UUID, UUID, CancellationHandle], None]
# Runs in the transaction that ends export jobs, so their records end with them.
SettleExports = Callable[[Any], None]


def default_worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{uuid4().hex[:8]}"


class ProcessingWorker:
    """Claims and executes queued `process`, `inspect`, and `export` jobs fairly."""

    def __init__(
        self,
        *,
        db: DatabasePool,
        direct_db_url: str | None = None,
        library: LibraryService,
        entitlements: StaticEntitlements,
        blob_store: BlobStore,
        metrics: ProductMetrics | None = None,
        clock: Clock | None = None,
        config: Config | None = None,
        worker_id: str | None = None,
        lease_ttl_s: float = DEFAULT_LEASE_TTL_SECONDS,
        heartbeat_interval_s: float = DEFAULT_HEARTBEAT_INTERVAL_SECONDS,
        cancel_check_interval_s: float = DEFAULT_CANCEL_CHECK_INTERVAL_SECONDS,
        poll_interval_s: float = DEFAULT_POLL_INTERVAL_SECONDS,
        recovery_interval_s: float = DEFAULT_RECOVERY_INTERVAL_SECONDS,
        kill_grace_s: float = 2.0,
        export_handler: ExportJobHandler | None = None,
        inspect_handler: InspectJobHandler | None = None,
        settle_exports: SettleExports | None = None,
        region_executor: Callable[..., ProcessedRegionResult] | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db = db
        self._direct_db_url = direct_db_url or db.url
        self._library = library
        self._entitlements = entitlements
        self._blobs = blob_store
        self._metrics = metrics or ProductMetrics()
        self._clock = clock or SystemClock()
        self._config = config or product_config()
        self.worker_id = worker_id or default_worker_id()
        self._lease_ttl_s = lease_ttl_s
        self._heartbeat_interval_s = max(0.05, heartbeat_interval_s)
        self._cancel_check_interval_s = max(0.05, cancel_check_interval_s)
        self._poll_interval_s = max(0.05, poll_interval_s)
        self._recovery_interval_s = max(0.1, recovery_interval_s)
        self._kill_grace_s = max(0.05, kill_grace_s)
        self._export_handler = export_handler
        self._inspect_handler = inspect_handler
        self._settle_exports = settle_exports or (lambda conn: None)
        self._logger = logger or get_product_logger()
        self._repo = ProcessingRepository()
        self._runner = JobRunner(
            db=db,
            library=library,
            entitlements=entitlements,
            blob_store=blob_store,
            metrics=self._metrics,
            clock=self._clock,
            config=self._config,
            lease_ttl_s=lease_ttl_s,
            region_executor=region_executor,
        )
        self._notifier: DirectJobNotifier | None = None
        self._next_recovery_at = 0.0

    def register_export_handler(self, handler: ExportJobHandler) -> None:
        self._export_handler = handler

    def register_inspect_handler(self, handler: InspectJobHandler) -> None:
        self._inspect_handler = handler

    def start_listener(self) -> DirectJobNotifier:
        if self._notifier is None:
            self._notifier = DirectJobNotifier(
                self._direct_db_url,
                logger=self._logger,
            )
            self._notifier.start()
        return self._notifier

    def recover_expired_leases(self) -> int:
        """Requeue or fail running jobs whose lease expired (`lease_until < now()`)."""
        now = self._clock.now()
        with self._db.transaction() as conn:
            recovered = self._repo.recover_expired_leases(conn, now=now)
            self._settle_exports(conn)
        if recovered > 0:
            self._metrics.inc_worker_lease_expired(recovered)
            log_structured(
                self._logger,
                logging.WARNING,
                "processing.leases_recovered",
                recovered_count=recovered,
                worker_id=self.worker_id,
            )
        return recovered

    def claim_next(self) -> JobRow | None:
        """Claim at most one eligible queued job enforcing per-owner concurrency."""
        now = self._clock.now()

        def max_concurrent(conn: Any, owner_id: UUID) -> int:
            return self._entitlements.limits_for(
                owner_id, conn=conn
            ).max_concurrent_jobs

        with self._db.transaction() as conn:
            job = self._repo.claim_next_job(
                conn,
                worker_id=self.worker_id,
                now=now,
                lease_ttl_s=self._lease_ttl_s,
                max_concurrent_for_owner=max_concurrent,
            )
        if job is not None:
            wait_s = max(0.0, (now - job.created_at).total_seconds())
            self._metrics.observe_job_queue_wait(wait_s)
        return job

    def execute_job(self, job: JobRow) -> None:
        """Execute a claimed job with an active heartbeat and subprocess cancellation thread."""
        cancel_handle = CancellationHandle(kill_grace_seconds=self._kill_grace_s)
        stop_hb = threading.Event()
        wake_hb = threading.Event()

        def on_cancel_notify(payload: str) -> None:
            if payload == str(job.id):
                wake_hb.set()

        if self._notifier is not None:
            self._notifier.set_cancel_callback(on_cancel_notify)

        def heartbeat_loop() -> None:
            last_renew = self._clock.monotonic()
            while not stop_hb.is_set():
                wait_s = min(self._cancel_check_interval_s, self._heartbeat_interval_s)
                wake_hb.wait(timeout=wait_s)
                wake_hb.clear()
                if stop_hb.is_set():
                    break
                now_mono = self._clock.monotonic()
                try:
                    if now_mono - last_renew >= self._heartbeat_interval_s:
                        with self._db.transaction() as conn:
                            still_owned, cancel_req = self._repo.renew_lease(
                                conn,
                                job_id=job.id,
                                worker_id=self.worker_id,
                                now=self._clock.now(),
                                lease_ttl_s=self._lease_ttl_s,
                            )
                        last_renew = now_mono
                    else:
                        with self._db.connect() as conn:
                            still_owned, cancel_req = self._repo.check_cancel_or_lost(
                                conn,
                                job_id=job.id,
                                worker_id=self.worker_id,
                            )
                    if not still_owned or cancel_req:
                        cancel_handle.cancel()
                        break
                except Exception as exc:
                    log_structured(
                        self._logger,
                        logging.WARNING,
                        "processing.heartbeat_error",
                        job_id=str(job.id),
                        error_type=type(exc).__name__,
                    )

        hb_thread = threading.Thread(
            target=heartbeat_loop,
            name=f"processing-hb-{str(job.id)[:8]}",
            daemon=True,
        )
        self._metrics.inc_worker_busy(1)
        hb_thread.start()
        try:
            if job.cancel_requested_at is not None:
                cancel_handle.cancel()
            if job.kind == "process":
                self._runner.run_process_job(
                    job,
                    worker_id=self.worker_id,
                    cancel_handle=cancel_handle,
                )
            elif job.kind == "export":
                if self._export_handler is None:
                    raise RuntimeError("No export handler registered on worker.")
                task = ExportJobTask(
                    job_id=job.id,
                    owner_id=job.owner_id,
                    payload=dict(job.selection),
                )
                self._export_handler(task, cancel_handle)
                with self._db.transaction() as conn:
                    self._repo.complete_non_region_job(
                        conn,
                        job_id=job.id,
                        worker_id=self.worker_id,
                        status="completed",
                        now=self._clock.now(),
                    )
            elif job.kind == "inspect":
                if self._inspect_handler is None or job.document_id is None:
                    raise RuntimeError("No inspect handler registered on worker.")
                self._inspect_handler(job.owner_id, job.document_id, cancel_handle)
                with self._db.transaction() as conn:
                    self._repo.complete_non_region_job(
                        conn,
                        job_id=job.id,
                        worker_id=self.worker_id,
                        status="completed",
                        now=self._clock.now(),
                    )
            else:
                raise RuntimeError(f"Unsupported job kind: {job.kind}")
        except WorkerCancelledError:
            with self._db.transaction() as conn:
                self._repo.mark_cancelled_by_worker(
                    conn,
                    job_id=job.id,
                    worker_id=self.worker_id,
                    now=self._clock.now(),
                )
                if job.kind == "export":
                    self._settle_exports(conn)
            log_structured(
                self._logger,
                logging.INFO,
                "processing.job_cancelled",
                job_id=str(job.id),
                kind=job.kind,
            )
        except Exception as exc:
            log_structured(
                self._logger,
                logging.ERROR,
                "processing.job_infra_error",
                job_id=str(job.id),
                kind=job.kind,
                error_type=type(exc).__name__,
            )
            with self._db.transaction() as conn:
                self._repo.requeue_or_fail_infra_error(
                    conn,
                    job_id=job.id,
                    worker_id=self.worker_id,
                    error_code="INTERNAL_ERROR",
                    error_message="Falha de infraestrutura durante o processamento.",
                    now=self._clock.now(),
                )
                if job.kind == "export":
                    self._settle_exports(conn)
        finally:
            stop_hb.set()
            wake_hb.set()
            if self._notifier is not None:
                self._notifier.set_cancel_callback(None)
            hb_thread.join(timeout=2.0)
            self._metrics.inc_worker_busy(-1)

    def tick(self) -> bool:
        """Recover expired leases (if due) and process up to one queued job."""
        now_mono = self._clock.monotonic()
        recovered = 0
        if now_mono >= self._next_recovery_at:
            recovered = self.recover_expired_leases()
            self._next_recovery_at = now_mono + self._recovery_interval_s
        job = self.claim_next()
        if job is None:
            return recovered > 0
        self.execute_job(job)
        return True

    def wait_for_work(self, timeout: float | None = None) -> bool:
        """Wait for LISTEN `jobs_ready` notification or fallback poll timeout."""
        notifier = self.start_listener()
        return notifier.wait_for_work(
            timeout=self._poll_interval_s if timeout is None else timeout
        )

    def run_forever(self, stop_event: threading.Event | None = None) -> None:
        """Run the blocking LISTEN/NOTIFY + polling worker loop until stopped."""
        stop = stop_event or threading.Event()
        self.start_listener()
        while not stop.is_set():
            did_work = self.tick()
            if not did_work and not stop.is_set():
                self.wait_for_work(timeout=self._poll_interval_s)

    def close(self) -> None:
        if self._notifier is not None:
            self._notifier.close()
            self._notifier = None
