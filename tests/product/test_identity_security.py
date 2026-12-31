"""Security acceptance tests for SPEC-13 §6 (JWT, cookies, CSRF/CORS, OIDC, rate limits, isolation)."""

from __future__ import annotations

import base64
import hashlib
import json
import statistics
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit, urlunsplit
from uuid import UUID, uuid4

import httpx
import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from logo_vectorization.product.api import create_app
from logo_vectorization.product.identity.google import GoogleOidcClient
from logo_vectorization.product.identity.tokens import AccessTokenCodec, SigningKey
from logo_vectorization.product.migrations import upgrade
from logo_vectorization.product.platform.clock import FrozenClock
from logo_vectorization.product.settings import ProductSettings

APP_ORIGIN = "https://vetoriza.app"
API_BASE = "https://api.vetoriza.app"
GOOGLE_CLIENT_ID = "google-client-id.apps.googleusercontent.com"
GOOGLE_CLIENT_SECRET = "google-client-secret-value"


def _replace_db_name(url: str, db_name: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(
        (parts.scheme, parts.netloc, f"/{db_name}", parts.query, parts.fragment)
    )


@pytest.fixture
def isolated_db(test_database_url: str):
    db_name = f"vec_f1_s_{uuid4().hex[:16]}"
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
    env: str = "test",
    jwt_keys: list[dict[str, str]] | None = None,
    preview_regex: str | None = None,
) -> ProductSettings:
    keys = jwt_keys or [
        {"kid": "k2", "secret": "jwt-key-k2-secret-at-least-32-bytes!"},
        {"kid": "k1", "secret": "jwt-key-k1-secret-at-least-32-bytes!"},
    ]
    return ProductSettings(
        ENV=env,
        DATABASE_URL=db_url,
        AUTH_MODE="accounts",
        AUTH_ISSUER=API_BASE,
        AUTH_JWT_KEYS=json.dumps(keys),
        AUTH_TOKEN_PEPPER="pepper-secret-at-least-32-bytes-01",
        AUTH_CSRF_KEY="csrf-hmac-secret-at-least-32-bytes",
        AUTH_COOKIE_KEY="cookie-aesgcm-secret-at-least-32-b",
        OBSERVABILITY_HMAC_KEY="obs-hmac-secret-at-least-32-bytes1",
        APP_ORIGINS=APP_ORIGIN,
        APP_ORIGIN_REGEX=preview_regex,
        FRONTEND_BASE_URL=APP_ORIGIN,
        GOOGLE_CLIENT_ID=GOOGLE_CLIENT_ID,
        GOOGLE_CLIENT_SECRET=GOOGLE_CLIENT_SECRET,
        MAIL_PROVIDER="console",
    )


@dataclass
class FakeGoogleBehavior:
    subject: str = "google-sub-1"
    email: str = "google.user@example.com"
    email_verified: bool = True
    name: str = "Google User"
    nonce_override: str | None = None
    last_nonce: str = ""
    last_code_challenge: str = ""
    codes: dict[str, tuple[str, str]] = field(default_factory=dict)


