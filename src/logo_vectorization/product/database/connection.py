"""PostgreSQL connection pool and schema revision verification."""

from contextlib import AbstractContextManager
from typing import Any

import psycopg
from psycopg_pool import ConnectionPool

from ..migrations import head_revision


class Database:
    def __init__(self, url: str, *, min_size: int = 1, max_size: int = 10) -> None:
        self.url = url
        self._pool: ConnectionPool[psycopg.Connection[Any]] = ConnectionPool(
            url,
            min_size=min_size,
            max_size=max_size,
            kwargs={"connect_timeout": 10, "prepare_threshold": None},
            check=ConnectionPool.check_connection,
            open=True,
            name="vectorization",
        )

    def connect(self) -> AbstractContextManager[psycopg.Connection[Any]]:
        return self._pool.connection()

    def close(self) -> None:
        self._pool.close()

    def require_schema(self) -> None:
        expected = head_revision()
        try:
            with self.connect() as db:
                row = db.execute("SELECT version_num FROM alembic_version").fetchone()
        except psycopg.errors.UndefinedTable as exc:
            raise RuntimeError(
                f"Database schema is not at revision {expected}. "
                "Run logo-vectorize-migrate."
            ) from exc
        if row is None or row[0] != expected:
            raise RuntimeError(
                f"Database schema is not at revision {expected}. "
                "Run logo-vectorize-migrate."
            )
