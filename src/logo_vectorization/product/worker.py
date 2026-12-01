"""Consume durable region jobs on the Vercel production daemon."""

from os import environ
from time import monotonic, sleep

from .database import Database, DbJobs, DbRegistry
from .runtime import check_worker_sandbox, product_config


def main() -> None:
    check_worker_sandbox()
    database = Database(environ["DATABASE_URL"])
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