class FakeGoogleTransport(httpx.BaseTransport):
    """Simulates Google's OIDC discovery, JWKS, and token endpoint with RSA signing."""

    def __init__(self, behavior: FakeGoogleBehavior, clock: FrozenClock) -> None:
        self.behavior = behavior
        self.clock = clock
        self._private_key = rsa.generate_private_key(
            public_exponent=65537, key_size=2048
        )
        self._kid = "fake-google-rs256-1"
        pub_jwk = json.loads(
            jwt.algorithms.RSAAlgorithm.to_jwk(self._private_key.public_key())
        )
        pub_jwk["kid"] = self._kid
        pub_jwk["use"] = "sig"
        pub_jwk["alg"] = "RS256"
        self._jwks = {"keys": [pub_jwk]}

    def issue_code_for_auth_url(self, auth_url: str) -> tuple[str, str]:
        qs = parse_qs(urlsplit(auth_url).query)
        state = qs["state"][0]
        nonce = qs["nonce"][0]
        challenge = qs["code_challenge"][0]
        code = f"auth-code-{uuid4().hex}"
        self.behavior.codes[code] = (nonce, challenge)
        return code, state

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/.well-known/openid-configuration":
            return httpx.Response(
                200,
                json={
                    "issuer": "https://accounts.google.com",
                    "authorization_endpoint": "https://accounts.google.test/o/oauth2/v2/auth",
                    "token_endpoint": "https://oauth2.google.test/token",
                    "jwks_uri": "https://www.google.test/oauth2/v3/certs",
                },
            )
        if request.url.path == "/oauth2/v3/certs":
            return httpx.Response(200, json=self._jwks)
        if request.url.path == "/token":
            body = parse_qs(request.read().decode("utf-8"))
            code = body["code"][0]
            verifier = body["code_verifier"][0]
            expected_nonce, expected_challenge = self.behavior.codes.pop(code)
            computed_challenge = (
                base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
                .rstrip(b"=")
                .decode("ascii")
            )
            if computed_challenge != expected_challenge:
                return httpx.Response(400, json={"error": "invalid_grant"})
            now_ts = int(self.clock.now().timestamp())
            id_token = jwt.encode(
                {
                    "iss": "https://accounts.google.com",
                    "aud": GOOGLE_CLIENT_ID,
                    "sub": self.behavior.subject,
                    "email": self.behavior.email,
                    "email_verified": self.behavior.email_verified,
                    "name": self.behavior.name,
                    "nonce": self.behavior.nonce_override or expected_nonce,
                    "iat": now_ts,
                    "exp": now_ts + 300,
                },
                self._private_key,
                algorithm="RS256",
                headers={"kid": self._kid},
            )
            return httpx.Response(
                200,
                json={
                    "access_token": "fake-at",
                    "id_token": id_token,
                    "token_type": "Bearer",
                },
            )
        return httpx.Response(404)


def _cookie_headers(response: httpx.Response) -> dict[str, str]:
    result: dict[str, str] = {}
    for raw in response.headers.get_list("set-cookie"):
        name = raw.split("=", 1)[0].strip()
        result[name] = raw
    return result


def test_jwt_rejects_alg_none_rs256_unknown_kid_and_expired_with_clock(
    isolated_db: str,
) -> None:
    clock = FrozenClock()
    settings = _make_settings(isolated_db)
    app = create_app(settings=settings, clock=clock)

    with TestClient(app, base_url=API_BASE) as client:
        reg = client.post(
            "/v2/auth/register",
            json={"email": "jwt@example.com", "password": "StrongPassword#2026"},
            headers={"Origin": APP_ORIGIN},
        )
        assert reg.status_code == 201
        user_id = reg.json()["user"]["id"]
        valid_jwt = client.cookies.get("__Host-vz_at")
        assert valid_jwt is not None

        # JWT must NOT contain PII or plan claims
        claims = jwt.decode(valid_jwt, options={"verify_signature": False})
        assert set(claims.keys()) >= {
            "iss",
            "aud",
            "sub",
            "sid",
            "ver",
            "iat",
            "nbf",
            "exp",
            "jti",
        }
        assert "email" not in claims
        assert "display_name" not in claims
        assert "plan" not in claims

        # Token signed with old key (k1) still accepted via key ring
        old_codec = AccessTokenCodec(
            [SigningKey(kid="k1", secret=b"jwt-key-k1-secret-at-least-32-bytes!")],
            issuer=API_BASE,
            clock=clock,
        )
        old_key_token = old_codec.issue(
            user_id=UUID(user_id),
            sid=UUID(claims["sid"]),
            token_version=0,
            email_verified=False,
        )
        assert (
            client.get(
                "/v2/me", headers={"Authorization": f"Bearer {old_key_token}"}
            ).status_code
            == 200
        )

        client.cookies.clear()

        # alg=none rejected
        alg_none = jwt.encode(claims, key=None, algorithm="none")  # type: ignore[arg-type]
        resp_none = client.get(
            "/v2/me",
            headers={"Authorization": f"Bearer {alg_none}"},
        )
        assert resp_none.status_code == 401
        assert resp_none.json()["error"]["code"] == "AUTH_REQUIRED"

        # alg=RS256 rejected
        rsa_priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        rs256_token = jwt.encode(
            claims, rsa_priv, algorithm="RS256", headers={"kid": "k2"}
        )
        resp_rs = client.get(
            "/v2/me",
            headers={"Authorization": f"Bearer {rs256_token}"},
        )
        assert resp_rs.status_code == 401
        assert resp_rs.json()["error"]["code"] == "AUTH_REQUIRED"

        # Unknown kid rejected
        unknown_kid_codec = AccessTokenCodec(
            [
                SigningKey(
                    kid="unknown-kid", secret=b"jwt-key-k2-secret-at-least-32-bytes!"
                )
            ],
            issuer=API_BASE,
            clock=clock,
        )
        unknown_token = unknown_kid_codec.issue(
            user_id=UUID(user_id),
            sid=UUID(claims["sid"]),
            token_version=0,
            email_verified=False,
        )
        resp_kid = client.get(
            "/v2/me",
            headers={"Authorization": f"Bearer {unknown_token}"},
        )
        assert resp_kid.status_code == 401
        assert resp_kid.json()["error"]["code"] == "AUTH_REQUIRED"

        # Expired token beyond 600s + 30s leeway -> TOKEN_EXPIRED
        clock.advance(635)
        resp_exp = client.get(
            "/v2/me",
            headers={"Authorization": f"Bearer {valid_jwt}"},
        )
        assert resp_exp.status_code == 401
        assert resp_exp.json()["error"]["code"] == "TOKEN_EXPIRED"


