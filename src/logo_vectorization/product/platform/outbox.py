"""Transactional outbox table helpers and worker event processor."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from .clock import Clock, SystemClock
from .db import DatabasePool
from .ids import new_uuid7
from .observability import get_product_logger, log_structured

OutboxHandler = Callable[[dict[str, Any]], None]

# Far longer than one delivery takes; each event renews its claim before running.
CLAIM_TTL = timedelta(minutes=5)
RECOVERY_INTERVAL_SECONDS = 60.0


def enqueue_outbox_event(
    conn: psycopg.Connection[Any],
    *,
    topic: str,
    payload: Mapping[str, Any],
    event_id: UUID | None = None,
    available_at: datetime | None = None,
    clock: Clock | None = None,
) -> UUID:
    """Insert an outbox event inside the caller's active database transaction."""
    effective_clock = clock or SystemClock()
    now = effective_clock.now()
    row_id = event_id or new_uuid7(effective_clock)
    conn.execute(
        """
        INSERT INTO outbox (id, topic, payload, status, available_at, created_at)
        VALUES (%s, %s, %s::jsonb, 'pending', %s, %s)
        """,
        (
            row_id,
            topic,
            json.dumps(dict(payload)),
            available_at or now,
            now,
        ),
    )
    return row_id


class OutboxProcessor:
    """Polls due `outbox` rows with SKIP LOCKED and dispatches topic handlers."""

    def __init__(
        self,
        db: DatabasePool,
        clock: Clock | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db = db
        self._clock = clock or SystemClock()
        self._logger = logger or get_product_logger()
        self._handlers: dict[str, OutboxHandler] = {}
        self._next_recovery_at = 0.0

    def register(self, topic: str, handler: OutboxHandler) -> None:
        self._handlers[topic] = handler

    def process_batch(self, *, limit: int = 20) -> int:
        """Claim and execute up to `limit` due outbox events. Returns processed count."""
        monotonic_now = self._clock.monotonic()
        if monotonic_now >= self._next_recovery_at:
            self._recover_abandoned()
            self._next_recovery_at = monotonic_now + RECOVERY_INTERVAL_SECONDS

        now = self._clock.now()
        with self._db.transaction() as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                rows = cur.execute(
                    """
                    SELECT id, topic, payload, attempts, max_attempts
                    FROM outbox
                    WHERE status = 'pending' AND available_at <= %s
                    ORDER BY available_at ASC, id ASC
                    LIMIT %s
                    FOR UPDATE SKIP LOCKED
                    """,
                    (now, limit),
                ).fetchall()
            if not rows:
                return 0
            ids = [row["id"] for row in rows]
            conn.execute(
                """
                UPDATE outbox
                SET status = 'processing', locked_at = %s
                WHERE id = ANY(%s)
                """,
                (now, ids),
            )

        processed = 0
        for row in rows:
            event_id: UUID = row["id"]
            topic: str = row["topic"]
            payload: dict[str, Any] = dict(row["payload"] or {})
            attempts = int(row["attempts"]) + 1
            max_attempts = int(row["max_attempts"])
            if not self._start_attempt(event_id, claimed_at=now, attempts=attempts):
                continue
            handler = self._handlers.get(topic)
            if handler is None:
                self._mark_failed(
                    event_id,
                    attempts=attempts,
                    max_attempts=max_attempts,
                    error_text=f"UnknownTopic:{topic}",
                )
                processed += 1
                continue

            try:
                handler(payload)
            except Exception as exc:
                self._mark_failed(
                    event_id,
                    attempts=attempts,
                    max_attempts=max_attempts,
                    error_text=type(exc).__name__,
                )
                log_structured(
                    self._logger,
                    logging.WARNING,
                    "outbox.delivery_failed",
                    outbox_id=str(event_id),
                    topic=topic,
                    attempts=attempts,
                    error_type=type(exc).__name__,
                )
            else:
                self._mark_sent(event_id)
                log_structured(
                    self._logger,
                    logging.INFO,
                    "outbox.delivered",
                    outbox_id=str(event_id),
                    topic=topic,
                )
            processed += 1
        return processed

    def _recover_abandoned(self) -> None:
        """Release events whose worker stopped before finishing them."""
        with self._db.transaction() as conn:
            recovered = conn.execute(
                """
                UPDATE outbox
                SET status = CASE
                        WHEN attempts >= max_attempts THEN 'failed' ELSE 'pending'
                    END,
                    locked_at = NULL,
                    last_error = 'WorkerLost'
                WHERE status = 'processing' AND locked_at <= %s
                """,
                (self._clock.now() - CLAIM_TTL,),
            ).rowcount
        if recovered:
            log_structured(
                self._logger,
                logging.WARNING,
                "outbox.recovered",
                count=recovered,
            )

    def _start_attempt(
        self, event_id: UUID, *, claimed_at: datetime, attempts: int
    ) -> bool:
        """Renew the claim and count the attempt, unless another worker took over.

        Counting first keeps an event that kills its worker from retrying forever.
        """
        with self._db.transaction() as conn:
            renewed = conn.execute(
                """
                UPDATE outbox
                SET locked_at = %s, attempts = %s
                WHERE id = %s AND status = 'processing' AND locked_at = %s
                """,
                (self._clock.now(), attempts, event_id, claimed_at),
            ).rowcount
        return renewed == 1

    def _mark_sent(self, event_id: UUID) -> None:
        now = self._clock.now()
        with self._db.transaction() as conn:
            conn.execute(
                """
                UPDATE outbox
                SET status = 'sent',
                    payload = '{}'::jsonb,
                    processed_at = %s,
                    locked_at = NULL,
                    last_error = NULL
                WHERE id = %s
                """,
                (now, event_id),
            )

    def _mark_failed(
        self,
        event_id: UUID,
        *,
        attempts: int,
        max_attempts: int,
        error_text: str,
    ) -> None:
        now = self._clock.now()
        exhausted = attempts >= max_attempts
        next_status = "failed" if exhausted else "pending"
        backoff_seconds = min(3600, 15 * (2 ** (attempts - 1)))
        next_available = now + timedelta(seconds=backoff_seconds)
        with self._db.transaction() as conn:
            conn.execute(
                """
                UPDATE outbox
                SET status = %s,
                    attempts = %s,
                    available_at = %s,
                    locked_at = NULL,
                    last_error = %s
                WHERE id = %s
                """,
                (next_status, attempts, next_available, error_text[:200], event_id),
            )
