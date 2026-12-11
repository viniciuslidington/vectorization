"""Consume durable region jobs and transactional outbox events."""

from __future__ import annotations

from dataclasses import dataclass
from time import monotonic, sleep
from typing import Any

from .database import Database, DbJobs, DbRegistry
from .identity.mailer import Mailer, build_mailer
from .platform.clock import Clock, SystemClock
from .platform.db import DatabasePool
from .platform.outbox import OutboxProcessor
from .runtime import check_worker_sandbox, product_config
from .settings import ProductSettings, load_settings


@dataclass
class ProductWorker:
    """Worker runtime processing jobs, expired workspace cleanup, and outbox events."""

    database: Database
    db_pool: DatabasePool
    registry: DbRegistry
    jobs: DbJobs
    outbox: OutboxProcessor

    def tick(self, *, outbox_limit: int = 20) -> bool:
        """Process one batch of outbox events and up to one job unit."""
        outbox_count = self.outbox.process_batch(limit=outbox_limit)
        job_worked = self.jobs.advance()
        return outbox_count > 0 or job_worked

    def close(self) -> None:
        self.db_pool.close()
        self.database.close()


def create_worker(
    settings: ProductSettings | None = None,
    *,
    mailer: Mailer | None = None,
    clock: Clock | None = None,
) -> ProductWorker:
    """Create the product worker from validated ProductSettings (SPEC-14 BE-02)."""
    effective = settings or load_settings()
    if not effective.database_url:
        raise ValueError("Set DATABASE_URL to the worker's PostgreSQL database.")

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
    outbox = OutboxProcessor(db_pool, clock=clock or SystemClock())

    def handle_email_send(payload: dict[str, Any]) -> None:
        active_mailer.send(
            str(payload["template"]),
            str(payload["to"]),
            dict(payload.get("data") or {}),
        )

    outbox.register("email.send", handle_email_send)
    registry = DbRegistry(database)
    jobs = DbJobs(registry, product_config())
    return ProductWorker(
        database=database,
        db_pool=db_pool,
        registry=registry,
        jobs=jobs,
        outbox=outbox,
    )


def main() -> None:
    check_worker_sandbox()
    settings = load_settings()
    worker = create_worker(settings)
    try:
        next_cleanup = monotonic()
        while True:
            if monotonic() >= next_cleanup:
                worker.registry.purge_expired()
                next_cleanup = monotonic() + 30
            if not worker.tick():
                sleep(2)
    finally:
        worker.close()


if __name__ == "__main__":
    main()
