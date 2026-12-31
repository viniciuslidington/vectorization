"""Rate limiter port and fixed-window PostgreSQL implementation (AUTH-13)."""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from .clock import Clock
from .db import DatabasePool


@dataclass(frozen=True)
class RateLimitResult:
    """Outcome of checking or consuming a rate-limit bucket."""

    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int


class RateLimiter(Protocol):
    """Port for fixed-window or sliding-window rate limiting."""

    def consume(
        self, key: str, *, limit: int, window_seconds: int, cost: int = 1
    ) -> RateLimitResult:
        """Increment the bucket for `key` and return whether it is within `limit`."""
        ...

    def peek(self, key: str, *, limit: int, window_seconds: int) -> RateLimitResult:
        """Inspect the current bucket for `key` without incrementing it."""
        ...

    def reset(self, key: str) -> None:
        """Clear the counter for `key`."""
        ...


class PostgresRateLimiter:
    """Fixed-window rate limiter backed by the `auth_attempts` table."""

    def __init__(self, db: DatabasePool, clock: Clock) -> None:
        self._db = db
        self._clock = clock

    def consume(
        self, key: str, *, limit: int, window_seconds: int, cost: int = 1
    ) -> RateLimitResult:
        now = self._clock.now()
        cutoff = now - timedelta(seconds=window_seconds)
        with self._db.transaction() as conn:
            row = conn.execute(
                """
                INSERT INTO auth_attempts (key, window_start, count)
                VALUES (%s, %s, %s)
                ON CONFLICT (key) DO UPDATE SET
                    count = CASE
                        WHEN auth_attempts.window_start <= %s THEN EXCLUDED.count
                        ELSE auth_attempts.count + EXCLUDED.count
                    END,
                    window_start = CASE
                        WHEN auth_attempts.window_start <= %s THEN EXCLUDED.window_start
                        ELSE auth_attempts.window_start
                    END
                RETURNING count, window_start
                """,
                (key, now, cost, cutoff, cutoff),
            ).fetchone()
        assert row is not None
        count = int(row[0])
        window_start: datetime = row[1]
        return _to_result(
            count=count,
            limit=limit,
            window_start=window_start,
            window_seconds=window_seconds,
            now=now,
        )

    def peek(self, key: str, *, limit: int, window_seconds: int) -> RateLimitResult:
        now = self._clock.now()
        cutoff = now - timedelta(seconds=window_seconds)
        with self._db.connect() as conn:
            row = conn.execute(
                """
                SELECT count, window_start
                FROM auth_attempts
                WHERE key = %s AND window_start > %s
                """,
                (key, cutoff),
            ).fetchone()
        if row is None:
            return RateLimitResult(
                allowed=True, limit=limit, remaining=limit, retry_after_seconds=0
            )
        return _to_result(
            count=int(row[0]),
            limit=limit,
            window_start=row[1],
            window_seconds=window_seconds,
            now=now,
            for_peek=True,
        )

    def reset(self, key: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM auth_attempts WHERE key = %s", (key,))


class InMemoryRateLimiter:
    """Thread-safe fixed-window rate limiter for isolated unit tests."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: dict[str, tuple[datetime, int]] = {}

    def consume(
        self, key: str, *, limit: int, window_seconds: int, cost: int = 1
    ) -> RateLimitResult:
        now = self._clock.now()
        cutoff = now - timedelta(seconds=window_seconds)
        with self._lock:
            entry = self._buckets.get(key)
            if entry is None or entry[0] <= cutoff:
                window_start = now
                count = cost
            else:
                window_start = entry[0]
                count = entry[1] + cost
            self._buckets[key] = (window_start, count)
        return _to_result(
            count=count,
            limit=limit,
            window_start=window_start,
            window_seconds=window_seconds,
            now=now,
        )

    def peek(self, key: str, *, limit: int, window_seconds: int) -> RateLimitResult:
        now = self._clock.now()
        cutoff = now - timedelta(seconds=window_seconds)
        with self._lock:
            entry = self._buckets.get(key)
        if entry is None or entry[0] <= cutoff:
            return RateLimitResult(
                allowed=True, limit=limit, remaining=limit, retry_after_seconds=0
            )
        return _to_result(
            count=entry[1],
            limit=limit,
            window_start=entry[0],
            window_seconds=window_seconds,
            now=now,
            for_peek=True,
        )

    def reset(self, key: str) -> None:
        with self._lock:
            self._buckets.pop(key, None)


def _to_result(
    *,
    count: int,
    limit: int,
    window_start: datetime,
    window_seconds: int,
    now: datetime,
    for_peek: bool = False,
) -> RateLimitResult:
    allowed = count < limit if for_peek else count <= limit
    remaining = max(0, limit - count)
    if allowed:
        return RateLimitResult(
            allowed=True, limit=limit, remaining=remaining, retry_after_seconds=0
        )
    reset_at = window_start + timedelta(seconds=window_seconds)
    retry_after = max(1, math.ceil((reset_at - now).total_seconds()))
    return RateLimitResult(
        allowed=False,
        limit=limit,
        remaining=0,
        retry_after_seconds=retry_after,
    )
