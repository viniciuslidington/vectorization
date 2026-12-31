"""Explicit SQL repository for projects, uploads, documents, selections, assets, and purge."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg

from ..platform.db import fetch_all_dicts, fetch_one_dict
from ..platform.errors import AppError
from .models import DocumentStatus, JobSummary


@dataclass(frozen=True)
class ProjectRow:
    id: UUID
    owner_id: UUID
    name: str
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None
    document_count: int = 0
    asset_count: int = 0
    thumbnail_url: str | None = None


@dataclass(frozen=True)
class UploadRow:
    id: UUID
    owner_id: UUID
    project_id: UUID
    blob_key: str
    filename_display: str
    expected_size_bytes: int
    expected_sha256: str
    status: str
    document_id: UUID | None
    expires_at: datetime
    created_at: datetime
    completed_at: datetime | None


@dataclass(frozen=True)
class DocumentRow:
    id: UUID
    project_id: UUID
    owner_id: UUID
    filename_display: str
    source_format: str
    size_bytes: int
    sha256: str
    status: DocumentStatus
    page_count: int
    document_json: dict[str, Any] | list[Any] | None
    detections_json: list[Any] | None
    source_blob_key: str | None
    preview_blob_keys: dict[str, str]
    artifact_blob_keys: dict[str, str]
    last_accessed_at: datetime
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None


@dataclass(frozen=True)
class SelectionRevisionRow:
    document_id: UUID
    revision: int
    payload: list[dict[str, Any]]
    actor_id: UUID | None
    created_at: datetime


@dataclass(frozen=True)
class AssetRow:
    id: UUID
    owner_id: UUID
    project_id: UUID
    document_id: UUID | None
    job_id: UUID | None
    region_id: UUID | None
    name: str
    sha256: str
    size_bytes: int
    view_box: dict[str, Any]
    strategy: str
    quality: dict[str, Any]
    blob_key: str
    created_at: datetime
    deleted_at: datetime | None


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


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _to_project_row(row: dict[str, Any]) -> ProjectRow:
    return ProjectRow(
        id=row["id"],
        owner_id=row["owner_id"],
        name=str(row["name"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        deleted_at=row["deleted_at"],
        document_count=int(row.get("document_count") or 0),
        asset_count=int(row.get("asset_count") or 0),
        thumbnail_url=row.get("thumbnail_url"),
    )


def _to_upload_row(row: dict[str, Any]) -> UploadRow:
    return UploadRow(
        id=row["id"],
        owner_id=row["owner_id"],
        project_id=row["project_id"],
        blob_key=str(row["blob_key"]),
        filename_display=str(row["filename_display"]),
        expected_size_bytes=int(row["expected_size_bytes"]),
        expected_sha256=str(row["expected_sha256"]),
        status=str(row["status"]),
        document_id=row["document_id"],
        expires_at=row["expires_at"],
        created_at=row["created_at"],
        completed_at=row["completed_at"],
    )


def _to_document_row(row: dict[str, Any]) -> DocumentRow:
    previews_raw = row.get("preview_blob_keys") or {}
    artifacts_raw = row.get("artifact_blob_keys") or {}
    return DocumentRow(
        id=row["id"],
        project_id=row["project_id"],
        owner_id=row["owner_id"],
        filename_display=str(row["filename_display"]),
        source_format=str(row["source_format"]),
        size_bytes=int(row["size_bytes"]),
        sha256=str(row["sha256"]),
        status=row["status"],
        page_count=int(row["page_count"]),
        document_json=row["document_json"],
        detections_json=row["detections_json"],
        source_blob_key=row["source_blob_key"],
        preview_blob_keys={str(k): str(v) for k, v in dict(previews_raw).items()},
        artifact_blob_keys={str(k): str(v) for k, v in dict(artifacts_raw).items()},
        last_accessed_at=row["last_accessed_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        deleted_at=row["deleted_at"],
    )


def _to_asset_row(row: dict[str, Any]) -> AssetRow:
    return AssetRow(
        id=row["id"],
        owner_id=row["owner_id"],
        project_id=row["project_id"],
        document_id=row["document_id"],
        job_id=row["job_id"],
        region_id=row["region_id"],
        name=str(row["name"]),
        sha256=str(row["sha256"]),
        size_bytes=int(row["size_bytes"]),
        view_box=dict(row.get("view_box") or {}),
        strategy=str(row["strategy"]),
        quality=dict(row.get("quality") or {}),
        blob_key=str(row["blob_key"]),
        created_at=row["created_at"],
        deleted_at=row["deleted_at"],
    )


class LibraryRepository:
    """SQL persistence for F2 library resources and retention/purge."""

    def ensure_local_dev_user(
        self, conn: psycopg.Connection[Any], user_id: UUID, now: datetime
    ) -> None:
        conn.execute(
            """
            INSERT INTO users (
                id, email, email_verified_at, password_hash, display_name,
                status, token_version, created_at, updated_at
            )
            VALUES (%s, 'dev@localhost', %s, NULL, 'Desenvolvedor Local', 'active', 0, %s, %s)
            ON CONFLICT (id) DO NOTHING
            """,
            (user_id, now, now, now),
        )

    # ---- Projects ----

    def create_project(
        self,
        conn: psycopg.Connection[Any],
        *,
        project_id: UUID,
        owner_id: UUID,
        name: str,
        now: datetime,
    ) -> ProjectRow:
        row = fetch_one_dict(
            conn,
            """
            INSERT INTO projects (id, owner_id, name, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING id, owner_id, name, created_at, updated_at, deleted_at,
                      0 AS document_count, 0 AS asset_count, NULL::text AS thumbnail_url
            """,
            (project_id, owner_id, name, now, now),
        )
        assert row is not None
        return _to_project_row(row)

    def get_project(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        project_id: UUID,
    ) -> ProjectRow | None:
        row = fetch_one_dict(
            conn,
            """
            SELECT p.id, p.owner_id, p.name, p.created_at, p.updated_at, p.deleted_at,
                   (
                       SELECT count(*)
                       FROM documents d
                       WHERE d.project_id = p.id AND d.deleted_at IS NULL
                   ) AS document_count,
                   (
                       SELECT count(*)
                       FROM assets a
                       WHERE a.project_id = p.id AND a.deleted_at IS NULL
                   ) AS asset_count,
                   COALESCE(
                       (
                           SELECT '/v2/assets/' || a.id::text || '/preview'
                           FROM assets a
                           WHERE a.project_id = p.id AND a.deleted_at IS NULL
                           ORDER BY a.created_at DESC, a.id DESC
                           LIMIT 1
                       ),
                       (
                           SELECT '/v2/documents/' || d.id::text || '/pages/0/preview'
                           FROM documents d
                           WHERE d.project_id = p.id
                             AND d.deleted_at IS NULL
                             AND d.status = 'ready'
                             AND d.page_count > 0
                           ORDER BY d.created_at DESC, d.id DESC
                           LIMIT 1
                       )
                   ) AS thumbnail_url
            FROM projects p
            WHERE p.id = %s AND p.owner_id = %s AND p.deleted_at IS NULL
            """,
            (project_id, owner_id),
        )
        return _to_project_row(row) if row is not None else None

    def list_projects(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        q: str | None,
        cursor: str | None,
        limit: int,
    ) -> tuple[list[ProjectRow], str | None]:
        params: list[Any] = [owner_id]
        clauses = ["p.owner_id = %s", "p.deleted_at IS NULL"]
        if q:
            escaped = _escape_like(q.strip())
            if escaped:
                clauses.append("p.name ILIKE %s ESCAPE '\\'")
                params.append(f"%{escaped}%")
        if cursor:
            c_ts, c_id = decode_cursor(cursor)
            clauses.append("(p.updated_at, p.id) < (%s, %s)")
            params.extend([c_ts, c_id])
        where_sql = " AND ".join(clauses)
        params.append(limit + 1)

        rows = fetch_all_dicts(
            conn,
            f"""
            SELECT p.id, p.owner_id, p.name, p.created_at, p.updated_at, p.deleted_at,
                   (
                       SELECT count(*)
                       FROM documents d
                       WHERE d.project_id = p.id AND d.deleted_at IS NULL
                   ) AS document_count,
                   (
                       SELECT count(*)
                       FROM assets a
                       WHERE a.project_id = p.id AND a.deleted_at IS NULL
                   ) AS asset_count,
                   COALESCE(
                       (
                           SELECT '/v2/assets/' || a.id::text || '/preview'
                           FROM assets a
                           WHERE a.project_id = p.id AND a.deleted_at IS NULL
                           ORDER BY a.created_at DESC, a.id DESC
                           LIMIT 1
                       ),
                       (
                           SELECT '/v2/documents/' || d.id::text || '/pages/0/preview'
                           FROM documents d
                           WHERE d.project_id = p.id
                             AND d.deleted_at IS NULL
                             AND d.status = 'ready'
                             AND d.page_count > 0
                           ORDER BY d.created_at DESC, d.id DESC
                           LIMIT 1
                       )
                   ) AS thumbnail_url
            FROM projects p
            WHERE {where_sql}
            ORDER BY p.updated_at DESC, p.id DESC
            LIMIT %s
            """,
            params,
        )
        has_more = len(rows) > limit
        items = [_to_project_row(r) for r in rows[:limit]]
        next_cursor = (
            encode_cursor(items[-1].updated_at, items[-1].id)
            if has_more and items
            else None
        )
        return items, next_cursor

    def update_project_name(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        project_id: UUID,
        name: str,
        now: datetime,
    ) -> ProjectRow | None:
        row = conn.execute(
            """
            UPDATE projects
            SET name = %s, updated_at = %s
            WHERE id = %s AND owner_id = %s AND deleted_at IS NULL
            RETURNING id
            """,
            (name, now, project_id, owner_id),
        ).fetchone()
        if row is None:
            return None
        return self.get_project(conn, owner_id=owner_id, project_id=project_id)

    def touch_project(
        self, conn: psycopg.Connection[Any], project_id: UUID, now: datetime
    ) -> None:
        conn.execute(
            "UPDATE projects SET updated_at = %s WHERE id = %s AND deleted_at IS NULL",
            (now, project_id),
        )

    def soft_delete_project(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        project_id: UUID,
        now: datetime,
    ) -> bool:
        cur = conn.execute(
            """
            UPDATE projects
            SET deleted_at = %s, updated_at = %s
            WHERE id = %s AND owner_id = %s AND deleted_at IS NULL
            """,
            (now, now, project_id, owner_id),
        )
        if cur.rowcount == 0:
            return False
        conn.execute(
            """
            UPDATE documents
            SET deleted_at = %s, updated_at = %s
            WHERE project_id = %s AND owner_id = %s AND deleted_at IS NULL
            """,
            (now, now, project_id, owner_id),
        )
        conn.execute(
            """
            UPDATE assets
            SET deleted_at = %s
            WHERE project_id = %s AND owner_id = %s AND deleted_at IS NULL
            """,
            (now, project_id, owner_id),
        )
        return True

    # ---- Uploads ----

    def create_upload(
        self,
        conn: psycopg.Connection[Any],
        *,
        upload_id: UUID,
        owner_id: UUID,
        project_id: UUID,
        blob_key: str,
        filename_display: str,
        expected_size_bytes: int,
        expected_sha256: str,
        expires_at: datetime,
        now: datetime,
    ) -> UploadRow:
        row = fetch_one_dict(
            conn,
            """
            INSERT INTO uploads (
                id, owner_id, project_id, blob_key, filename_display,
                expected_size_bytes, expected_sha256, status, expires_at, created_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, 'pending', %s, %s)
            RETURNING *
            """,
            (
                upload_id,
                owner_id,
                project_id,
                blob_key,
                filename_display,
                expected_size_bytes,
                expected_sha256,
                expires_at,
                now,
            ),
        )
        assert row is not None
        return _to_upload_row(row)

    def get_upload_for_update(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        upload_id: UUID,
    ) -> UploadRow | None:
        row = fetch_one_dict(
            conn,
            """
            SELECT u.*
            FROM uploads u
            JOIN projects p ON p.id = u.project_id
            WHERE u.id = %s AND u.owner_id = %s AND p.deleted_at IS NULL
            FOR UPDATE OF u
            """,
            (upload_id, owner_id),
        )
        return _to_upload_row(row) if row is not None else None

    def mark_upload_completed(
        self,
        conn: psycopg.Connection[Any],
        *,
        upload_id: UUID,
        document_id: UUID,
        now: datetime,
    ) -> None:
        conn.execute(
            """
            UPDATE uploads
            SET status = 'completed', document_id = %s, completed_at = %s
            WHERE id = %s
            """,
            (document_id, now, upload_id),
        )

    def mark_upload_expired(
        self, conn: psycopg.Connection[Any], upload_id: UUID
    ) -> None:
        conn.execute(
            "UPDATE uploads SET status = 'expired' WHERE id = %s AND status = 'pending'",
            (upload_id,),
        )

    # ---- Documents & Selections ----

    def create_document(
        self,
        conn: psycopg.Connection[Any],
        *,
        document_id: UUID,
        project_id: UUID,
        owner_id: UUID,
        filename_display: str,
        source_format: str,
        size_bytes: int,
        sha256: str,
        status: DocumentStatus,
        page_count: int,
        document_json: dict[str, Any] | None,
        detections_json: list[Any] | None,
        source_blob_key: str | None,
        preview_blob_keys: dict[str, str],
        artifact_blob_keys: dict[str, str],
        now: datetime,
    ) -> DocumentRow:
        row = fetch_one_dict(
            conn,
            """
            INSERT INTO documents (
                id, project_id, owner_id, filename_display, source_format,
                size_bytes, sha256, status, page_count,
                document_json, detections_json,
                source_blob_key, preview_blob_keys, artifact_blob_keys,
                last_accessed_at, created_at, updated_at
            )
            VALUES (
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s,
                %s::jsonb, %s::jsonb,
                %s, %s::jsonb, %s::jsonb,
                %s, %s, %s
            )
            RETURNING *
            """,
            (
                document_id,
                project_id,
                owner_id,
                filename_display,
                source_format,
                size_bytes,
                sha256,
                status,
                page_count,
                json.dumps(document_json) if document_json is not None else None,
                json.dumps(detections_json) if detections_json is not None else None,
                source_blob_key,
                json.dumps(preview_blob_keys),
                json.dumps(artifact_blob_keys),
                now,
                now,
                now,
            ),
        )
        assert row is not None
        return _to_document_row(row)

    def get_document(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        document_id: UUID,
        for_update: bool = False,
    ) -> DocumentRow | None:
        lock_sql = " FOR UPDATE OF d" if for_update else ""
        row = fetch_one_dict(
            conn,
            f"""
            SELECT d.*
            FROM documents d
            JOIN projects p ON p.id = d.project_id
            WHERE d.id = %s
              AND d.owner_id = %s
              AND d.deleted_at IS NULL
              AND p.deleted_at IS NULL
            {lock_sql}
            """,
            (document_id, owner_id),
        )
        return _to_document_row(row) if row is not None else None

    def list_documents_for_project(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        project_id: UUID,
    ) -> list[DocumentRow]:
        rows = fetch_all_dicts(
            conn,
            """
            SELECT d.*
            FROM documents d
            WHERE d.project_id = %s AND d.owner_id = %s AND d.deleted_at IS NULL
            ORDER BY d.created_at DESC, d.id DESC
            """,
            (project_id, owner_id),
        )
        return [_to_document_row(r) for r in rows]

    def list_jobs_for_project(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        project_id: UUID,
        limit: int,
    ) -> list[JobSummary]:
        """Latest processing jobs of the project's documents, newest first."""
        rows = fetch_all_dicts(
            conn,
            """
            SELECT j.id, j.document_id, j.kind, j.status, j.total, j.finished,
                   j.stage, j.error_code, j.error_message, j.created_at, j.finished_at
            FROM jobs j
            JOIN documents d ON d.id = j.document_id
            WHERE d.project_id = %s
              AND d.owner_id = %s
              AND d.deleted_at IS NULL
              AND j.kind = 'process'
            ORDER BY j.created_at DESC, j.id DESC
            LIMIT %s
            """,
            (project_id, owner_id, limit),
        )
        return [JobSummary.model_validate(row) for row in rows]

    def touch_document_access(
        self, conn: psycopg.Connection[Any], document_id: UUID, now: datetime
    ) -> None:
        conn.execute(
            "UPDATE documents SET last_accessed_at = %s WHERE id = %s",
            (now, document_id),
        )

    def soft_delete_document(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        document_id: UUID,
        now: datetime,
    ) -> bool:
        cur = conn.execute(
            """
            UPDATE documents
            SET deleted_at = %s, updated_at = %s
            WHERE id = %s AND owner_id = %s AND deleted_at IS NULL
            """,
            (now, now, document_id, owner_id),
        )
        return cur.rowcount > 0

    def insert_selection_revision(
        self,
        conn: psycopg.Connection[Any],
        *,
        document_id: UUID,
        revision: int,
        regions_payload: list[dict[str, Any]],
        actor_id: UUID | None,
        now: datetime,
    ) -> SelectionRevisionRow:
        row = fetch_one_dict(
            conn,
            """
            INSERT INTO selection_revisions (document_id, revision, payload, actor_id, created_at)
            VALUES (%s, %s, %s::jsonb, %s, %s)
            RETURNING document_id, revision, payload, actor_id, created_at
            """,
            (document_id, revision, json.dumps(regions_payload), actor_id, now),
        )
        assert row is not None
        return SelectionRevisionRow(
            document_id=row["document_id"],
            revision=int(row["revision"]),
            payload=list(row["payload"]),
            actor_id=row["actor_id"],
            created_at=row["created_at"],
        )

    def get_latest_selection_revision(
        self, conn: psycopg.Connection[Any], document_id: UUID
    ) -> SelectionRevisionRow | None:
        row = fetch_one_dict(
            conn,
            """
            SELECT document_id, revision, payload, actor_id, created_at
            FROM selection_revisions
            WHERE document_id = %s
            ORDER BY revision DESC
            LIMIT 1
            """,
            (document_id,),
        )
        if row is None:
            return None
        return SelectionRevisionRow(
            document_id=row["document_id"],
            revision=int(row["revision"]),
            payload=list(row["payload"]),
            actor_id=row["actor_id"],
            created_at=row["created_at"],
        )

    def list_selection_history(
        self,
        conn: psycopg.Connection[Any],
        *,
        document_id: UUID,
        limit: int,
    ) -> list[SelectionRevisionRow]:
        rows = fetch_all_dicts(
            conn,
            """
            SELECT document_id, revision, payload, actor_id, created_at
            FROM selection_revisions
            WHERE document_id = %s
            ORDER BY revision DESC
            LIMIT %s
            """,
            (document_id, limit),
        )
        return [
            SelectionRevisionRow(
                document_id=r["document_id"],
                revision=int(r["revision"]),
                payload=list(r["payload"]),
                actor_id=r["actor_id"],
                created_at=r["created_at"],
            )
            for r in rows
        ]

    def prune_selection_history(
        self, conn: psycopg.Connection[Any], document_id: UUID, *, keep: int = 50
    ) -> int:
        cur = conn.execute(
            """
            DELETE FROM selection_revisions
            WHERE document_id = %s
              AND revision NOT IN (
                  SELECT revision
                  FROM selection_revisions
                  WHERE document_id = %s
                  ORDER BY revision DESC
                  LIMIT %s
              )
            """,
            (document_id, document_id, keep),
        )
        return cur.rowcount

    # ---- Assets ----

    def count_project_assets(
        self, conn: psycopg.Connection[Any], project_id: UUID
    ) -> int:
        row = conn.execute(
            "SELECT count(*) FROM assets WHERE project_id = %s AND deleted_at IS NULL",
            (project_id,),
        ).fetchone()
        return int(row[0]) if row is not None else 0

    def create_asset(
        self,
        conn: psycopg.Connection[Any],
        *,
        asset_id: UUID,
        owner_id: UUID,
        project_id: UUID,
        document_id: UUID | None,
        job_id: UUID | None,
        region_id: UUID | None,
        name: str,
        sha256: str,
        size_bytes: int,
        view_box: dict[str, Any],
        strategy: str,
        quality: dict[str, Any],
        blob_key: str,
        now: datetime,
    ) -> AssetRow:
        row = fetch_one_dict(
            conn,
            """
            INSERT INTO assets (
                id, owner_id, project_id, document_id, job_id, region_id,
                name, sha256, size_bytes, view_box, strategy, quality, blob_key, created_at
            )
            VALUES (
                %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s::jsonb, %s, %s::jsonb, %s, %s
            )
            RETURNING *
            """,
            (
                asset_id,
                owner_id,
                project_id,
                document_id,
                job_id,
                region_id,
                name,
                sha256,
                size_bytes,
                json.dumps(view_box),
                strategy,
                json.dumps(quality),
                blob_key,
                now,
            ),
        )
        assert row is not None
        return _to_asset_row(row)

    def get_asset(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        asset_id: UUID,
    ) -> AssetRow | None:
        row = fetch_one_dict(
            conn,
            """
            SELECT a.*
            FROM assets a
            JOIN projects p ON p.id = a.project_id
            WHERE a.id = %s
              AND a.owner_id = %s
              AND a.deleted_at IS NULL
              AND p.deleted_at IS NULL
            """,
            (asset_id, owner_id),
        )
        return _to_asset_row(row) if row is not None else None

    def list_assets(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        project_id: UUID | None,
        cursor: str | None,
        limit: int,
    ) -> tuple[list[AssetRow], str | None]:
        params: list[Any] = [owner_id]
        clauses = ["a.owner_id = %s", "a.deleted_at IS NULL", "p.deleted_at IS NULL"]
        if project_id is not None:
            clauses.append("a.project_id = %s")
            params.append(project_id)
        if cursor:
            c_ts, c_id = decode_cursor(cursor)
            clauses.append("(a.created_at, a.id) < (%s, %s)")
            params.extend([c_ts, c_id])
        where_sql = " AND ".join(clauses)
        params.append(limit + 1)

        rows = fetch_all_dicts(
            conn,
            f"""
            SELECT a.*
            FROM assets a
            JOIN projects p ON p.id = a.project_id
            WHERE {where_sql}
            ORDER BY a.created_at DESC, a.id DESC
            LIMIT %s
            """,
            params,
        )
        has_more = len(rows) > limit
        items = [_to_asset_row(r) for r in rows[:limit]]
        next_cursor = (
            encode_cursor(items[-1].created_at, items[-1].id)
            if has_more and items
            else None
        )
        return items, next_cursor

    def update_asset_name(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        asset_id: UUID,
        name: str,
    ) -> AssetRow | None:
        row = fetch_one_dict(
            conn,
            """
            UPDATE assets a
            SET name = %s
            FROM projects p
            WHERE a.project_id = p.id
              AND a.id = %s
              AND a.owner_id = %s
              AND a.deleted_at IS NULL
              AND p.deleted_at IS NULL
            RETURNING a.*
            """,
            (name, asset_id, owner_id),
        )
        return _to_asset_row(row) if row is not None else None

    def soft_delete_asset(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        asset_id: UUID,
        now: datetime,
    ) -> AssetRow | None:
        row = fetch_one_dict(
            conn,
            """
            UPDATE assets a
            SET deleted_at = %s
            FROM projects p
            WHERE a.project_id = p.id
              AND a.id = %s
              AND a.owner_id = %s
              AND a.deleted_at IS NULL
              AND p.deleted_at IS NULL
            RETURNING a.*
            """,
            (now, asset_id, owner_id),
        )
        return _to_asset_row(row) if row is not None else None

    # ---- Retention & Purge (LIB-07, LIB-08) ----

    def is_user_email_verified(
        self, conn: psycopg.Connection[Any], user_id: UUID
    ) -> bool:
        row = conn.execute(
            "SELECT email_verified_at IS NOT NULL FROM users WHERE id = %s",
            (user_id,),
        ).fetchone()
        return bool(row[0]) if row is not None else False

    def lock_soft_deleted_assets_for_purge(
        self, conn: psycopg.Connection[Any], cutoff: datetime, *, limit: int = 100
    ) -> list[tuple[UUID, str, int]]:
        rows = conn.execute(
            """
            SELECT id, blob_key, size_bytes
            FROM assets
            WHERE deleted_at IS NOT NULL AND deleted_at <= %s
            ORDER BY deleted_at ASC
            LIMIT %s
            FOR UPDATE SKIP LOCKED
            """,
            (cutoff, limit),
        ).fetchall()
        return [(r[0], str(r[1]), int(r[2])) for r in rows]

    def hard_delete_asset(self, conn: psycopg.Connection[Any], asset_id: UUID) -> None:
        conn.execute("DELETE FROM assets WHERE id = %s", (asset_id,))

    def lock_soft_deleted_documents_for_purge(
        self, conn: psycopg.Connection[Any], cutoff: datetime, *, limit: int = 100
    ) -> list[tuple[UUID, UUID, int]]:
        rows = conn.execute(
            """
            SELECT id, owner_id, size_bytes
            FROM documents
            WHERE deleted_at IS NOT NULL AND deleted_at <= %s
            ORDER BY deleted_at ASC
            LIMIT %s
            FOR UPDATE SKIP LOCKED
            """,
            (cutoff, limit),
        ).fetchall()
        return [(r[0], r[1], int(r[2])) for r in rows]

    def hard_delete_document(
        self, conn: psycopg.Connection[Any], document_id: UUID
    ) -> None:
        conn.execute("DELETE FROM documents WHERE id = %s", (document_id,))

    def lock_soft_deleted_projects_for_purge(
        self, conn: psycopg.Connection[Any], cutoff: datetime, *, limit: int = 100
    ) -> list[tuple[UUID, UUID]]:
        rows = conn.execute(
            """
            SELECT id, owner_id
            FROM projects
            WHERE deleted_at IS NOT NULL AND deleted_at <= %s
            ORDER BY deleted_at ASC
            LIMIT %s
            FOR UPDATE SKIP LOCKED
            """,
            (cutoff, limit),
        ).fetchall()
        return [(r[0], r[1]) for r in rows]

    def list_project_blob_keys_for_purge(
        self, conn: psycopg.Connection[Any], project_id: UUID
    ) -> tuple[list[str], list[UUID]]:
        doc_rows = conn.execute(
            "SELECT id FROM documents WHERE project_id = %s",
            (project_id,),
        ).fetchall()
        asset_rows = conn.execute(
            "SELECT blob_key FROM assets WHERE project_id = %s",
            (project_id,),
        ).fetchall()
        return [str(r[0]) for r in asset_rows], [r[0] for r in doc_rows]

    def hard_delete_project(
        self, conn: psycopg.Connection[Any], project_id: UUID
    ) -> None:
        conn.execute("DELETE FROM projects WHERE id = %s", (project_id,))

    def lock_expired_source_documents(
        self,
        conn: psycopg.Connection[Any],
        *,
        verified_cutoff: datetime,
        unverified_cutoff: datetime,
        limit: int = 100,
    ) -> list[tuple[UUID, UUID, int]]:
        rows = conn.execute(
            """
            SELECT d.id, d.owner_id, d.size_bytes
            FROM documents d
            JOIN users u ON u.id = d.owner_id
            WHERE d.deleted_at IS NULL
              AND d.status = 'ready'
              AND (
                  (u.email_verified_at IS NOT NULL AND d.last_accessed_at <= %s)
                  OR (u.email_verified_at IS NULL AND d.last_accessed_at <= %s)
              )
            ORDER BY d.last_accessed_at ASC
            LIMIT %s
            FOR UPDATE OF d SKIP LOCKED
            """,
            (verified_cutoff, unverified_cutoff, limit),
        ).fetchall()
        return [(r[0], r[1], int(r[2])) for r in rows]

    def archive_document_source(
        self, conn: psycopg.Connection[Any], document_id: UUID, now: datetime
    ) -> None:
        conn.execute(
            """
            UPDATE documents
            SET status = 'archived',
                source_blob_key = NULL,
                preview_blob_keys = '{}'::jsonb,
                artifact_blob_keys = '{}'::jsonb,
                updated_at = %s
            WHERE id = %s
            """,
            (now, document_id),
        )

    def lock_expired_uploads_for_purge(
        self, conn: psycopg.Connection[Any], cutoff: datetime, *, limit: int = 100
    ) -> list[tuple[UUID, str]]:
        rows = conn.execute(
            """
            SELECT id, blob_key
            FROM uploads
            WHERE status = 'pending' AND expires_at <= %s
            ORDER BY expires_at ASC
            LIMIT %s
            FOR UPDATE SKIP LOCKED
            """,
            (cutoff, limit),
        ).fetchall()
        return [(r[0], str(r[1])) for r in rows]

    def delete_upload_row(self, conn: psycopg.Connection[Any], upload_id: UUID) -> None:
        conn.execute("DELETE FROM uploads WHERE id = %s", (upload_id,))

    def lock_pending_deletion_users(
        self, conn: psycopg.Connection[Any], now: datetime, *, limit: int = 50
    ) -> list[UUID]:
        rows = conn.execute(
            """
            SELECT id
            FROM users
            WHERE status = 'pending_deletion'
              AND deletion_scheduled_for IS NOT NULL
              AND deletion_scheduled_for <= %s
            ORDER BY deletion_scheduled_for ASC
            LIMIT %s
            FOR UPDATE SKIP LOCKED
            """,
            (now, limit),
        ).fetchall()
        return [r[0] for r in rows]

    def anonymize_and_delete_user(
        self, conn: psycopg.Connection[Any], user_id: UUID
    ) -> None:
        # Preserve anonymized audit trail while removing every trace of user_id
        conn.execute(
            """
            UPDATE audit_events
            SET user_id = NULL,
                ip_prefix = NULL,
                meta = '{}'::jsonb
            WHERE user_id = %s
            """,
            (user_id,),
        )
        conn.execute("DELETE FROM users WHERE id = %s", (user_id,))

    def list_all_referenced_blob_keys(self, conn: psycopg.Connection[Any]) -> set[str]:
        keys: set[str] = set()
        doc_rows = conn.execute(
            """
            SELECT source_blob_key, preview_blob_keys, artifact_blob_keys
            FROM documents
            """
        ).fetchall()
        for src_key, prev_map, art_map in doc_rows:
            if src_key:
                keys.add(str(src_key))
            if isinstance(prev_map, dict):
                keys.update(str(v) for v in prev_map.values() if v)
            if isinstance(art_map, dict):
                keys.update(str(v) for v in art_map.values() if v)

        asset_rows = conn.execute("SELECT blob_key FROM assets").fetchall()
        for (blob_key,) in asset_rows:
            if blob_key:
                keys.add(str(blob_key))

        upload_rows = conn.execute(
            "SELECT blob_key FROM uploads WHERE status = 'pending'"
        ).fetchall()
        for (blob_key,) in upload_rows:
            if blob_key:
                keys.add(str(blob_key))

        has_cache = conn.execute(
            "SELECT to_regclass('public.exports_cache') IS NOT NULL"
        ).fetchone()
        if has_cache and has_cache[0]:
            for (blob_key,) in conn.execute(
                "SELECT blob_key FROM exports_cache"
            ).fetchall():
                if blob_key:
                    keys.add(str(blob_key))
            for (blob_key,) in conn.execute(
                "SELECT blob_key FROM exports WHERE blob_key IS NOT NULL"
            ).fetchall():
                if blob_key:
                    keys.add(str(blob_key))
        return keys

    # ---- Export (LCH-03) ----

    def list_projects_for_export(
        self, conn: psycopg.Connection[Any], user_id: UUID
    ) -> list[dict[str, Any]]:
        rows = fetch_all_dicts(
            conn,
            """
            SELECT id, name, created_at, updated_at
            FROM projects
            WHERE owner_id = %s AND deleted_at IS NULL
            ORDER BY created_at ASC
            """,
            (user_id,),
        )
        docs = fetch_all_dicts(
            conn,
            """
            SELECT id, project_id, filename_display, source_format, size_bytes,
                   sha256, status, page_count, created_at, updated_at
            FROM documents
            WHERE owner_id = %s AND deleted_at IS NULL
            ORDER BY created_at ASC
            """,
            (user_id,),
        )
        docs_by_project: dict[UUID, list[dict[str, Any]]] = {}
        for d in docs:
            docs_by_project.setdefault(d["project_id"], []).append(
                {
                    "id": str(d["id"]),
                    "filename_display": d["filename_display"],
                    "source_format": d["source_format"],
                    "size_bytes": int(d["size_bytes"]),
                    "sha256": d["sha256"],
                    "status": d["status"],
                    "page_count": int(d["page_count"]),
                    "created_at": d["created_at"].isoformat(),
                    "updated_at": d["updated_at"].isoformat(),
                }
            )
        return [
            {
                "id": str(p["id"]),
                "name": p["name"],
                "created_at": p["created_at"].isoformat(),
                "updated_at": p["updated_at"].isoformat(),
                "documents": docs_by_project.get(p["id"], []),
            }
            for p in rows
        ]

    def list_assets_for_export(
        self, conn: psycopg.Connection[Any], user_id: UUID
    ) -> list[AssetRow]:
        rows = fetch_all_dicts(
            conn,
            """
            SELECT a.*
            FROM assets a
            JOIN projects p ON p.id = a.project_id
            WHERE a.owner_id = %s AND a.deleted_at IS NULL AND p.deleted_at IS NULL
            ORDER BY a.created_at ASC
            """,
            (user_id,),
        )
        return [_to_asset_row(r) for r in rows]
