"""Explicit SQL repository for durable multi-user jobs and job_regions (SPEC-16)."""

from __future__ import annotations

import base64
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import psycopg

from ..platform.db import fetch_all_dicts, fetch_one_dict
from ..platform.errors import AppError
from .models import JobKind, JobStage, JobStatus, RegionOutcomeStatus

MAX_QUEUED_JOBS_PER_USER = 5
DEFAULT_MAX_ATTEMPTS = 2


@dataclass(frozen=True)
class JobRow:
    id: UUID
    owner_id: UUID
    document_id: UUID | None
    kind: JobKind
    selection_revision: int
    selection: dict[str, Any]
    status: JobStatus
    stage: JobStage | None
    idempotency_key: str
    total: int
    finished: int
    attempt: int
    max_attempts: int
    priority: int
    cancel_requested_at: datetime | None
    lease_owner: str | None
    lease_until: datetime | None
    heartbeat_at: datetime | None
    error_code: str | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    updated_at: datetime
    finished_at: datetime | None


@dataclass(frozen=True)
class JobRegionRow:
    job_id: UUID
    position: int
    region_id: UUID
    status: RegionOutcomeStatus
    outcome: dict[str, Any]
    effective_config_digest: str | None
    asset_id: UUID | None
    created_at: datetime


def encode_cursor(ts: datetime, item_id: UUID) -> str:
    payload = json.dumps(
        {"ts": ts.isoformat(), "id": str(item_id)}, separators=(",", ":")
    )
    return base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii").rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        padded = cursor + "=" * ((-len(cursor)) % 4)
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        parsed = json.loads(raw.decode("utf-8"))
        ts = datetime.fromisoformat(str(parsed["ts"]))
        item_id = UUID(str(parsed["id"]))
        return ts, item_id
    except Exception as exc:
        raise AppError(422, "INVALID_REQUEST", "Cursor de paginação inválido.") from exc


def _to_job_row(row: dict[str, Any]) -> JobRow:
    return JobRow(
        id=row["id"],
        owner_id=row["owner_id"],
        document_id=row["document_id"],
        kind=row["kind"],
        selection_revision=int(row["selection_revision"]),
        selection=dict(row.get("selection") or {}),
        status=row["status"],
        stage=row["stage"],
        idempotency_key=str(row["idempotency_key"]),
        total=int(row["total"]),
        finished=int(row["finished"]),
        attempt=int(row["attempt"]),
        max_attempts=int(row["max_attempts"]),
        priority=int(row["priority"]),
        cancel_requested_at=row["cancel_requested_at"],
        lease_owner=row["lease_owner"],
        lease_until=row["lease_until"],
        heartbeat_at=row["heartbeat_at"],
        error_code=row["error_code"],
        error_message=row["error_message"],
        created_at=row["created_at"],
        started_at=row["started_at"],
        updated_at=row["updated_at"],
        finished_at=row["finished_at"],
    )


def _to_job_region_row(row: dict[str, Any]) -> JobRegionRow:
    return JobRegionRow(
        job_id=row["job_id"],
        position=int(row["position"]),
        region_id=row["region_id"],
        status=row["status"],
        outcome=dict(row.get("outcome") or {}),
        effective_config_digest=row["effective_config_digest"],
        asset_id=row["asset_id"],
        created_at=row["created_at"],
    )


