"""Tests for Entitlements, usage metering, 402 QUOTA_EXCEEDED, /v2/me/usage, and upload rate limit."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from logo_vectorization.product.api import create_app
from logo_vectorization.product.entitlements import Action, Limits, StaticEntitlements
from logo_vectorization.product.identity.models import User
from logo_vectorization.product.migrations import upgrade
from logo_vectorization.product.platform.clock import FrozenClock
from logo_vectorization.product.platform.db import DatabasePool
from logo_vectorization.product.platform.errors import AppError
from logo_vectorization.product.platform.ratelimit import PostgresRateLimiter
from logo_vectorization.product.settings import ProductSettings

APP_ORIGIN = "https://vetoriza.app"
API_BASE = "https://api.vetoriza.app"


def _replace_db_name(url: str, db_name: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(
        (parts.scheme, parts.netloc, f"/{db_name}", parts.query, parts.fragment)
    )


@pytest.fixture
def isolated_db(test_database_url: str):
    db_name = f"vec_f2_ent_{uuid4().hex[:14]}"
    with psycopg.connect(test_database_url, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {db_name}")
    db_url = _replace_db_name(test_database_url, db_name)
    upgrade(db_url)
    try:
        yield db_url
    finally:
        with psycopg.connect(test_database_url, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE IF EXISTS {db_name} WITH (FORCE)")


def _make_settings(db_url: str, mail_dir: Path) -> ProductSettings:
    return ProductSettings(
        ENV="test",
        DATABASE_URL=db_url,
        AUTH_MODE="accounts",
        AUTH_ISSUER=API_BASE,
        AUTH_JWT_KEYS=json.dumps(
            [{"kid": "2026-12", "secret": "jwt-key-2026-12-secret-32-bytes!!"}]
        ),
        AUTH_TOKEN_PEPPER="pepper-secret-at-least-32-bytes-01",
        AUTH_CSRF_KEY="csrf-hmac-secret-at-least-32-bytes",
        AUTH_COOKIE_KEY="cookie-aesgcm-secret-at-least-32-b",
        OBSERVABILITY_HMAC_KEY="obs-hmac-secret-at-least-32-bytes1",
        APP_ORIGINS=APP_ORIGIN,
        FRONTEND_BASE_URL=APP_ORIGIN,
        MAIL_PROVIDER="console",
        MAIL_CONSOLE_DIR=str(mail_dir),
    )


def _register_user(client: TestClient, email: str) -> tuple[str, str]:
    resp = client.post(
        "/v2/auth/register",
        json={
            "email": email,
            "password": "StrongPassword#2026",
            "display_name": "Entitlements User",
        },
        headers={"Origin": APP_ORIGIN},
    )
    assert resp.status_code == 201
    return resp.json()["user"]["id"], resp.json()["csrf_token"]


def test_quota_402_region_limit_and_transactional_usage(
    isolated_db: str, tmp_path: Path
) -> None:
    clock = FrozenClock(datetime(2026, 12, 11, 14, 0, 0, tzinfo=UTC))
    pool = DatabasePool(isolated_db, min_size=1, max_size=4)
    try:
        app = create_app(settings=_make_settings(isolated_db, tmp_path), clock=clock)
        with TestClient(app, base_url=API_BASE) as client:
            uid_str, _ = _register_user(client, "quota@example.com")
            user = User(
                id=uuid4() if not uid_str else __import__("uuid").UUID(uid_str),
                email_verified=False,
                token_version=0,
            )

            ent = StaticEntitlements(
                db=pool,
                rate_limiter=PostgresRateLimiter(pool, clock),
                clock=clock,
            )
            assert ent.plan_for(user.id) == "free"
            assert ent.limits_for(user.id) == Limits()

            # Rollback safety: rolled-back transaction must NOT leave usage_events or usage_counters
            with pytest.raises(RuntimeError, match="boom"):
                with pool.transaction() as conn:
                    ent.record_usage(
                        conn,
                        user_id=user.id,
                        kind="region_processed",
                        quantity=5,
                    )
                    raise RuntimeError("boom")
            assert ent.get_usage_summary(user.id).regions_used == 0

            # Process 50 regions -> all 50 allowed
            for _ in range(50):
                ent.consume_region_quota(user, quantity=1)
            assert ent.get_usage_summary(user.id).regions_used == 50

            # 51st region -> 402 QUOTA_EXCEEDED with {limit, used, resets_at}
            with pytest.raises(AppError) as exc_info:
                ent.consume_region_quota(user, quantity=1)
            err = exc_info.value
            assert err.status == 402
            assert err.code == "QUOTA_EXCEEDED"
            assert err.details["limit"] == 50
            assert err.details["used"] == 50
            assert err.details["resets_at"] == "2027-01-01T00:00:00+00:00"

            # Unverified user export check raises 403 EMAIL_NOT_VERIFIED
            with pytest.raises(AppError) as exp_err:
                ent.check(user, Action.EXPORT)
            assert exp_err.value.status == 403
            assert exp_err.value.code == "EMAIL_NOT_VERIFIED"

            # Storage quota exceeded check raises 402 QUOTA_EXCEEDED
            with pytest.raises(AppError) as sto_err:
                ent.check(user, Action.STORAGE, quantity=Limits().storage_bytes + 1)
            assert sto_err.value.status == 402
            assert sto_err.value.code == "QUOTA_EXCEEDED"
            assert sto_err.value.details["limit"] == Limits().storage_bytes
            assert sto_err.value.details["used"] == 0
            assert "resets_at" in sto_err.value.details

            # GET /v2/me/usage reflects recorded usage and limits
            usage_resp = client.get("/v2/me/usage")
            assert usage_resp.status_code == 200
            usage = usage_resp.json()
            assert usage == {
                "plan": "free",
                "period": "202612",
                "resets_at": "2027-01-01T00:00:00Z",
                "regions_used": 50,
                "regions_limit": 50,
                "storage_bytes_used": 0,
                "storage_bytes_limit": 200 * 1024 * 1024,
                "max_file_bytes": 25 * 1024 * 1024,
                "max_pages": 20,
                "max_print_dpi": 300,
                "print_exports_require_verified_email": True,
                "uploads_per_hour": 10,
                "source_retention_days": 30,
            }

            # Advancing clock to next month resets monthly counter
            clock.set(datetime(2027, 1, 1, 0, 0, 1, tzinfo=UTC))
            ent.consume_region_quota(user, quantity=1)
            assert ent.get_usage_summary(user.id).regions_used == 1
    finally:
        pool.close()


def test_upload_rate_limit_10_per_hour_on_free_plan(
    isolated_db: str, tmp_path: Path
) -> None:
    clock = FrozenClock(datetime(2026, 12, 11, 14, 0, 0, tzinfo=UTC))
    app = create_app(settings=_make_settings(isolated_db, tmp_path), clock=clock)
    with TestClient(app, base_url=API_BASE) as client:
        _, csrf = _register_user(client, "ratelimit@example.com")
        proj = client.post(
            "/v2/projects",
            json={"name": "Rate Limit Project"},
            headers={"Origin": APP_ORIGIN, "X-CSRF-Token": csrf},
        )
        assert proj.status_code == 201
        project_id = proj.json()["id"]

        for idx in range(10):
            r = client.post(
                "/v2/uploads",
                json={
                    "project_id": project_id,
                    "size": 1024,
                    "sha256": f"{idx:064x}",
                    "filename": f"file-{idx}.pdf",
                },
                headers={"Origin": APP_ORIGIN, "X-CSRF-Token": csrf},
            )
            assert r.status_code == 201, r.text

        # 11th upload within 1h -> 429 RATE_LIMITED with Retry-After
        r11 = client.post(
            "/v2/uploads",
            json={
                "project_id": project_id,
                "size": 1024,
                "sha256": "a" * 64,
                "filename": "file-11.pdf",
            },
            headers={"Origin": APP_ORIGIN, "X-CSRF-Token": csrf},
        )
        assert r11.status_code == 429
        assert r11.json()["error"]["code"] == "RATE_LIMITED"
        assert int(r11.headers["Retry-After"]) > 0

        # Advancing clock > 1 hour allows uploads again (refresh expired 15m JWT first)
        clock.advance(3601)
        assert (
            client.post("/v2/auth/refresh", headers={"Origin": APP_ORIGIN}).status_code
            == 204
        )
        r_after = client.post(
            "/v2/uploads",
            json={
                "project_id": project_id,
                "size": 1024,
                "sha256": "b" * 64,
                "filename": "file-12.pdf",
            },
            headers={"Origin": APP_ORIGIN, "X-CSRF-Token": csrf},
        )
        assert r_after.status_code == 201
