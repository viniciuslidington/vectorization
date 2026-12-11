"""Tests for ENV=prod validations, /healthz, /readyz, 500 request_id, and zero-PII JSON logs."""

from __future__ import annotations

import base64
import json
import logging
import os
from io import StringIO
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from logo_vectorization.product.api import create_app
from logo_vectorization.product.migrations import upgrade
from logo_vectorization.product.platform.observability import (
    PRODUCT_LOGGER_NAME,
    JsonLogFormatter,
)
from logo_vectorization.product.settings import ProductSettings

APP_ORIGIN = "https://vetoriza.app"
API_BASE = "https://api.vetoriza.app"


def _replace_db_name(url: str, db_name: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(
        (parts.scheme, parts.netloc, f"/{db_name}", parts.query, parts.fragment)
    )


def _valid_prod_kwargs(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "ENV": "prod",
        "DATABASE_URL": "postgresql://u:p@db.example:5432/app",
        "AUTH_MODE": "accounts",
        "STORAGE_BACKEND": "s3",
        "APP_ORIGINS": "https://vetoriza.app",
        "AUTH_JWT_KEYS": json.dumps(
            [{"kid": "2026-12", "secret": "jwt-prod-secret-key-at-least-32-bytes"}]
        ),
        "AUTH_TOKEN_PEPPER": base64.b64encode(b"p" * 32).decode("ascii"),
        "AUTH_CSRF_KEY": base64.b64encode(b"c" * 32).decode("ascii"),
        "AUTH_COOKIE_KEY": base64.b64encode(b"k" * 32).decode("ascii"),
        "OBSERVABILITY_HMAC_KEY": base64.b64encode(b"o" * 32).decode("ascii"),
    }
    base.update(overrides)
    return base


def test_prod_startup_validations_reject_unsafe_settings() -> None:
    # Valid prod config succeeds
    valid = ProductSettings(**_valid_prod_kwargs())  # type: ignore[arg-type]
    assert valid.env == "prod"

    # Rejects AUTH_MODE=local
    with pytest.raises(ValidationError, match="AUTH_MODE=local"):
        ProductSettings(**_valid_prod_kwargs(AUTH_MODE="local"))  # type: ignore[arg-type]

    # Rejects STORAGE_BACKEND=memory
    with pytest.raises(ValidationError, match="STORAGE_BACKEND=memory"):
        ProductSettings(**_valid_prod_kwargs(STORAGE_BACKEND="memory"))  # type: ignore[arg-type]

    # Rejects http:// origin and wildcard
    with pytest.raises(ValidationError, match="https://"):
        ProductSettings(**_valid_prod_kwargs(APP_ORIGINS="http://vetoriza.app"))  # type: ignore[arg-type]
    with pytest.raises(ValidationError, match="wildcard"):
        ProductSettings(**_valid_prod_kwargs(APP_ORIGINS="https://*.vetoriza.app"))  # type: ignore[arg-type]

    # Rejects short secrets (< 32 bytes), including 31-byte base64 and 16-byte hex
    with pytest.raises(ValidationError, match="32 bytes"):
        ProductSettings(
            **_valid_prod_kwargs(  # type: ignore[arg-type]
                AUTH_JWT_KEYS=json.dumps([{"kid": "k1", "secret": "too-short"}])
            )
        )
    with pytest.raises(ValidationError, match="32 bytes"):
        ProductSettings(
            **_valid_prod_kwargs(  # type: ignore[arg-type]
                AUTH_TOKEN_PEPPER=base64.b64encode(os.urandom(31)).decode("ascii")
            )
        )
    with pytest.raises(ValidationError, match="32 bytes"):
        ProductSettings(
            **_valid_prod_kwargs(  # type: ignore[arg-type]
                AUTH_CSRF_KEY=os.urandom(16).hex()
            )
        )
    with pytest.raises(ValidationError, match="32 bytes"):
        ProductSettings(
            **_valid_prod_kwargs(  # type: ignore[arg-type]
                AUTH_COOKIE_KEY="short-cookie-key"
            )
        )

    # Rejects duplicate secrets across pepper/csrf/cookie
    same_secret = base64.b64encode(b"x" * 32).decode("ascii")
    with pytest.raises(ValidationError, match="distinct"):
        ProductSettings(
            **_valid_prod_kwargs(  # type: ignore[arg-type]
                AUTH_TOKEN_PEPPER=same_secret,
                AUTH_CSRF_KEY=same_secret,
            )
        )


def test_healthz_and_readyz_reflect_database_and_migration_state(
    test_database_url: str,
) -> None:
    db_name = f"vec_f1_h_{uuid4().hex[:16]}"
    with psycopg.connect(test_database_url, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {db_name}")
    db_url = _replace_db_name(test_database_url, db_name)

    try:
        unmigrated_settings = ProductSettings(
            ENV="test",
            DATABASE_URL=db_url,
            AUTH_MODE="accounts",
            APP_ORIGINS=APP_ORIGIN,
        )
        # Unmigrated database -> startup rejects, and non-lifespan /readyz returns 503
        with pytest.raises(RuntimeError, match="Run logo-vectorize-migrate"):
            with TestClient(
                create_app(settings=unmigrated_settings), base_url=API_BASE
            ):
                pass

        unmigrated_client = TestClient(
            create_app(settings=unmigrated_settings), base_url=API_BASE
        )
        assert unmigrated_client.get("/healthz").json() == {"status": "ok"}
        r_unmig = unmigrated_client.get("/readyz")
        assert r_unmig.status_code == 503
        assert r_unmig.json()["checks"]["migrations"] == "error"
        unmigrated_client.app.state.db_pool.close()  # type: ignore[attr-defined]

        # Migrated database -> /readyz 200
        upgrade(db_url)
        app_ready = create_app(settings=unmigrated_settings)
        with TestClient(app_ready, base_url=API_BASE) as client:
            assert client.get("/healthz").json() == {"status": "ok"}
            r_ready = client.get("/readyz")
            assert r_ready.status_code == 200
            assert r_ready.json() == {
                "status": "ready",
                "checks": {
                    "database": "ok",
                    "migrations": "ok",
                    "storage": "memory",
                },
            }
    finally:
        with psycopg.connect(test_database_url, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE IF EXISTS {db_name} WITH (FORCE)")


def test_unhandled_v2_exception_returns_500_internal_error_with_request_id(
    test_database_url: str,
) -> None:
    db_name = f"vec_f1_e_{uuid4().hex[:16]}"
    with psycopg.connect(test_database_url, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {db_name}")
    db_url = _replace_db_name(test_database_url, db_name)
    upgrade(db_url)

    try:
        settings = ProductSettings(
            ENV="test",
            DATABASE_URL=db_url,
            AUTH_MODE="accounts",
            APP_ORIGINS=APP_ORIGIN,
        )
        app = create_app(settings=settings)

        @app.get("/v2/test/boom")
        def boom() -> dict[str, str]:
            raise RuntimeError("secret-db-password-or-alice@example.com")

        with TestClient(
            app, base_url=API_BASE, raise_server_exceptions=False
        ) as client:
            resp = client.get(
                "/v2/test/boom", headers={"X-Request-ID": "req-abc-12345"}
            )
            assert resp.status_code == 500
            assert resp.headers["X-Request-ID"] == "req-abc-12345"
            body = resp.json()["error"]
            assert body["code"] == "INTERNAL_ERROR"
            assert body["request_id"] == "req-abc-12345"
            assert "alice@example.com" not in resp.text
            assert "RuntimeError" not in resp.text
    finally:
        with psycopg.connect(test_database_url, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE IF EXISTS {db_name} WITH (FORCE)")


def test_structured_json_logs_pseudonymize_user_id_and_contain_zero_pii(
    test_database_url: str,
) -> None:
    db_name = f"vec_f1_l_{uuid4().hex[:16]}"
    with psycopg.connect(test_database_url, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {db_name}")
    db_url = _replace_db_name(test_database_url, db_name)
    upgrade(db_url)

    secret_email = "pii.test.user@example.com"
    secret_password = "SuperSecret#Password2026"
    secret_filename = "confidential-brand-logo.pdf"

    stream = StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonLogFormatter())
    logger = logging.getLogger(PRODUCT_LOGGER_NAME)
    old_handlers = list(logger.handlers)
    old_level = logger.level
    logger.handlers = [handler]
    logger.setLevel(logging.INFO)

    try:
        settings = ProductSettings(
            ENV="test",
            DATABASE_URL=db_url,
            AUTH_MODE="accounts",
            APP_ORIGINS=APP_ORIGIN,
            OBSERVABILITY_HMAC_KEY="observability-hmac-test-secret-32b",
        )
        app = create_app(settings=settings)
        with TestClient(app, base_url=API_BASE) as client:
            reg = client.post(
                "/v2/auth/register",
                json={
                    "email": secret_email,
                    "password": secret_password,
                    "display_name": "PII User",
                },
                headers={"Origin": APP_ORIGIN},
            )
            assert reg.status_code == 201
            raw_user_id = reg.json()["user"]["id"]
            csrf = reg.json()["csrf_token"]
            access_cookie = client.cookies.get("__Host-vz_at")
            refresh_cookie = client.cookies.get("__Secure-vz_rt")
            assert access_cookie and refresh_cookie

            assert client.get("/v2/me").status_code == 200
            assert (
                client.post(
                    "/v2/auth/refresh",
                    headers={"Origin": APP_ORIGIN},
                ).status_code
                == 204
            )
            assert (
                client.post(
                    "/v2/auth/logout",
                    headers={"Origin": APP_ORIGIN, "X-CSRF-Token": csrf},
                ).status_code
                == 204
            )

        # Also log an explicit structured event containing forbidden keys to confirm scrubbing
        from logo_vectorization.product.platform.observability import log_structured

        log_structured(
            logger,
            logging.INFO,
            "test.scrub_probe",
            email=secret_email,
            filename=secret_filename,
            token=access_cookie,
            authorization=f"Bearer {access_cookie}",
            job_id="job-123",
        )

        lines = [line for line in stream.getvalue().splitlines() if line.strip()]
        assert len(lines) >= 4
        records = [json.loads(line) for line in lines]

        http_records = [rec for rec in records if rec.get("event") == "http.request"]
        assert http_records
        assert all(rec.get("request_id") for rec in http_records)
        assert any(
            isinstance(rec.get("user_id"), str) and rec["user_id"].startswith("u_")
            for rec in http_records
        )

        raw_logs = stream.getvalue()
        assert secret_email not in raw_logs
        assert secret_password not in raw_logs
        assert secret_filename not in raw_logs
        assert raw_user_id not in raw_logs
        assert access_cookie not in raw_logs
        assert refresh_cookie not in raw_logs
        assert csrf not in raw_logs
    finally:
        logger.handlers = old_handlers
        logger.setLevel(old_level)
        with psycopg.connect(test_database_url, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE IF EXISTS {db_name} WITH (FORCE)")