def test_cookie_attributes_and_refresh_grace_vs_family_revocation(
    isolated_db: str,
) -> None:
    clock = FrozenClock()
    settings = _make_settings(isolated_db)
    app = create_app(settings=settings, clock=clock)

    with TestClient(app, base_url=API_BASE) as client:
        reg = client.post(
            "/v2/auth/register",
            json={"email": "rot@example.com", "password": "StrongPassword#2026"},
            headers={"Origin": APP_ORIGIN},
        )
        assert reg.status_code == 201
        set_cookies = _cookie_headers(reg)

        # Exact cookie attributes (SPEC-13 §3)
        at_cookie = set_cookies["__Host-vz_at"].lower()
        assert "httponly" in at_cookie
        assert "secure" in at_cookie
        assert "samesite=lax" in at_cookie
        assert "path=/" in at_cookie
        assert "max-age=600" in at_cookie
        assert "domain=" not in at_cookie

        rt_cookie = set_cookies["__Secure-vz_rt"].lower()
        assert "httponly" in rt_cookie
        assert "secure" in rt_cookie
        assert "samesite=strict" in rt_cookie
        assert "path=/v2/auth" in rt_cookie
        assert "max-age=2592000" in rt_cookie
        assert "domain=" not in rt_cookie

        rt_token_1 = client.cookies.get("__Secure-vz_rt")
        assert rt_token_1 is not None

        # Rotate normally -> rt_token_2
        r1 = client.post("/v2/auth/refresh", headers={"Origin": APP_ORIGIN})
        assert r1.status_code == 204
        rt_token_2 = client.cookies.get("__Secure-vz_rt")
        assert rt_token_2 and rt_token_2 != rt_token_1

        # Reuse rt_token_1 INSIDE 20s grace window (10s) -> 204 access-only, family NOT revoked
        clock.advance(10)
        grace = client.post(
            "/v2/auth/refresh",
            headers={"Origin": APP_ORIGIN},
            cookies={"__Secure-vz_rt": rt_token_1},
        )
        assert grace.status_code == 204
        assert "__Secure-vz_rt" not in _cookie_headers(grace)
        assert "__Host-vz_at" in _cookie_headers(grace)

        # Rotate with rt_token_2 still works!
        clock.advance(5)
        r2 = client.post(
            "/v2/auth/refresh",
            headers={"Origin": APP_ORIGIN},
            cookies={"__Secure-vz_rt": rt_token_2},
        )
        assert r2.status_code == 204
        rt_token_3 = client.cookies.get("__Secure-vz_rt")
        assert rt_token_3 and rt_token_3 != rt_token_2

        # Reuse rt_token_2 OUTSIDE 20s grace window (25s) -> revokes ENTIRE family!
        clock.advance(25)
        reused = client.post(
            "/v2/auth/refresh",
            headers={"Origin": APP_ORIGIN},
            cookies={"__Secure-vz_rt": rt_token_2},
        )
        assert reused.status_code == 401
        assert reused.json()["error"]["code"] == "SESSION_REVOKED"
        assert "max-age=0" in _cookie_headers(reused)["__Host-vz_at"].lower()
        assert "max-age=0" in _cookie_headers(reused)["__Secure-vz_rt"].lower()

        # Newer token rt_token_3 from the same family is now also revoked!
        after_revoke = client.post(
            "/v2/auth/refresh",
            headers={"Origin": APP_ORIGIN},
            cookies={"__Secure-vz_rt": rt_token_3},
        )
        assert after_revoke.status_code == 401
        assert after_revoke.json()["error"]["code"] == "SESSION_REVOKED"

        # Unknown refresh token -> 401 AUTH_REQUIRED & clears cookies
        unknown = client.post(
            "/v2/auth/refresh",
            headers={"Origin": APP_ORIGIN},
            cookies={"__Secure-vz_rt": "completely-unknown-refresh-token"},
        )
        assert unknown.status_code == 401
        assert unknown.json()["error"]["code"] == "AUTH_REQUIRED"


