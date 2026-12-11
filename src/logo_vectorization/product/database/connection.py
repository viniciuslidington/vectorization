"""PostgreSQL connections and application schema initialization."""

from contextlib import AbstractContextManager
from typing import Any

import psycopg
from psycopg_pool import ConnectionPool

_SCHEMA = """
CREATE TABLE IF NOT EXISTS vec_session (
    token text PRIMARY KEY, expires timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS vec_workspace (
    token text PRIMARY KEY, id uuid NOT NULL, expires timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS vec_document (
    id uuid PRIMARY KEY, owner text NOT NULL REFERENCES vec_workspace ON DELETE CASCADE,
    document text NOT NULL, detections text NOT NULL, selection text NOT NULL
);
CREATE TABLE IF NOT EXISTS vec_artifact (
    document_id uuid REFERENCES vec_document ON DELETE CASCADE,
    name text, content bytea NOT NULL, PRIMARY KEY(document_id, name)
);
CREATE TABLE IF NOT EXISTS vec_upload (
    id uuid PRIMARY KEY, owner text NOT NULL REFERENCES vec_workspace ON DELETE CASCADE,
    expires timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS vec_chunk (
    upload_id uuid REFERENCES vec_upload ON DELETE CASCADE, part integer,
    content bytea NOT NULL, PRIMARY KEY(upload_id, part)
);
CREATE TABLE IF NOT EXISTS vec_job (
    id uuid PRIMARY KEY, document_id uuid NOT NULL REFERENCES vec_document ON DELETE CASCADE,
    idempotency text NOT NULL, selection text NOT NULL, source_sha256 text NOT NULL,
    total integer NOT NULL, status text NOT NULL DEFAULT 'queued',
    created timestamptz NOT NULL DEFAULT now(), deadline timestamptz,
    UNIQUE(document_id, idempotency)
);
CREATE TABLE IF NOT EXISTS vec_result (
    job_id uuid REFERENCES vec_job ON DELETE CASCADE, position integer,
    region_id uuid NOT NULL, result text NOT NULL, asset bytea, PRIMARY KEY(job_id, position)
)
"""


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

    def initialize(self) -> None:
        with self.connect() as db:
            db.execute("SELECT pg_advisory_xact_lock(438190, 0)")
            db.execute(_SCHEMA)