class ProcessingRepository:
    """Explicit SQL persistence for `jobs` and `job_regions`."""

    def lock_owner_queue(self, conn: psycopg.Connection[Any], owner_id: UUID) -> None:
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            (str(owner_id),),
        )

    def count_queued_for_owner(
        self, conn: psycopg.Connection[Any], owner_id: UUID
    ) -> int:
        row = conn.execute(
            "SELECT count(*) FROM jobs WHERE owner_id = %s AND status = 'queued'",
            (owner_id,),
        ).fetchone()
        return int(row[0]) if row is not None else 0

    def count_pending_regions_for_owner(
        self, conn: psycopg.Connection[Any], owner_id: UUID
    ) -> int:
        """Regions of unfinished `process` jobs that are not metered as usage yet."""
        row = conn.execute(
            """
            SELECT COALESCE(sum(total - finished), 0)
            FROM jobs
            WHERE owner_id = %s
              AND kind = 'process'
              AND status IN ('queued', 'running')
            """,
            (owner_id,),
        ).fetchone()
        return int(row[0]) if row is not None else 0

    def get_job_by_idempotency(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        document_id: UUID,
        idempotency_key: str,
    ) -> JobRow | None:
        row = fetch_one_dict(
            conn,
            """
            SELECT *
            FROM jobs
            WHERE owner_id = %s AND document_id = %s AND idempotency_key = %s
            """,
            (owner_id, document_id, idempotency_key),
        )
        return _to_job_row(row) if row is not None else None

    def create_job(
        self,
        conn: psycopg.Connection[Any],
        *,
        job_id: UUID,
        owner_id: UUID,
        document_id: UUID | None,
        kind: JobKind,
        selection_revision: int,
        selection_payload: dict[str, Any],
        idempotency_key: str,
        total: int,
        max_attempts: int,
        priority: int,
        now: datetime,
    ) -> JobRow:
        row = fetch_one_dict(
            conn,
            """
            INSERT INTO jobs (
                id, owner_id, document_id, kind, selection_revision, selection,
                status, idempotency_key, total, finished, attempt, max_attempts,
                priority, created_at, updated_at
            )
            VALUES (
                %s, %s, %s, %s, %s, %s::jsonb,
                'queued', %s, %s, 0, 0, %s,
                %s, %s, %s
            )
            RETURNING *
            """,
            (
                job_id,
                owner_id,
                document_id,
                kind,
                selection_revision,
                json.dumps(selection_payload),
                idempotency_key,
                total,
                max_attempts,
                priority,
                now,
                now,
            ),
        )
        assert row is not None
        conn.execute("SELECT pg_notify('jobs_ready', %s)", (str(job_id),))
        return _to_job_row(row)

    def notify_jobs_ready(self, conn: psycopg.Connection[Any], job_id: UUID) -> None:
        conn.execute("SELECT pg_notify('jobs_ready', %s)", (str(job_id),))

    def get_job(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        job_id: UUID,
        for_update: bool = False,
    ) -> JobRow | None:
        lock_sql = " FOR UPDATE" if for_update else ""
        row = fetch_one_dict(
            conn,
            f"SELECT * FROM jobs WHERE id = %s AND owner_id = %s{lock_sql}",
            (job_id, owner_id),
        )
        return _to_job_row(row) if row is not None else None

    def get_job_by_id(
        self,
        conn: psycopg.Connection[Any],
        job_id: UUID,
        *,
        for_update: bool = False,
    ) -> JobRow | None:
        lock_sql = " FOR UPDATE" if for_update else ""
        row = fetch_one_dict(
            conn,
            f"SELECT * FROM jobs WHERE id = %s{lock_sql}",
            (job_id,),
        )
        return _to_job_row(row) if row is not None else None

    def list_jobs(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        document_id: UUID | None,
        cursor: str | None,
        limit: int,
    ) -> tuple[list[JobRow], str | None]:
        params: list[Any] = [owner_id]
        clauses = ["owner_id = %s"]
        if document_id is not None:
            clauses.append("document_id = %s")
            params.append(document_id)
        if cursor:
            c_ts, c_id = decode_cursor(cursor)
            clauses.append("(created_at, id) < (%s, %s)")
            params.extend([c_ts, c_id])
        where_sql = " AND ".join(clauses)
        params.append(limit + 1)

        rows = fetch_all_dicts(
            conn,
            f"""
            SELECT *
            FROM jobs
            WHERE {where_sql}
            ORDER BY created_at DESC, id DESC
            LIMIT %s
            """,
            params,
        )
        has_more = len(rows) > limit
        items = [_to_job_row(r) for r in rows[:limit]]
        next_cursor = (
            encode_cursor(items[-1].created_at, items[-1].id)
            if has_more and items
            else None
        )
        return items, next_cursor

    def list_job_regions(
        self, conn: psycopg.Connection[Any], job_id: UUID
    ) -> list[JobRegionRow]:
        rows = fetch_all_dicts(
            conn,
            """
            SELECT *
            FROM job_regions
            WHERE job_id = %s
            ORDER BY position ASC
            """,
            (job_id,),
        )
        return [_to_job_region_row(r) for r in rows]

    def cancel_job(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        job_id: UUID,
        now: datetime,
    ) -> JobRow | None:
        existing = self.get_job(conn, owner_id=owner_id, job_id=job_id, for_update=True)
        if existing is None:
            return None
        if existing.status == "queued":
            row = fetch_one_dict(
                conn,
                """
                UPDATE jobs
                SET status = 'cancelled',
                    cancel_requested_at = COALESCE(cancel_requested_at, %s),
                    stage = NULL,
                    updated_at = %s,
                    finished_at = COALESCE(finished_at, %s)
                WHERE id = %s
                RETURNING *
                """,
                (now, now, now, job_id),
            )
            assert row is not None
            return _to_job_row(row)
        if existing.status == "running":
            row = fetch_one_dict(
                conn,
                """
                UPDATE jobs
                SET cancel_requested_at = COALESCE(cancel_requested_at, %s),
                    updated_at = %s
                WHERE id = %s
                RETURNING *
                """,
                (now, now, job_id),
            )
            assert row is not None
            conn.execute("SELECT pg_notify('jobs_cancel', %s)", (str(job_id),))
            return _to_job_row(row)
        return existing

    def claim_next_job(
        self,
        conn: psycopg.Connection[Any],
        *,
        worker_id: str,
        now: datetime,
        lease_ttl_s: float,
        max_concurrent_for_owner: Callable[[psycopg.Connection[Any], UUID], int],
    ) -> JobRow | None:
        """Claim one eligible queued job fairly using SKIP LOCKED + advisory owner lock."""
        excluded_owners: list[UUID] = []
        lease_until = now + timedelta(seconds=lease_ttl_s)

        while True:
            conn.execute("SAVEPOINT claim_candidate")
            if excluded_owners:
                candidate = fetch_one_dict(
                    conn,
                    """
                    SELECT id, owner_id
                    FROM jobs
                    WHERE status = 'queued'
                      AND NOT (owner_id = ANY(%s))
                    ORDER BY priority DESC, created_at ASC, id ASC
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                    """,
                    (excluded_owners,),
                )
            else:
                candidate = fetch_one_dict(
                    conn,
                    """
                    SELECT id, owner_id
                    FROM jobs
                    WHERE status = 'queued'
                    ORDER BY priority DESC, created_at ASC, id ASC
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                    """,
                )

            if candidate is None:
                conn.execute("RELEASE SAVEPOINT claim_candidate")
                return None

            cand_id: UUID = candidate["id"]
            cand_owner: UUID = candidate["owner_id"]
            self.lock_owner_queue(conn, cand_owner)

            limit = max_concurrent_for_owner(conn, cand_owner)
            running_row = conn.execute(
                "SELECT count(*) FROM jobs WHERE owner_id = %s AND status = 'running'",
                (cand_owner,),
            ).fetchone()
            running_count = int(running_row[0]) if running_row is not None else 0

            if running_count < limit:
                updated = fetch_one_dict(
                    conn,
                    """
                    UPDATE jobs
                    SET status = 'running',
                        lease_owner = %s,
                        lease_until = %s,
                        heartbeat_at = %s,
                        started_at = COALESCE(started_at, %s),
                        updated_at = %s,
                        attempt = attempt + 1
                    WHERE id = %s
                    RETURNING *
                    """,
                    (worker_id, lease_until, now, now, now, cand_id),
                )
                conn.execute("RELEASE SAVEPOINT claim_candidate")
                assert updated is not None
                return _to_job_row(updated)

            # Another worker holds this owner's concurrency slot; release row lock and try next owner.
            conn.execute("ROLLBACK TO SAVEPOINT claim_candidate")
            conn.execute("RELEASE SAVEPOINT claim_candidate")
            excluded_owners.append(cand_owner)

    def renew_lease(
        self,
        conn: psycopg.Connection[Any],
        *,
        job_id: UUID,
        worker_id: str,
        now: datetime,
        lease_ttl_s: float,
    ) -> tuple[bool, bool]:
        """Extend lease_until if still owned; return `(still_owned, cancel_requested)`."""
        lease_until = now + timedelta(seconds=lease_ttl_s)
        row = conn.execute(
            """
            UPDATE jobs
            SET lease_until = %s,
                heartbeat_at = %s
            WHERE id = %s
              AND status = 'running'
              AND lease_owner = %s
            RETURNING cancel_requested_at IS NOT NULL
            """,
            (lease_until, now, job_id, worker_id),
        ).fetchone()
        if row is None:
            return False, False
        return True, bool(row[0])

    def check_cancel_or_lost(
        self,
        conn: psycopg.Connection[Any],
        *,
        job_id: UUID,
        worker_id: str,
    ) -> tuple[bool, bool]:
        """Lightweight check returning `(still_owned, cancel_requested)`."""
        row = conn.execute(
            """
            SELECT status, lease_owner, cancel_requested_at IS NOT NULL
            FROM jobs
            WHERE id = %s
            """,
            (job_id,),
        ).fetchone()
        if row is None or row[0] != "running" or row[1] != worker_id:
            return False, True
        return True, bool(row[2])

    def update_stage(
        self,
        conn: psycopg.Connection[Any],
        *,
        job_id: UUID,
        worker_id: str,
        stage: JobStage | None,
        now: datetime,
    ) -> None:
        conn.execute(
            """
            UPDATE jobs
            SET stage = %s, updated_at = %s
            WHERE id = %s AND status = 'running' AND lease_owner = %s
            """,
            (stage, now, job_id, worker_id),
        )

    def record_region_and_advance(
        self,
        conn: psycopg.Connection[Any],
        *,
        job_id: UUID,
        worker_id: str,
        position: int,
        region_id: UUID,
        region_status: RegionOutcomeStatus,
        outcome_payload: dict[str, Any],
        effective_config_digest: str | None,
        asset_id: UUID | None,
        now: datetime,
        lease_ttl_s: float,
    ) -> JobRow | None:
        """Atomically persist one region outcome and advance job progress if active."""
        job = self.get_job_by_id(conn, job_id, for_update=True)
        if (
            job is None
            or job.status != "running"
            or job.lease_owner != worker_id
            or job.cancel_requested_at is not None
        ):
            return None

        conn.execute(
            """
            INSERT INTO job_regions (
                job_id, position, region_id, status, outcome,
                effective_config_digest, asset_id, created_at
            )
            VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s, %s)
            ON CONFLICT (job_id, region_id) DO NOTHING
            """,
            (
                job_id,
                position,
                region_id,
                region_status,
                json.dumps(outcome_payload),
                effective_config_digest,
                asset_id,
                now,
            ),
        )

        counts = conn.execute(
            """
            SELECT count(*), count(*) FILTER (WHERE status = 'approved')
            FROM job_regions
            WHERE job_id = %s
            """,
            (job_id,),
        ).fetchone()
        assert counts is not None
        finished_count = int(counts[0])
        approved_count = int(counts[1])
        lease_until = now + timedelta(seconds=lease_ttl_s)

        if finished_count >= job.total:
            final_status: JobStatus = (
                "completed"
                if approved_count == job.total
                else "partial"
                if approved_count > 0
                else "failed"
            )
            updated = fetch_one_dict(
                conn,
                """
                UPDATE jobs
                SET finished = %s,
                    status = %s,
                    stage = NULL,
                    lease_owner = NULL,
                    lease_until = NULL,
                    heartbeat_at = %s,
                    updated_at = %s,
                    finished_at = %s
                WHERE id = %s
                RETURNING *
                """,
                (finished_count, final_status, now, now, now, job_id),
            )
        else:
            updated = fetch_one_dict(
                conn,
                """
                UPDATE jobs
                SET finished = %s,
                    heartbeat_at = %s,
                    lease_until = %s,
                    updated_at = %s
                WHERE id = %s
                RETURNING *
                """,
                (finished_count, now, lease_until, now, job_id),
            )
        assert updated is not None
        return _to_job_row(updated)

    def complete_non_region_job(
        self,
        conn: psycopg.Connection[Any],
        *,
        job_id: UUID,
        worker_id: str,
        status: JobStatus,
        now: datetime,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> JobRow | None:
        row = fetch_one_dict(
            conn,
            """
            UPDATE jobs
            SET status = %s,
                finished = CASE WHEN %s = 'completed' THEN total ELSE finished END,
                stage = NULL,
                lease_owner = NULL,
                lease_until = NULL,
                error_code = %s,
                error_message = %s,
                updated_at = %s,
                finished_at = %s
            WHERE id = %s AND status = 'running' AND lease_owner = %s
            RETURNING *
            """,
            (
                status,
                status,
                error_code,
                error_message,
                now,
                now,
                job_id,
                worker_id,
            ),
        )
        return _to_job_row(row) if row is not None else None

    def mark_cancelled_by_worker(
        self,
        conn: psycopg.Connection[Any],
        *,
        job_id: UUID,
        worker_id: str,
        now: datetime,
    ) -> JobRow | None:
        row = fetch_one_dict(
            conn,
            """
            UPDATE jobs
            SET status = 'cancelled',
                cancel_requested_at = COALESCE(cancel_requested_at, %s),
                stage = NULL,
                lease_owner = NULL,
                lease_until = NULL,
                updated_at = %s,
                finished_at = COALESCE(finished_at, %s)
            WHERE id = %s
              AND status IN ('queued', 'running')
              AND (lease_owner = %s OR lease_owner IS NULL)
            RETURNING *
            """,
            (now, now, now, job_id, worker_id),
        )
        return _to_job_row(row) if row is not None else None

    def requeue_or_fail_infra_error(
        self,
        conn: psycopg.Connection[Any],
        *,
        job_id: UUID,
        worker_id: str,
        error_code: str,
        error_message: str,
        now: datetime,
    ) -> JobRow | None:
        job = self.get_job_by_id(conn, job_id, for_update=True)
        if job is None or job.status != "running" or job.lease_owner != worker_id:
            return None
        if job.cancel_requested_at is not None:
            return self.mark_cancelled_by_worker(
                conn, job_id=job_id, worker_id=worker_id, now=now
            )
        if job.attempt < job.max_attempts:
            row = fetch_one_dict(
                conn,
                """
                UPDATE jobs
                SET status = 'queued',
                    stage = NULL,
                    lease_owner = NULL,
                    lease_until = NULL,
                    error_code = %s,
                    error_message = %s,
                    updated_at = %s
                WHERE id = %s
                RETURNING *
                """,
                (error_code, error_message, now, job_id),
            )
            conn.execute("SELECT pg_notify('jobs_ready', %s)", (str(job_id),))
            assert row is not None
            return _to_job_row(row)
        row = fetch_one_dict(
            conn,
            """
            UPDATE jobs
            SET status = 'failed',
                stage = NULL,
                lease_owner = NULL,
                lease_until = NULL,
                error_code = %s,
                error_message = %s,
                updated_at = %s,
                finished_at = %s
            WHERE id = %s
            RETURNING *
            """,
            (error_code, error_message, now, now, job_id),
        )
        assert row is not None
        return _to_job_row(row)

    def recover_expired_leases(
        self, conn: psycopg.Connection[Any], *, now: datetime, limit: int = 50
    ) -> int:
        """Requeue expired running jobs below max_attempts, or mark WORKER_LOST."""
        rows = fetch_all_dicts(
            conn,
            """
            SELECT id, attempt, max_attempts, cancel_requested_at
            FROM jobs
            WHERE status = 'running' AND lease_until IS NOT NULL AND lease_until < %s
            ORDER BY lease_until ASC
            LIMIT %s
            FOR UPDATE SKIP LOCKED
            """,
            (now, limit),
        )
        recovered = 0
        for row in rows:
            job_id: UUID = row["id"]
            if row["cancel_requested_at"] is not None:
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = 'cancelled',
                        stage = NULL,
                        lease_owner = NULL,
                        lease_until = NULL,
                        updated_at = %s,
                        finished_at = COALESCE(finished_at, %s)
                    WHERE id = %s
                    """,
                    (now, now, job_id),
                )
            elif int(row["attempt"]) < int(row["max_attempts"]):
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = 'queued',
                        stage = NULL,
                        lease_owner = NULL,
                        lease_until = NULL,
                        updated_at = %s
                    WHERE id = %s
                    """,
                    (now, job_id),
                )
                conn.execute("SELECT pg_notify('jobs_ready', %s)", (str(job_id),))
            else:
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = 'failed',
                        stage = NULL,
                        lease_owner = NULL,
                        lease_until = NULL,
                        error_code = 'WORKER_LOST',
                        error_message = 'O processamento foi interrompido antes da conclusão.',
                        updated_at = %s,
                        finished_at = %s
                    WHERE id = %s
                    """,
                    (now, now, job_id),
                )
            recovered += 1
        return recovered

    def count_queued_by_kind(self, conn: psycopg.Connection[Any]) -> dict[str, int]:
        rows = conn.execute(
            "SELECT kind, count(*) FROM jobs WHERE status = 'queued' GROUP BY kind"
        ).fetchall()
        counts = {"process": 0, "inspect": 0, "export": 0}
        for kind, count in rows:
            counts[str(kind)] = int(count)
        return counts

    def count_running_jobs(self, conn: psycopg.Connection[Any]) -> int:
        row = conn.execute(
            "SELECT count(*) FROM jobs WHERE status = 'running'"
        ).fetchone()
        return int(row[0]) if row is not None else 0
