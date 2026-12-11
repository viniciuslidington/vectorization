from uuid import uuid4

import psycopg
import pytest

from logo_vectorization.product.database.connection import Database


def test_connections_are_reused(test_database_url: str) -> None:
    db = Database(test_database_url, min_size=1, max_size=1)
    try:
        with db.connect() as c:
            first = c.info.backend_pid
        with db.connect() as c:
            assert c.info.backend_pid == first
    finally:
        db.close()


def test_exception_rolls_back(test_database_url: str) -> None:
    table = f"t_{uuid4().hex}"
    db = Database(test_database_url, min_size=1, max_size=1)
    try:
        with db.connect() as c:
            c.execute(f"CREATE TABLE {table} (id integer)")
        with pytest.raises(RuntimeError, match="boom"):
            with db.connect() as c:
                c.execute(f"INSERT INTO {table} VALUES (1)")
                raise RuntimeError("boom")
        with db.connect() as c:
            row = c.execute(f"SELECT count(*) FROM {table}").fetchone()
            assert row == (0,)
    finally:
        with db.connect() as c:
            c.execute(f"DROP TABLE IF EXISTS {table}")
        db.close()


def test_recovers_after_server_terminates_connection(test_database_url: str) -> None:
    db = Database(test_database_url, min_size=1, max_size=1)
    try:
        with db.connect() as c:
            pid = c.info.backend_pid
        with psycopg.connect(test_database_url, autocommit=True) as admin:
            admin.execute("SELECT pg_terminate_backend(%s)", (pid,))
        with db.connect() as c:
            assert c.execute("SELECT 1").fetchone() == (1,)
    finally:
        db.close()


def test_close_is_idempotent(test_database_url: str) -> None:
    db = Database(test_database_url)
    db.close()
    db.close()