def test_origin_csrf_and_cors_policies(isolated_db: str) -> None:
    settings = _make_settings(
        isolated_db,
        env="preview",
        preview_regex=r"^https://preview-[a-z0-9-]+\.vercel\.app$",
    )
    app = create_app(settings=settings)
    with TestClient(app, base_url=API_BASE) as client:
        # Missing Origin -> 403 ORIGIN_REJECTED
        no_origin = client.post(
            "/v2/auth/login",
            json={"email": "a@example.com", "password": "StrongPassword#2026"},
        )
        assert no_origin.status_code == 403
        assert no_origin.json()["error"]["code"] == "ORIGIN_REJECTED"

        # Foreign Origin -> 403 ORIGIN_REJECTED
        bad_origin = client.post(
            "/v2/auth/login",
            json={"email": "a@example.com", "password": "StrongPassword#2026"},
            headers={"Origin": "https://evil.example"},
        )
        assert bad_origin.status_code == 403
        assert bad_origin.json()["error"]["code"] == "ORIGIN_REJECTED"

        # Preview origin regex allowed ONLY when ENV=preview
        preflight_preview = client.options(
            "/v2/auth/login",
            headers={
                "Origin": "https://preview-pr42.vercel.app",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type, X-CSRF-Token, X-Filename",
            },
        )
        assert preflight_preview.status_code == 200
        assert (
            preflight_preview.headers["access-control-allow-origin"]
            == "https://preview-pr42.vercel.app"
        )
        assert preflight_preview.headers["access-control-allow-credentials"] == "true"
        assert preflight_preview.headers["access-control-max-age"] == "600"

        # Register and test missing/wrong X-CSRF-Token -> 403 CSRF_REJECTED
        reg = client.post(
            "/v2/auth/register",
            json={"email": "csrf@example.com", "password": "StrongPassword#2026"},
            headers={"Origin": APP_ORIGIN},
        )
        assert reg.status_code == 201
        valid_csrf = reg.json()["csrf_token"]

        missing_csrf = client.patch(
            "/v2/me",
            json={"display_name": "No CSRF"},
            headers={"Origin": APP_ORIGIN},
        )
        assert missing_csrf.status_code == 403
        assert missing_csrf.json()["error"]["code"] == "CSRF_REJECTED"

        wrong_csrf = client.patch(
            "/v2/me",
            json={"display_name": "Wrong CSRF"},
            headers={"Origin": APP_ORIGIN, "X-CSRF-Token": "wrong-token"},
        )
        assert wrong_csrf.status_code == 403
        assert wrong_csrf.json()["error"]["code"] == "CSRF_REJECTED"

        ok_csrf = client.patch(
            "/v2/me",
            json={"display_name": "Valid CSRF"},
            headers={"Origin": APP_ORIGIN, "X-CSRF-Token": valid_csrf},
        )
        assert ok_csrf.status_code == 200

    # Verify preview regex is ignored when ENV != preview
    dev_app = create_app(
        settings=_make_settings(
            isolated_db,
            env="dev",
            preview_regex=r"^https://preview-[a-z0-9-]+\.vercel\.app$",
        )
    )
    with TestClient(dev_app, base_url=API_BASE) as dev_client:
        rejected = dev_client.post(
            "/v2/auth/login",
            json={"email": "a@example.com", "password": "StrongPassword#2026"},
            headers={"Origin": "https://preview-pr42.vercel.app"},
        )
        assert rejected.status_code == 403


