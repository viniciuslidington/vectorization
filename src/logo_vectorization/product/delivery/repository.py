"""Explicit SQL repository for `exports` and per-owner `exports_cache`."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg

from ..platform.db import fetch_all_dicts, fetch_one_dict
from .models import ExportFormat, ExportStatus


@dataclass(frozen=True)
class ExportRow:
    id: UUID
    owner_id: UUID
    asset_id: UUID | None
    job_id: UUID | None
    queue_job_id: UUID | None
    idempotency_key: str
    request_hash: str
    export_key: str
    format: ExportFormat
    layout: dict[str, Any]
    filename: str
    content_type: str
    status: ExportStatus
    blob_key: str | None
    size_bytes: int | None
    error_code: str | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None


@dataclass(frozen=True)
class ExportCacheRow:
    owner_id: UUID
    export_key: str
    blob_key: str
    content_type: str
    size_bytes: int
    created_at: datetime
    expires_at: datetime


def _to_export_row(row: dict[str, Any]) -> ExportRow:
    return ExportRow(
        id=row["id"],
        owner_id=row["owner_id"],
        asset_id=row["asset_id"],
        job_id=row["job_id"],
        queue_job_id=row["queue_job_id"],
        idempotency_key=str(row["idempotency_key"]),
        request_hash=str(row["request_hash"]),
        export_key=str(row["export_key"]),
        format=row["format"],
        layout=dict(row.get("layout") or {}),
        filename=str(row["filename"]),
        content_type=str(row["content_type"]),
        status=row["status"],
        blob_key=row["blob_key"],
        size_bytes=int(row["size_bytes"]) if row["size_bytes"] is not None else None,
        error_code=row["error_code"],
        error_message=row["error_message"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        finished_at=row["finished_at"],
    )


def _to_cache_row(row: dict[str, Any]) -> ExportCacheRow:
    return ExportCacheRow(
        owner_id=row["owner_id"],
        export_key=str(row["export_key"]),
        blob_key=str(row["blob_key"]),
        content_type=str(row["content_type"]),
        size_bytes=int(row["size_bytes"]),
        created_at=row["created_at"],
        expires_at=row["expires_at"],
    )


class DeliveryRepository:
    """SQL persistence for exports, per-owner cache entries, and TTL purge."""

    def lock_owner_export_key(
        self, conn: psycopg.Connection[Any], owner_id: UUID, export_key: str
    ) -> None:
        conn.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            (f"{owner_id}:{export_key}",),
        )

    def lock_owner_request(
        self,
        conn: psycopg.Connection[Any],
        owner_id: UUID,
        *,
        idempotency_key: str,
        export_key: str,
    ) -> None:
        """Serialize requests that share an idempotency key or the same output.

        The idempotency key always comes first, so two requests cannot deadlock.
        """
        self.lock_owner_export_key(conn, owner_id, f"idempotency:{idempotency_key}")
        self.lock_owner_export_key(conn, owner_id, export_key)

    def get_by_idempotency(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        idempotency_key: str,
    ) -> ExportRow | None:
        row = fetch_one_dict(
            conn,
            "SELECT * FROM exports WHERE owner_id = %s AND idempotency_key = %s",
            (owner_id, idempotency_key),
        )
        return _to_export_row(row) if row is not None else None

    def get_export(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        export_id: UUID,
        for_update: bool = False,
    ) -> ExportRow | None:
        lock_sql = " FOR UPDATE" if for_update else ""
        row = fetch_one_dict(
            conn,
            f"SELECT * FROM exports WHERE id = %s AND owner_id = %s{lock_sql}",
            (export_id, owner_id),
        )
        return _to_export_row(row) if row is not None else None

    def get_inflight_by_key(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        export_key: str,
    ) -> ExportRow | None:
        row = fetch_one_dict(
            conn,
            """
            SELECT *
            FROM exports
            WHERE owner_id = %s
              AND export_key = %s
              AND status IN ('queued', 'running')
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (owner_id, export_key),
        )
        return _to_export_row(row) if row is not None else None

    def get_valid_cache_entry(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        export_key: str,
        now: datetime,
    ) -> ExportCacheRow | None:
        row = fetch_one_dict(
            conn,
            """
            SELECT *
            FROM exports_cache
            WHERE owner_id = %s AND export_key = %s AND expires_at > %s
            """,
            (owner_id, export_key, now),
        )
        return _to_cache_row(row) if row is not None else None

    def upsert_cache_entry(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        export_key: str,
        blob_key: str,
        content_type: str,
        size_bytes: int,
        now: datetime,
        expires_at: datetime,
    ) -> None:
        conn.execute(
            """
            INSERT INTO exports_cache (
                owner_id, export_key, blob_key, content_type, size_bytes, created_at, expires_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (owner_id, export_key) DO UPDATE SET
                blob_key = EXCLUDED.blob_key,
                content_type = EXCLUDED.content_type,
                size_bytes = EXCLUDED.size_bytes,
                created_at = EXCLUDED.created_at,
                expires_at = EXCLUDED.expires_at
            """,
            (
                owner_id,
                export_key,
                blob_key,
                content_type,
                size_bytes,
                now,
                expires_at,
            ),
        )

    def create_export(
        self,
        conn: psycopg.Connection[Any],
        *,
        export_id: UUID,
        owner_id: UUID,
        asset_id: UUID | None,
        job_id: UUID | None,
        queue_job_id: UUID | None,
        idempotency_key: str,
        request_hash: str,
        export_key: str,
        fmt: ExportFormat,
        layout: dict[str, Any],
        filename: str,
        content_type: str,
        status: ExportStatus,
        blob_key: str | None,
        size_bytes: int | None,
        now: datetime,
        finished_at: datetime | None = None,
    ) -> ExportRow:
        row = fetch_one_dict(
            conn,
            """
            INSERT INTO exports (
                id, owner_id, asset_id, job_id, queue_job_id,
                idempotency_key, request_hash, export_key, format, layout,
                filename, content_type, status, blob_key, size_bytes,
                created_at, updated_at, finished_at
            )
            VALUES (
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s::jsonb,
                %s, %s, %s, %s, %s,
                %s, %s, %s
            )
            RETURNING *
            """,
            (
                export_id,
                owner_id,
                asset_id,
                job_id,
                queue_job_id,
                idempotency_key,
                request_hash,
                export_key,
                fmt,
                json.dumps(layout),
                filename,
                content_type,
                status,
                blob_key,
                size_bytes,
                now,
                now,
                finished_at,
            ),
        )
        assert row is not None
        return _to_export_row(row)

    def set_queue_job_id(
        self,
        conn: psycopg.Connection[Any],
        *,
        export_id: UUID,
        queue_job_id: UUID,
    ) -> None:
        conn.execute(
            "UPDATE exports SET queue_job_id = %s WHERE id = %s",
            (queue_job_id, export_id),
        )

    def mark_running(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        export_id: UUID,
        now: datetime,
    ) -> None:
        conn.execute(
            """
            UPDATE exports
            SET status = 'running', updated_at = %s
            WHERE id = %s AND owner_id = %s AND status = 'queued'
            """,
            (now, export_id, owner_id),
        )

    def mark_completed(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        export_id: UUID,
        blob_key: str,
        size_bytes: int,
        now: datetime,
    ) -> ExportRow | None:
        row = fetch_one_dict(
            conn,
            """
            UPDATE exports
            SET status = 'completed',
                blob_key = %s,
                size_bytes = %s,
                error_code = NULL,
                error_message = NULL,
                updated_at = %s,
                finished_at = %s
            WHERE id = %s AND owner_id = %s
            RETURNING *
            """,
            (blob_key, size_bytes, now, now, export_id, owner_id),
        )
        return _to_export_row(row) if row is not None else None

    def mark_failed(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        export_id: UUID,
        error_code: str,
        error_message: str,
        now: datetime,
    ) -> None:
        conn.execute(
            """
            UPDATE exports
            SET status = 'failed',
                error_code = %s,
                error_message = %s,
                updated_at = %s,
                finished_at = %s
            WHERE id = %s AND owner_id = %s
            """,
            (error_code, error_message, now, now, export_id, owner_id),
        )

    def settle_ended_queue_jobs(
        self, conn: psycopg.Connection[Any], *, now: datetime
    ) -> int:
        """Close in-flight exports whose queue job already failed or was cancelled."""
        return conn.execute(
            """
            UPDATE exports
            SET status = jobs.status,
                error_code = jobs.error_code,
                error_message = jobs.error_message,
                updated_at = %s,
                finished_at = %s
            FROM jobs
            WHERE exports.queue_job_id = jobs.id
              AND exports.status IN ('queued', 'running')
              AND jobs.status IN ('failed', 'cancelled')
            """,
            (now, now),
        ).rowcount

    def mark_cancelled(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        export_id: UUID,
        now: datetime,
    ) -> None:
        conn.execute(
            """
            UPDATE exports
            SET status = 'cancelled',
                updated_at = %s,
                finished_at = %s
            WHERE id = %s AND owner_id = %s AND status IN ('queued', 'running')
            """,
            (now, now, export_id, owner_id),
        )

    def lock_expired_cache_entries(
        self, conn: psycopg.Connection[Any], *, now: datetime, limit: int = 100
    ) -> list[tuple[UUID, str, str]]:
        rows = fetch_all_dicts(
            conn,
            """
            SELECT owner_id, export_key, blob_key
            FROM exports_cache
            WHERE expires_at <= %s
            ORDER BY expires_at ASC
            LIMIT %s
            FOR UPDATE SKIP LOCKED
            """,
            (now, limit),
        )
        return [(r["owner_id"], str(r["export_key"]), str(r["blob_key"])) for r in rows]

    def delete_cache_entry(
        self, conn: psycopg.Connection[Any], *, owner_id: UUID, export_key: str
    ) -> None:
        conn.execute(
            "DELETE FROM exports_cache WHERE owner_id = %s AND export_key = %s",
            (owner_id, export_key),
        )
