"""PostgreSQL connection pool, explicit transactions, and IP prefix helpers."""

from __future__ import annotations

import ipaddress
from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from ..migrations import head_revision


def ip_prefix_from_str(raw_ip: str | None) -> str | None:
    """Truncate an IPv4 address to /24 or IPv6 address to /56 (SPEC-13 AUTH-13)."""
    if not raw_ip:
        return None
    candidate = raw_ip.strip()
    if not candidate:
        return None
    if "," in candidate:
        candidate = candidate.split(",", 1)[0].strip()
    try:
        addr = ipaddress.ip_address(candidate)
    except ValueError:
        return None
    if isinstance(addr, ipaddress.IPv4Address):
        return str(ipaddress.ip_network(f"{addr}/24", strict=False))
    return str(ipaddress.ip_network(f"{addr}/56", strict=False))


class DatabasePool:
    """Pooled PostgreSQL access with explicit transaction boundaries."""

    def __init__(self, url: str, *, min_size: int = 2, max_size: int = 10) -> None:
        self.url = url
        self._pool: ConnectionPool[psycopg.Connection[Any]] = ConnectionPool(
            url,
            min_size=min_size,
            max_size=max_size,
            kwargs={"connect_timeout": 10, "prepare_threshold": None},
            check=ConnectionPool.check_connection,
            open=True,
            name="product-platform",
        )

    def connect(self) -> AbstractContextManager[psycopg.Connection[Any]]:
        """Acquire a pooled connection (auto-commits/rolls back on context exit)."""
        return self._pool.connection()

    @contextmanager
    def transaction(self) -> Iterator[psycopg.Connection[Any]]:
        """Run work inside an explicit database transaction."""
        with self._pool.connection() as conn:
            with conn.transaction():
                yield conn

    def close(self) -> None:
        self._pool.close()

    def ping(self) -> None:
        with self.connect() as conn:
            conn.execute("SELECT 1").fetchone()

    def require_schema(self) -> None:
        expected = head_revision()
        try:
            with self.connect() as conn:
                row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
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


def fetch_one_dict(
    conn: psycopg.Connection[Any],
    query: str,
    params: Sequence[Any] = (),
) -> dict[str, Any] | None:
    """Execute a query returning a single row as a dict, or None."""
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchone()


def fetch_all_dicts(
    conn: psycopg.Connection[Any],
    query: str,
    params: Sequence[Any] = (),
) -> list[dict[str, Any]]:
    """Execute a query returning all rows as dicts."""
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, params).fetchall()
