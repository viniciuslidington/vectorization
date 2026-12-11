"""Consume durable region jobs on the Vercel production daemon."""

from time import monotonic, sleep

from .database import Database, DbJobs, DbRegistry
from .runtime import check_worker_sandbox, product_config
from .settings import load_settings


def main() -> None:
    check_worker_sandbox()
    settings = load_settings()
    if not settings.database_url:
        raise ValueError("Set DATABASE_URL to the worker's PostgreSQL database.")
    database = Database(settings.database_url)
    database.initialize()
    registry = DbRegistry(database)
    jobs = DbJobs(registry, product_config())
    next_cleanup = monotonic()
    while True:
        if monotonic() >= next_cleanup:
            registry.purge_expired()
            next_cleanup = monotonic() + 30
        if not jobs.advance():
            sleep(2)


if __name__ == "__main__":
    main()
