"""Contract tests for /v2/auth/*, /v2/me*, outbox emails, and admin CLI (SPEC-13, SPEC-19)."""

from __future__ import annotations

import ast
import json
import re
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4
from zipfile import ZipFile

import psycopg
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from logo_vectorization.product.admin import main as admin_main
from logo_vectorization.product.api import create_app
from logo_vectorization.product.identity.models import User
from logo_vectorization.product.identity.service import require_verified_user
from logo_vectorization.product.migrations import upgrade
from logo_vectorization.product.platform.clock import FrozenClock
from logo_vectorization.product.platform.db import DatabasePool
from logo_vectorization.product.platform.errors import ERROR_CODES_BY_NAME, ERROR_TABLE
from logo_vectorization.product.platform.outbox import (
    CLAIM_TTL,
    OutboxProcessor,
    enqueue_outbox_event,
)
from logo_vectorization.product.settings import ProductSettings
from logo_vectorization.product.worker import create_worker

APP_ORIGIN = "https://vetoriza.app"
API_BASE = "https://api.vetoriza.app"


def _replace_db_name(url: str, db_name: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(
        (parts.scheme, parts.netloc, f"/{db_name}", parts.query, parts.fragment)
    )


@pytest.fixture
def isolated_db(test_database_url: str):
    db_name = f"vec_f1_c_{uuid4().hex[:16]}"
    with psycopg.connect(test_database_url, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {db_name}")
    db_url = _replace_db_name(test_database_url, db_name)
    upgrade(db_url)
    try:
        yield db_url
    finally:
        with psycopg.connect(test_database_url, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE IF EXISTS {db_name} WITH (FORCE)")


def _make_settings(
    db_url: str,
    *,
    mail_dir: Path,
    auth_mode: str = "accounts",
    signup_mode: str = "open",
    invite_codes: str = "",
    block_disposable: bool = True,
) -> ProductSettings:
    return ProductSettings(
        ENV="test",
        DATABASE_URL=db_url,
        AUTH_MODE=auth_mode,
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
        SIGNUP_MODE=signup_mode,
        SIGNUP_INVITE_CODES=invite_codes,
        SIGNUP_BLOCK_DISPOSABLE=block_disposable,
        MAIL_PROVIDER="console",
        MAIL_CONSOLE_DIR=str(mail_dir),
    )


def _extract_token_from_mail_dir(mail_dir: Path, template: str) -> str:
    files = sorted(mail_dir.glob(f"*_{template}_*.json"))
    assert files, f"No email captured for template {template}"
    payload = json.loads(files[-1].read_text(encoding="utf-8"))
    link = payload["data"]["link"]
    match = re.search(r"token=([^&\s]+)", link)
    assert match is not None
    return match.group(1)


def _add_verified_probe_route(app: FastAPI) -> None:
    @app.get("/v2/test/verified-only")
    def verified_only(user: User = Depends(require_verified_user)) -> dict[str, str]:
        return {"user_id": str(user.id)}


def test_v2_openapi_exposes_auth_me_and_error_catalog(
    isolated_db: str, tmp_path: Path
) -> None:
    settings = _make_settings(isolated_db, mail_dir=tmp_path / "mail")
    app = create_app(settings=settings)
    with TestClient(app, base_url=API_BASE) as client:
        resp = client.get("/v2/openapi.json")
        assert resp.status_code == 200
        spec = resp.json()
        paths = spec["paths"]
        for expected in (
            "/v2/auth/session",
            "/v2/auth/register",
            "/v2/auth/login",
            "/v2/auth/refresh",
            "/v2/auth/logout",
            "/v2/auth/logout-all",
            "/v2/auth/sessions",
            "/v2/auth/sessions/{session_id}",
            "/v2/auth/verify-email",
            "/v2/auth/verify-email/resend",
            "/v2/auth/password/forgot",
            "/v2/auth/password/reset",
            "/v2/auth/oauth/google/start",
            "/v2/auth/oauth/google/callback",
            "/v2/me",
            "/v2/me/password",
            "/v2/me/oauth/google",
            "/v2/me/export",
        ):
            assert expected in paths, f"Missing {expected} in /v2/openapi.json"
        codes = {entry["code"] for entry in spec["x-error-codes"]}
        assert {
            "AUTH_REQUIRED",
            "TOKEN_EXPIRED",
            "SESSION_REVOKED",
            "INVALID_CREDENTIALS",
            "EMAIL_TAKEN",
            "EMAIL_NOT_VERIFIED",
            "QUOTA_EXCEEDED",
            "RATE_LIMITED",
            "CSRF_REJECTED",
            "OAUTH_UNAVAILABLE",
            "OAUTH_ERROR",
            "INTERNAL_ERROR",
        } <= codes


def test_local_auth_mode_injects_dev_user(isolated_db: str, tmp_path: Path) -> None:
    settings = _make_settings(
        isolated_db, mail_dir=tmp_path / "mail", auth_mode="local"
    )
    app = create_app(settings=settings)
    with TestClient(app, base_url=API_BASE) as client:
        sess = client.get("/v2/auth/session").json()
        assert sess["authenticated"] is True
        assert sess["user"]["email"] == "dev@localhost"
        assert sess["user"]["email_verified"] is True
        assert sess["csrf_token"]
        me = client.get("/v2/me").json()
        assert me["email"] == "dev@localhost"


def test_register_verify_login_sessions_password_reset_export_and_delete(
    isolated_db: str, tmp_path: Path
) -> None:
    mail_dir = tmp_path / "mail"
    clock = FrozenClock()
    settings = _make_settings(isolated_db, mail_dir=mail_dir)
    app = create_app(settings=settings, clock=clock)
    _add_verified_probe_route(app)
    worker = create_worker(settings, clock=clock)

    try:
        with TestClient(app, base_url=API_BASE) as client:
            origin = {"Origin": APP_ORIGIN}

            # Unauthenticated session
            anon = client.get("/v2/auth/session")
            assert anon.status_code == 200
            assert anon.json() == {
                "authenticated": False,
                "user": None,
                "csrf_token": "",
            }

            # Weak & disposable rejections
            weak = client.post(
                "/v2/auth/register",
                json={"email": "alice@example.com", "password": "short"},
                headers=origin,
            )
            assert weak.status_code == 422
            assert weak.json()["error"]["code"] == "WEAK_PASSWORD"

            common = client.post(
                "/v2/auth/register",
                json={"email": "alice@example.com", "password": "Password123"},
                headers=origin,
            )
            assert common.status_code == 422
            assert common.json()["error"]["code"] == "WEAK_PASSWORD"

            disposable = client.post(
                "/v2/auth/register",
                json={
                    "email": "alice@mailinator.com",
                    "password": "Vetoriza#Strong2026!",
                },
                headers=origin,
            )
            assert disposable.status_code == 422
            assert disposable.json()["error"]["code"] == "DISPOSABLE_EMAIL"

            # Successful registration (logs in immediately with email_verified=False)
            reg = client.post(
                "/v2/auth/register",
                json={
                    "email": "  Alice@Example.COM ",
                    "password": "Vetoriza#Strong2026!",
                    "display_name": "Alice Silva",
                },
                headers=origin,
            )
            assert reg.status_code == 201
            reg_body = reg.json()
            assert reg_body["authenticated"] is True
            assert reg_body["user"]["email"] == "alice@example.com"
            assert reg_body["user"]["email_verified"] is False
            csrf = reg_body["csrf_token"]
            assert csrf

            # Duplicate email (citext case-insensitive)
            dup = client.post(
                "/v2/auth/register",
                json={
                    "email": "alice@example.com",
                    "password": "Another#Strong2026!",
                },
                headers=origin,
            )
            assert dup.status_code == 409
            assert dup.json()["error"]["code"] == "EMAIL_TAKEN"

            # Verified-only route blocks unverified user
            blocked = client.get("/v2/test/verified-only")
            assert blocked.status_code == 403
            assert blocked.json()["error"]["code"] == "EMAIL_NOT_VERIFIED"

            # Flush outbox via worker -> ConsoleMailer writes verification email
            assert worker.outbox.process_batch() >= 1
            verify_token = _extract_token_from_mail_dir(mail_dir, "verify_email")

            # Verify email via POST; single-use
            ver = client.post(
                "/v2/auth/verify-email",
                json={"token": verify_token},
                headers=origin,
            )
            assert ver.status_code == 200
            ver_reuse = client.post(
                "/v2/auth/verify-email",
                json={"token": verify_token},
                headers=origin,
            )
            assert ver_reuse.status_code == 422
            assert ver_reuse.json()["error"]["code"] == "INVALID_TOKEN"

            # Verified route now succeeds immediately
            assert client.get("/v2/test/verified-only").status_code == 200

            # /v2/me GET & PATCH
            me = client.get("/v2/me")
            assert me.status_code == 200
            assert me.json()["email_verified"] is True
            assert me.json()["terms_version"] == "2026-12"
            patched = client.patch(
                "/v2/me",
                json={"display_name": "Alice Atualizada"},
                headers={**origin, "X-CSRF-Token": csrf},
            )
            assert patched.status_code == 200
            assert patched.json()["display_name"] == "Alice Atualizada"

            # Export ZIP & 1/day rate limit
            exp_resp = client.get("/v2/me/export")
            assert exp_resp.status_code == 200
            assert exp_resp.headers["content-type"] == "application/zip"
            with ZipFile(BytesIO(exp_resp.content)) as zf:
                names = set(zf.namelist())
                assert {
                    "manifest.json",
                    "profile.json",
                    "audit_events.json",
                    "projects.json",
                } <= names
                profile = json.loads(zf.read("profile.json"))
                assert profile["email"] == "alice@example.com"
                assert "password_hash" not in profile

            exp_again = client.get("/v2/me/export")
            assert exp_again.status_code == 429
            assert "Retry-After" in exp_again.headers

            # Second device login + session list + password change revokes other device
            with TestClient(app, base_url=API_BASE) as device2:
                login2 = device2.post(
                    "/v2/auth/login",
                    json={
                        "email": "alice@example.com",
                        "password": "Vetoriza#Strong2026!",
                    },
                    headers={**origin, "User-Agent": "DeviceTwo/1.0"},
                )
                assert login2.status_code == 204
                sess2 = device2.get("/v2/auth/session").json()
                csrf2 = sess2["csrf_token"]

                sessions_list = client.get("/v2/auth/sessions").json()["items"]
                assert len(sessions_list) == 2
                assert sum(1 for item in sessions_list if item["current"]) == 1

                # Wrong current password rejected
                bad_pw = client.put(
                    "/v2/me/password",
                    json={
                        "current_password": "wrong-current-password",
                        "new_password": "NewVetoriza#2027!",
                    },
                    headers={**origin, "X-CSRF-Token": csrf},
                )
                assert bad_pw.status_code == 401
                assert bad_pw.json()["error"]["code"] == "INVALID_CREDENTIALS"

                # Change password keeps current session, bumps version, revokes device2
                ok_pw = client.put(
                    "/v2/me/password",
                    json={
                        "current_password": "Vetoriza#Strong2026!",
                        "new_password": "NewVetoriza#2027!",
                    },
                    headers={**origin, "X-CSRF-Token": csrf},
                )
                assert ok_pw.status_code == 204
                assert client.get("/v2/me").status_code == 200
                assert device2.get("/v2/me").status_code == 401
                assert (
                    device2.post("/v2/auth/refresh", headers=origin).status_code == 401
                )

                # Logout & idempotency
                assert (
                    client.post(
                        "/v2/auth/logout", headers={**origin, "X-CSRF-Token": csrf}
                    ).status_code
                    == 204
                )
                assert client.post("/v2/auth/logout", headers=origin).status_code == 204
                assert client.get("/v2/me").status_code == 401

                # Forgot + reset password creates fresh session
                assert (
                    client.post(
                        "/v2/auth/password/forgot",
                        json={"email": "alice@example.com"},
                        headers=origin,
                    ).status_code
                    == 202
                )
                assert (
                    client.post(
                        "/v2/auth/password/forgot",
                        json={"email": "nobody@example.com"},
                        headers=origin,
                    ).status_code
                    == 202
                )
                assert worker.outbox.process_batch() >= 1
                reset_token = _extract_token_from_mail_dir(mail_dir, "reset_password")

                reset_resp = client.post(
                    "/v2/auth/password/reset",
                    json={"token": reset_token, "password": "ResetVetoriza#2028!"},
                    headers=origin,
                )
                assert reset_resp.status_code == 204
                new_csrf = client.get("/v2/auth/session").json()["csrf_token"]
                assert client.get("/v2/me").status_code == 200

                # logout-all revokes all sessions
                assert (
                    client.post(
                        "/v2/auth/logout-all",
                        headers={**origin, "X-CSRF-Token": new_csrf},
                    ).status_code
                    == 204
                )
                assert client.get("/v2/me").status_code == 401

                # Login again and delete account (pending_deletion)
                assert (
                    client.post(
                        "/v2/auth/login",
                        json={
                            "email": "alice@example.com",
                            "password": "ResetVetoriza#2028!",
                        },
                        headers=origin,
                    ).status_code
                    == 204
                )
                del_csrf = client.get("/v2/auth/session").json()["csrf_token"]
                bad_del = client.request(
                    "DELETE",
                    "/v2/me",
                    json={"password": "wrong-password-123"},
                    headers={**origin, "X-CSRF-Token": del_csrf},
                )
                assert bad_del.status_code == 401

                ok_del = client.request(
                    "DELETE",
                    "/v2/me",
                    json={"password": "ResetVetoriza#2028!"},
                    headers={**origin, "X-CSRF-Token": del_csrf},
                )
                assert ok_del.status_code == 204
                assert client.get("/v2/me").status_code == 401
                assert (
                    client.post(
                        "/v2/auth/login",
                        json={
                            "email": "alice@example.com",
                            "password": "ResetVetoriza#2028!",
                        },
                        headers=origin,
                    ).status_code
                    == 401
                )
                assert csrf2  # unused linter guard
    finally:
        worker.close()


def test_signup_modes_resend_cap_and_admin_disable_user(
    isolated_db: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mail_dir = tmp_path / "mail"
    closed_app = create_app(
        settings=_make_settings(isolated_db, mail_dir=mail_dir, signup_mode="closed")
    )
    with TestClient(closed_app, base_url=API_BASE) as client:
        resp = client.post(
            "/v2/auth/register",
            json={"email": "bob@example.com", "password": "StrongPassword#2026"},
            headers={"Origin": APP_ORIGIN},
        )
        assert resp.status_code == 403
        assert resp.json()["error"]["code"] == "SIGNUP_CLOSED"

    invite_settings = _make_settings(
        isolated_db,
        mail_dir=mail_dir,
        signup_mode="invite",
        invite_codes="BETA-2026",
    )
    invite_app = create_app(settings=invite_settings)
    worker = create_worker(invite_settings)
    try:
        with TestClient(invite_app, base_url=API_BASE) as client:
            origin = {"Origin": APP_ORIGIN}
            no_invite = client.post(
                "/v2/auth/register",
                json={"email": "bob@example.com", "password": "StrongPassword#2026"},
                headers=origin,
            )
            assert no_invite.status_code == 403
            assert no_invite.json()["error"]["code"] == "INVITE_REQUIRED"

            ok = client.post(
                "/v2/auth/register",
                json={
                    "email": "bob@example.com",
                    "password": "StrongPassword#2026",
                    "invite_code": "BETA-2026",
                },
                headers=origin,
            )
            assert ok.status_code == 201
            csrf = ok.json()["csrf_token"]

            # Resend capped at 3/hour; 4th returns silent 202 without queueing mail
            assert worker.outbox.process_batch() == 1
            for _ in range(4):
                r = client.post(
                    "/v2/auth/verify-email/resend",
                    headers={**origin, "X-CSRF-Token": csrf},
                )
                assert r.status_code == 202
            assert worker.outbox.process_batch() == 3
            assert worker.outbox.process_batch() == 0

            # Admin CLI disables user and revokes sessions
            monkeypatch.setenv("DATABASE_URL", isolated_db)
            assert admin_main(["disable-user", "bob@example.com"]) == 0
            assert admin_main(["disable-user", "missing@example.com"]) == 1

            # Immediate refresh fails; login returns 401
            assert client.post("/v2/auth/refresh", headers=origin).status_code == 401
            assert (
                client.post(
                    "/v2/auth/login",
                    json={
                        "email": "bob@example.com",
                        "password": "StrongPassword#2026",
                    },
                    headers=origin,
                ).status_code
                == 401
            )
    finally:
        worker.close()


def test_outbox_events_survive_a_stopped_worker(isolated_db: str) -> None:
    class WorkerStopped(BaseException):
        pass

    clock = FrozenClock()
    db = DatabasePool(isolated_db, min_size=1, max_size=2)
    delivered: list[str] = []

    def handler(payload: dict[str, object]) -> None:
        name = str(payload["name"])
        if name == "deadly":
            raise WorkerStopped
        if name.startswith("slow"):
            clock.advance(CLAIM_TTL.total_seconds() * 0.6)
        if name == "slow 2":
            # Only the waiting event outlived its claim; another worker sends it
            assert start_worker().process_batch() == 1
        delivered.append(name)

    def start_worker() -> OutboxProcessor:
        processor = OutboxProcessor(db, clock=clock)
        processor.register("test", handler)
        return processor

    def enqueue(*names: str) -> None:
        for name in names:
            with db.transaction() as conn:
                enqueue_outbox_event(
                    conn, topic="test", payload={"name": name}, clock=clock
                )
            clock.advance(0.001)

    def rows() -> list[tuple[str, int]]:
        with db.connect() as conn:
            return conn.execute(
                "SELECT status, attempts FROM outbox ORDER BY created_at"
            ).fetchall()

    try:
        enqueue("deadly", "second")
        with pytest.raises(WorkerStopped):
            start_worker().process_batch()
        assert rows() == [("processing", 1), ("processing", 0)]

        # A restarted worker leaves a recent claim alone: its owner may be alive
        assert start_worker().process_batch() == 0

        # Expired claims are retried until the event that kills workers runs out
        for attempt in range(2, 6):
            clock.advance(CLAIM_TTL.total_seconds())
            with pytest.raises(WorkerStopped):
                start_worker().process_batch()
            assert rows()[0] == ("processing", attempt)
        clock.advance(CLAIM_TTL.total_seconds())
        assert start_worker().process_batch() == 1
        assert rows() == [("failed", 5), ("sent", 1)]
        assert delivered == ["second"]

        delivered.clear()
        enqueue("slow 1", "slow 2", "waiting")
        assert start_worker().process_batch() == 2
        assert delivered == ["slow 1", "waiting", "slow 2"]
    finally:
        db.close()


def test_register_terms_accepted_and_version_contract(
    isolated_db: str, tmp_path: Path
) -> None:
    clock = FrozenClock()
    settings = _make_settings(isolated_db, mail_dir=tmp_path / "mail")
    app = create_app(settings=settings, clock=clock)
    with TestClient(app, base_url=API_BASE) as client:
        origin = {"Origin": APP_ORIGIN}

        rejected = client.post(
            "/v2/auth/register",
            json={
                "email": "carol@example.com",
                "password": "Vetoriza#Strong2026!",
                "terms_accepted": False,
            },
            headers=origin,
        )
        assert rejected.status_code == 422
        assert rejected.json()["error"]["code"] == "INVALID_REQUEST"

        accepted = client.post(
            "/v2/auth/register",
            json={
                "email": "carol@example.com",
                "password": "Vetoriza#Strong2026!",
                "display_name": "Carol",
                "terms_accepted": True,
                "terms_version": "2026-12-v2",
            },
            headers=origin,
        )
        assert accepted.status_code == 201
        assert accepted.json()["authenticated"] is True

        me = client.get("/v2/me")
        assert me.status_code == 200
        assert me.json()["terms_version"] == "2026-12-v2"
        assert me.json()["accepted_at"] is not None


def test_identity_app_error_codes_are_all_documented_in_error_table() -> None:
    identity_dir = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "logo_vectorization"
        / "product"
        / "identity"
    )
    raised_codes: set[str] = set()
    for py_file in sorted(identity_dir.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func_name = (
                node.func.id
                if isinstance(node.func, ast.Name)
                else node.func.attr
                if isinstance(node.func, ast.Attribute)
                else None
            )
            if func_name != "AppError":
                continue
            code_node = node.args[1] if len(node.args) >= 2 else None
            if code_node is None:
                for kw in node.keywords:
                    if kw.arg == "code":
                        code_node = kw.value
                        break
            assert isinstance(code_node, ast.Constant) and isinstance(
                code_node.value, str
            ), f"Non-literal AppError code in {py_file}:{node.lineno}"
            raised_codes.add(code_node.value)

    assert raised_codes, "Expected AppError calls in product/identity"
    assert "OAUTH_UNAVAILABLE" in raised_codes
    assert "OAUTH_ERROR" in raised_codes
    documented_codes = {spec.code for spec in ERROR_TABLE}
    missing = raised_codes - documented_codes
    assert not missing, f"Undocumented AppError codes in ERROR_TABLE: {sorted(missing)}"
    assert set(ERROR_CODES_BY_NAME) == documented_codes