def test_login_constant_time_parity_between_missing_and_wrong_password(
    isolated_db: str,
) -> None:
    settings = _make_settings(isolated_db)
    app = create_app(settings=settings)
    with TestClient(app, base_url=API_BASE) as client:
        assert (
            client.post(
                "/v2/auth/register",
                json={"email": "timing@example.com", "password": "StrongPassword#2026"},
                headers={"Origin": APP_ORIGIN},
            ).status_code
            == 201
        )
        # Same failure count (5 attempts) for existing vs missing email -> identical timing
        existing_times: list[float] = []
        missing_times: list[float] = []
        for idx in range(5):
            # Vary X-Forwarded-For so IP rate limit does not interfere across trials
            t0 = time.perf_counter()
            r_exist = client.post(
                "/v2/auth/login",
                json={"email": "timing@example.com", "password": "WrongPassword#2026"},
                headers={"Origin": APP_ORIGIN, "X-Forwarded-For": f"10.1.{idx}.1"},
            )
            existing_times.append((time.perf_counter() - t0) * 1000.0)

            t1 = time.perf_counter()
            r_miss = client.post(
                "/v2/auth/login",
                json={
                    "email": "missing-timing@example.com",
                    "password": "WrongPassword#2026",
                },
                headers={"Origin": APP_ORIGIN, "X-Forwarded-For": f"10.2.{idx}.1"},
            )
            missing_times.append((time.perf_counter() - t1) * 1000.0)

            assert r_exist.status_code == 401
            assert r_miss.status_code == 401
            assert r_exist.json() == r_miss.json()

        diff_ms = abs(statistics.mean(existing_times) - statistics.mean(missing_times))
        assert diff_ms < 50.0, f"Login timing difference {diff_ms:.2f}ms >= 50ms"


