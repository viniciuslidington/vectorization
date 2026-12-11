"""Consume durable region jobs, async exports, retention/purge cycles, and outbox events."""

from __future__ import annotations

from dataclasses import dataclass, field
from time import monotonic
from typing import Any

from .database import Database, DbJobs, DbRegistry
from .delivery.service import DeliveryService
from .entitlements.models import Limits
from .entitlements.service import StaticEntitlements
from .identity.mailer import Mailer, build_mailer
from .library.models import PurgeStats
from .library.service import LibraryService
from .platform.clock import Clock, SystemClock
from .platform.db import DatabasePool
from .platform.ids import Uuid7Generator
from .platform.observability import ProductMetrics
from .platform.outbox import OutboxProcessor
from .platform.ratelimit import PostgresRateLimiter
from .printing import V2SandboxPrintRenderer
from .processing.queue import DEFAULT_POLL_INTERVAL_SECONDS
from .processing.service import ProcessingService
from .processing.worker import (
    DEFAULT_CANCEL_CHECK_INTERVAL_SECONDS,
    DEFAULT_HEARTBEAT_INTERVAL_SECONDS,
    DEFAULT_LEASE_TTL_SECONDS,
    DEFAULT_RECOVERY_INTERVAL_SECONDS,
    ProcessingWorker,
)
from .runtime import check_worker_sandbox, product_config
from .settings import ProductSettings, load_settings
from .storage.models import BlobStore
from .storage.service import build_blob_store

PURGE_INTERVAL_SECONDS = 900.0
ORPHAN_SCAN_INTERVAL_SECONDS = 86400.0


@dataclass
class ProductWorker:
    """Worker runtime processing v2 jobs, exports, retention purges, outbox, and legacy v1 jobs."""

    database: Database
    db_pool: DatabasePool
    registry: DbRegistry
    jobs: DbJobs
    outbox: OutboxProcessor
    blob_store: BlobStore
    entitlements: StaticEntitlements
    library: LibraryService
    processing: ProcessingService
    delivery: DeliveryService
    processing_worker: ProcessingWorker
    metrics: ProductMetrics
    clock: Clock = field(default_factory=SystemClock)
    _next_purge_at: float = field(init=False)
    _next_orphan_scan_at: float = field(init=False)

    def __post_init__(self) -> None:
        now_mono = self.clock.monotonic()
        self._next_purge_at = now_mono + PURGE_INTERVAL_SECONDS
        self._next_orphan_scan_at = now_mono + ORPHAN_SCAN_INTERVAL_SECONDS

    def run_purge(self, *, include_orphan_scan: bool = False) -> PurgeStats:
        """Execute one retention & purge cycle immediately."""
        self.delivery.purge_expired_cache()
        return self.library.run_purge_cycle(include_orphan_scan=include_orphan_scan)

    def tick(self, *, outbox_limit: int = 20) -> bool:
        """Process one batch of outbox events, v2/v1 jobs, and due purge schedules."""
        outbox_count = self.outbox.process_batch(limit=outbox_limit)
        v2_worked = self.processing_worker.tick()
        v1_worked = self.jobs.advance()
        now_mono = self.clock.monotonic()
        purged = False
        if now_mono >= self._next_purge_at:
            include_orphan = now_mono >= self._next_orphan_scan_at
            self.run_purge(include_orphan_scan=include_orphan)
            self._next_purge_at = now_mono + PURGE_INTERVAL_SECONDS
            if include_orphan:
                self._next_orphan_scan_at = now_mono + ORPHAN_SCAN_INTERVAL_SECONDS
            purged = True
        return outbox_count > 0 or v2_worked or v1_worked or purged

    def close(self) -> None:
        self.processing_worker.close()
        close_store = getattr(self.blob_store, "close", None)
        if callable(close_store):
            close_store()
        self.db_pool.close()
        self.database.close()


