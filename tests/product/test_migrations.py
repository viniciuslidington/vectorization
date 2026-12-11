import os
import subprocess
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from logo_vectorization.product.api import create_development_app
from logo_vectorization.product.database.connection import Database
from logo_vectorization.product.migrations import (
    alembic_url,
    head_revision,
    main,
    upgrade,
)

LEGACY_SCHEMA = """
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

EXPECTED_0001_TABLES = {
    "vec_session",
    "vec_workspace",
    "vec_document",
    "vec_artifact",
    "vec_upload",
    "vec_chunk",
    "vec_job",
    "vec_result",
    "alembic_version",
}

EXPECTED_IDENTITY_TABLES = {
    "users",
    "oauth_accounts",
    "auth_sessions",
    "auth_tokens",
    "auth_attempts",
    "audit_events",
    "outbox",
}

EXPECTED_LIBRARY_TABLES = {
    "user_plans",
    "usage_events",
    "usage_counters",
    "projects",
    "uploads",
    "documents",
    "selection_revisions",
    "assets",
}

EXPECTED_PROCESSING_TABLES = {
    "jobs",
    "job_regions",
    "exports",
    "exports_cache",
}

EXPECTED_TABLES = (
    EXPECTED_0001_TABLES
    | EXPECTED_IDENTITY_TABLES
    | EXPECTED_LIBRARY_TABLES
    | EXPECTED_PROCESSING_TABLES
)


def _replace_db_name(url: str, db_name: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(
        (parts.scheme, parts.netloc, f"/{db_name}", parts.query, parts.fragment)
    )


@pytest.fixture
def fresh_db(test_database_url: str) -> Iterator[str]:
    db_name = f"vec_mig_{uuid4().hex}"
    with psycopg.connect(test_database_url, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {db_name}")
    db_url = _replace_db_name(test_database_url, db_name)
    try:
        yield db_url
    finally:
        with psycopg.connect(test_database_url, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE IF EXISTS {db_name} WITH (FORCE)")


def _public_tables(url: str) -> set[str]:
    with psycopg.connect(url) as conn:
        rows = conn.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public'"
        ).fetchall()
    return {row[0] for row in rows}


def _current_revision(url: str) -> str | None:
    with psycopg.connect(url) as conn:
        row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
    return row[0] if row is not None else None


def test_alembic_url_accepts_both_schemes() -> None:
    assert (
        alembic_url("postgres://u:p@h:5432/db?sslmode=require")
        == "postgresql+psycopg://u:p@h:5432/db?sslmode=require"
    )
    assert alembic_url("postgresql://u@h/db") == "postgresql+psycopg://u@h/db"


def test_upgrade_and_database_accept_postgres_scheme(fresh_db: str) -> None:
    postgres_scheme_url = fresh_db.replace("postgresql://", "postgres://", 1)
    assert postgres_scheme_url.startswith("postgres://")
    upgrade(postgres_scheme_url)
    db = Database(postgres_scheme_url)
    try:
        db.require_schema()
        with db.connect() as conn:
            assert conn.execute(
                "SELECT version_num FROM alembic_version"
            ).fetchone() == ("0004",)
    finally:
        db.close()


def test_upgrade_creates_current_tables(fresh_db: str) -> None:
    upgrade(fresh_db)
    assert _public_tables(fresh_db) == EXPECTED_TABLES
    assert _current_revision(fresh_db) == head_revision() == "0004"


def test_upgrade_adopts_database_created_by_legacy_initialize(fresh_db: str) -> None:
    with psycopg.connect(fresh_db) as conn:
        conn.execute(LEGACY_SCHEMA)
    upgrade(fresh_db)
    assert _public_tables(fresh_db) == EXPECTED_TABLES
    assert _current_revision(fresh_db) == "0004"


def test_concurrent_upgrades_both_succeed(fresh_db: str) -> None:
    barrier = Barrier(2)

    def run_upgrade() -> None:
        barrier.wait(timeout=10)
        upgrade(fresh_db)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(run_upgrade), executor.submit(run_upgrade)]
        for future in futures:
            future.result(timeout=30)

    assert _current_revision(fresh_db) == "0004"


def test_concurrent_process_upgrades_serialize_with_advisory_lock(
    fresh_db: str,
) -> None:
    env = {**os.environ, "DATABASE_URL": fresh_db}
    procs = [
        subprocess.Popen(
            [
                sys.executable,
                "-c",
                "import sys; from logo_vectorization.product.migrations import main; sys.exit(main())",
            ],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(2)
    ]
    for proc in procs:
        stdout, stderr = proc.communicate(timeout=30)
        assert proc.returncode == 0, f"stdout={stdout!r} stderr={stderr!r}"
    assert _current_revision(fresh_db) == "0004"


def test_require_schema_rejects_unmigrated_database(fresh_db: str) -> None:
    db = Database(fresh_db)
    try:
        with pytest.raises(RuntimeError, match="Run logo-vectorize-migrate"):
            db.require_schema()
    finally:
        db.close()


def test_api_startup_rejects_unmigrated_database(
    fresh_db: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", fresh_db)
    with pytest.raises(RuntimeError, match="Run logo-vectorize-migrate"):
        with TestClient(create_development_app()):
            pass


def test_downgrade_minus_one_reverts_processing_schema(fresh_db: str) -> None:
    upgrade(fresh_db)
    assert EXPECTED_PROCESSING_TABLES <= _public_tables(fresh_db)
    upgrade(fresh_db, "-1")
    assert _current_revision(fresh_db) == "0003"
    assert _public_tables(fresh_db) == (
        EXPECTED_0001_TABLES | EXPECTED_IDENTITY_TABLES | EXPECTED_LIBRARY_TABLES
    )
    upgrade(fresh_db)
    assert _current_revision(fresh_db) == "0004"
    assert _public_tables(fresh_db) == EXPECTED_TABLES


def test_f2_and_f3_tables_have_zero_bytea_columns(fresh_db: str) -> None:
    upgrade(fresh_db)
    with psycopg.connect(fresh_db) as conn:
        rows = conn.execute(
            """
            SELECT table_name, column_name, data_type
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND table_name = ANY(%s)
              AND data_type = 'bytea'
            """,
            (sorted(EXPECTED_LIBRARY_TABLES | EXPECTED_PROCESSING_TABLES),),
        ).fetchall()
    assert rows == []


def test_downgrade_removes_tables(fresh_db: str) -> None:
    upgrade(fresh_db)
    upgrade(fresh_db, "base")
    assert not any(name.startswith("vec_") for name in _public_tables(fresh_db))
    assert not (EXPECTED_IDENTITY_TABLES & _public_tables(fresh_db))
    assert not (EXPECTED_LIBRARY_TABLES & _public_tables(fresh_db))
    assert not (EXPECTED_PROCESSING_TABLES & _public_tables(fresh_db))


def test_cli_without_database_url_exits_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert main([]) == 2
    assert "DATABASE_URL" in capsys.readouterr().err