def test_google_oidc_failures_and_all_four_linking_rows(
    isolated_db: str,
) -> None:
    clock = FrozenClock()
    behavior = FakeGoogleBehavior()
    transport = FakeGoogleTransport(behavior, clock)
    google_client = GoogleOidcClient(
        client_id=GOOGLE_CLIENT_ID,
        client_secret=GOOGLE_CLIENT_SECRET,
        discovery_url="https://accounts.google.test/.well-known/openid-configuration",
        http_transport=transport,
        clock=clock,
    )
    settings = _make_settings(isolated_db)
    app = create_app(settings=settings, clock=clock, google_client=google_client)

    def _run_oidc(client: TestClient, return_to: str = "/app") -> Any:
        start = client.get(
            f"/v2/auth/oauth/google/start?return_to={return_to}",
            follow_redirects=False,
        )
        assert start.status_code == 302
        oauth_cookie = _cookie_headers(start)["__Secure-vz_oauth"].lower()
        assert "httponly" in oauth_cookie
        assert "secure" in oauth_cookie
        assert "samesite=lax" in oauth_cookie
        assert "path=/v2/auth/oauth" in oauth_cookie
        code, state = transport.issue_code_for_auth_url(start.headers["location"])
        return client.get(
            f"/v2/auth/oauth/google/callback?code={code}&state={state}",
            follow_redirects=False,
        )

    with TestClient(app, base_url=API_BASE) as client:
        # Open redirect prevention on return_to
        evil_start = client.get(
            "/v2/auth/oauth/google/start?return_to=https://evil.com/phish",
            follow_redirects=False,
        )
        code, state = transport.issue_code_for_auth_url(evil_start.headers["location"])

        # Invalid state -> /entrar?erro=google
        bad_state = client.get(
            f"/v2/auth/oauth/google/callback?code={code}&state=wrong-state",
            follow_redirects=False,
        )
        assert bad_state.status_code == 302
        assert bad_state.headers["location"] == f"{APP_ORIGIN}/entrar?erro=google"
        assert "__Host-vz_at" not in _cookie_headers(bad_state)

        # Divergent nonce -> /entrar?erro=google
        behavior.nonce_override = "divergent-nonce"
        bad_nonce = _run_oidc(client)
        assert bad_nonce.status_code == 302
        assert bad_nonce.headers["location"] == f"{APP_ORIGIN}/entrar?erro=google"
        behavior.nonce_override = None

        # email_verified=false -> /entrar?erro=google
        behavior.email_verified = False
        unverified_oidc = _run_oidc(client)
        assert unverified_oidc.status_code == 302
        assert unverified_oidc.headers["location"] == f"{APP_ORIGIN}/entrar?erro=google"
        behavior.email_verified = True

        # Row 2: new user via Google -> created verified without password; unlink forbidden
        behavior.subject = "sub-new-user"
        behavior.email = "new.google@example.com"
        ok_new = _run_oidc(client, return_to="/app/projetos")
        assert ok_new.status_code == 302
        assert ok_new.headers["location"] == f"{APP_ORIGIN}/app/projetos"
        me_new = client.get("/v2/me").json()
        assert me_new["email"] == "new.google@example.com"
        assert me_new["email_verified"] is True
        assert me_new["has_password"] is False
        assert me_new["providers"] == ["google"]
        csrf_new = client.get("/v2/auth/session").json()["csrf_token"]
        unlink_fail = client.delete(
            "/v2/me/oauth/google",
            headers={"Origin": APP_ORIGIN, "X-CSRF-Token": csrf_new},
        )
        assert unlink_fail.status_code == 409
        assert unlink_fail.json()["error"]["code"] == "OAUTH_UNLINK_FORBIDDEN"

        # Row 1: already linked (google, sub) -> logs into same account
        client.cookies.clear()
        ok_existing_link = _run_oidc(client, return_to="https://evil.test")
        assert ok_existing_link.status_code == 302
        assert ok_existing_link.headers["location"] == f"{APP_ORIGIN}/app"
        assert client.get("/v2/me").json()["id"] == me_new["id"]

    # Row 3: existing VERIFIED email/password user -> auto-links Google & keeps password
    app_v = create_app(settings=settings, clock=clock, google_client=google_client)
    with TestClient(app_v, base_url=API_BASE) as client_v:
        reg_v = client_v.post(
            "/v2/auth/register",
            json={
                "email": "verified.pw@example.com",
                "password": "StrongPassword#2026",
            },
            headers={"Origin": APP_ORIGIN},
        )
        assert reg_v.status_code == 201
        uid_v = reg_v.json()["user"]["id"]
        with psycopg.connect(isolated_db) as conn:
            conn.execute(
                "UPDATE users SET email_verified_at = now() WHERE id = %s",
                (uid_v,),
            )
        behavior.subject = "sub-verified-user"
        behavior.email = "verified.pw@example.com"
        linked_v = _run_oidc(client_v)
        assert linked_v.status_code == 302
        assert linked_v.headers["location"] == f"{APP_ORIGIN}/app"
        me_v = client_v.get("/v2/me").json()
        assert me_v["id"] == uid_v
        assert me_v["has_password"] is True
        assert me_v["providers"] == ["google"]

        # Unlink allowed because user has password
        csrf_v = client_v.get("/v2/auth/session").json()["csrf_token"]
        assert (
            client_v.delete(
                "/v2/me/oauth/google",
                headers={"Origin": APP_ORIGIN, "X-CSRF-Token": csrf_v},
            ).status_code
            == 204
        )
        assert client_v.get("/v2/me").json()["providers"] == []

    # Row 4: existing UNVERIFIED email/password user -> links, verifies, CLEARS password, revokes prior sessions!
    app_u = create_app(settings=settings, clock=clock, google_client=google_client)
    with (
        TestClient(app_u, base_url=API_BASE) as attacker_client,
        TestClient(app_u, base_url=API_BASE) as victim_client,
    ):
        reg_u = attacker_client.post(
            "/v2/auth/register",
            json={
                "email": "victim.unverified@example.com",
                "password": "AttackerPreReg#2026",
            },
            headers={"Origin": APP_ORIGIN},
        )
        assert reg_u.status_code == 201
        uid_u = reg_u.json()["user"]["id"]

        behavior.subject = "sub-victim-user"
        behavior.email = "victim.unverified@example.com"
        linked_u = _run_oidc(victim_client)
        assert linked_u.status_code == 302
        me_u = victim_client.get("/v2/me").json()
        assert me_u["id"] == uid_u
        assert me_u["email_verified"] is True
        assert me_u["has_password"] is False
        assert me_u["providers"] == ["google"]

        # Attacker's pre-registered session & password no longer work!
        assert attacker_client.get("/v2/me").status_code == 401
        assert (
            attacker_client.post(
                "/v2/auth/login",
                json={
                    "email": "victim.unverified@example.com",
                    "password": "AttackerPreReg#2026",
                },
                headers={"Origin": APP_ORIGIN},
            ).status_code
            == 401
        )