def create_worker(
    settings: ProductSettings | None = None,
    *,
    mailer: Mailer | None = None,
    clock: Clock | None = None,
    blob_store: BlobStore | None = None,
    direct_db_url: str | None = None,
    worker_id: str | None = None,
    lease_ttl_s: float = DEFAULT_LEASE_TTL_SECONDS,
    heartbeat_interval_s: float = DEFAULT_HEARTBEAT_INTERVAL_SECONDS,
    cancel_check_interval_s: float = DEFAULT_CANCEL_CHECK_INTERVAL_SECONDS,
    poll_interval_s: float = DEFAULT_POLL_INTERVAL_SECONDS,
    recovery_interval_s: float = DEFAULT_RECOVERY_INTERVAL_SECONDS,
    kill_grace_s: float = 2.0,
    metrics: ProductMetrics | None = None,
) -> ProductWorker:
    """Create the product worker from validated ProductSettings (SPEC-14 BE-02)."""
    effective = settings or load_settings()
    if not effective.database_url:
        raise ValueError("Set DATABASE_URL to the worker's PostgreSQL database.")

    effective_clock = clock or SystemClock()
    effective_ids = Uuid7Generator(effective_clock)
    effective_metrics = metrics or ProductMetrics()
    database = Database(
        effective.database_url,
        min_size=effective.db_pool_min,
        max_size=effective.db_pool_max,
    )
    db_pool = DatabasePool(
        effective.database_url,
        min_size=effective.db_pool_min,
        max_size=effective.db_pool_max,
    )
    db_pool.require_schema()

    active_mailer = mailer or build_mailer(
        provider=effective.mail.provider,
        from_address=effective.mail.from_address,
        console_dir=effective.mail.console_dir,
        resend_api_key=effective.mail.resend_api_key,
    )
    outbox = OutboxProcessor(db_pool, clock=effective_clock)

    def handle_email_send(payload: dict[str, Any]) -> None:
        active_mailer.send(
            str(payload["template"]),
            str(payload["to"]),
            dict(payload.get("data") or {}),
        )

    outbox.register("email.send", handle_email_send)

    effective_blob_store = blob_store or build_blob_store(
        effective.storage,
        clock=effective_clock,
        signing_secret=effective.auth.token_pepper,
    )
    rate_limiter = PostgresRateLimiter(db_pool, effective_clock)
    entitlements = StaticEntitlements(
        db=db_pool,
        rate_limiter=rate_limiter,
        clock=effective_clock,
        id_gen=effective_ids,
        free_limits=Limits(
            max_file_bytes=effective.limits.max_input_bytes,
            max_pages=effective.limits.max_pages,
        ),
    )
    library = LibraryService(
        db=db_pool,
        blob_store=effective_blob_store,
        entitlements=entitlements,
        settings=effective,
        clock=effective_clock,
        id_gen=effective_ids,
    )
    cfg = product_config()
    processing = ProcessingService(
        db=db_pool,
        library=library,
        entitlements=entitlements,
        metrics=effective_metrics,
        clock=effective_clock,
        id_gen=effective_ids,
    )
    delivery = DeliveryService(
        db=db_pool,
        blob_store=effective_blob_store,
        library=library,
        processing=processing,
        entitlements=entitlements,
        renderer=V2SandboxPrintRenderer(cfg),
        metrics=effective_metrics,
        clock=effective_clock,
        id_gen=effective_ids,
    )
    processing_worker = ProcessingWorker(
        db=db_pool,
        direct_db_url=direct_db_url or effective.database_url,
        library=library,
        entitlements=entitlements,
        blob_store=effective_blob_store,
        metrics=effective_metrics,
        clock=effective_clock,
        config=cfg,
        worker_id=worker_id,
        lease_ttl_s=lease_ttl_s,
        heartbeat_interval_s=heartbeat_interval_s,
        cancel_check_interval_s=cancel_check_interval_s,
        poll_interval_s=poll_interval_s,
        recovery_interval_s=recovery_interval_s,
        kill_grace_s=kill_grace_s,
        export_handler=delivery.run_export_job,
    )

    registry = DbRegistry(database)
    jobs = DbJobs(registry, cfg)
    return ProductWorker(
        database=database,
        db_pool=db_pool,
        registry=registry,
        jobs=jobs,
        outbox=outbox,
        blob_store=effective_blob_store,
        entitlements=entitlements,
        library=library,
        processing=processing,
        delivery=delivery,
        processing_worker=processing_worker,
        metrics=effective_metrics,
        clock=effective_clock,
    )


def main() -> None:
    check_worker_sandbox()
    settings = load_settings()
    worker = create_worker(settings)
    worker.processing_worker.start_listener()
    try:
        next_cleanup = monotonic()
        while True:
            if monotonic() >= next_cleanup:
                worker.registry.purge_expired()
                next_cleanup = monotonic() + 30
            if not worker.tick():
                worker.processing_worker.wait_for_work()
    finally:
        worker.close()


if __name__ == "__main__":
    main()