def test_rate_limit_21st_attempt_and_cross_user_404_isolation(
    isolated_db: str,
) -> None:
    settings = _make_settings(isolated_db)
    app = create_app(settings=settings)

    with TestClient(app, base_url=API_BASE) as client:
        # 20 failed attempts from same /24 IPv4 -> 401, 21st -> 429 + Retry-After
        for i in range(20):
            r = client.post(
                "/v2/auth/login",
                json={
                    "email": f"brute-{i}@example.com",
                    "password": "WrongPassword#2026",
                },
                headers={"Origin": APP_ORIGIN, "X-Forwarded-For": "203.0.113.42"},
            )
            assert r.status_code == 401

        r21 = client.post(
            "/v2/auth/login",
            json={"email": "brute-20@example.com", "password": "WrongPassword#2026"},
            headers={"Origin": APP_ORIGIN, "X-Forwarded-For": "203.0.113.99"},
        )
        assert r21.status_code == 429
        assert r21.json()["error"]["code"] == "RATE_LIMITED"
        assert int(r21.headers["Retry-After"]) >= 1

    # Cross-user A/B isolation: User B gets 404 when attempting to revoke User A's session
    app_iso = create_app(settings=settings)
    with (
        TestClient(app_iso, base_url=API_BASE) as user_a,
        TestClient(app_iso, base_url=API_BASE) as user_b,
    ):
        assert (
            user_a.post(
                "/v2/auth/register",
                json={"email": "usera@example.com", "password": "StrongPassword#2026"},
                headers={"Origin": APP_ORIGIN, "X-Forwarded-For": "198.51.100.10"},
            ).status_code
            == 201
        )
        assert (
            user_b.post(
                "/v2/auth/register",
                json={"email": "userb@example.com", "password": "StrongPassword#2026"},
                headers={"Origin": APP_ORIGIN, "X-Forwarded-For": "198.51.100.20"},
            ).status_code
            == 201
        )
        a_sid = user_a.get("/v2/auth/sessions").json()["items"][0]["id"]
        b_csrf = user_b.get("/v2/auth/session").json()["csrf_token"]

        cross = user_b.delete(
            f"/v2/auth/sessions/{a_sid}",
            headers={"Origin": APP_ORIGIN, "X-CSRF-Token": b_csrf},
        )
        assert cross.status_code == 404
        assert cross.json()["error"]["code"] == "NOT_FOUND"
        assert len(user_a.get("/v2/auth/sessions").json()["items"]) == 1
