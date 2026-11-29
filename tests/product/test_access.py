from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from logo_vectorization.product import access
from logo_vectorization.product.access import AccessSettings
from logo_vectorization.product.api import create_app, main
from logo_vectorization.product.state import Registry

_ORIGIN = "https://editor.example.com"
_HEADERS = {"Origin": _ORIGIN}
_LOGIN = {"email": "studio@example.com", "password": "a-long-test-password"}
_SESSION = "/v1/auth/session"


def test_private_editor_requires_login_and_keeps_workspaces_bound_to_each_session():
    registry = Registry(max_workspaces=1)
    app = create_app(
        registry=registry, access=AccessSettings(**_LOGIN, public_origin=_ORIGIN)
    )
    with (
        TestClient(app, base_url=_ORIGIN) as first,
        TestClient(app, base_url=_ORIGIN) as second,
    ):
        assert first.get(_SESSION).json() == {"required": True, "email": None}
        assert (
            first.post("/v1/workspaces", headers=_HEADERS).json()["error"]["code"]
            == "SIGN_IN_REQUIRED"
        )
        assert first.post(_SESSION, json=_LOGIN).status_code == 403
        assert (
            first.post(
                _SESSION, json=_LOGIN, headers={"Origin": "https://other.example.com"}
            ).status_code
            == 403
        )
        wrong = first.post(
            _SESSION, json={**_LOGIN, "email": "other@example.com"}, headers=_HEADERS
        )
        assert wrong.status_code == 401
        assert wrong.json()["error"]["code"] == "INVALID_CREDENTIALS"

        signed = first.post(_SESSION, json=_LOGIN, headers=_HEADERS)
        assert signed.status_code == 200
        assert signed.json() == {"email": _LOGIN["email"]}
        cookie = signed.headers["set-cookie"]
        assert cookie.startswith("__Host-vectorization=")
        assert all(
            attribute in cookie
            for attribute in ("HttpOnly", "Secure", "SameSite=strict", "Path=/")
        )
        assert signed.headers["cache-control"] == "no-store"
        assert first.get(_SESSION).json() == {
            "required": True,
            "email": _LOGIN["email"],
        }

        workspace = first.post("/v1/workspaces", headers=_HEADERS)
        assert workspace.status_code == 201
        bearer = {"Authorization": f"Bearer {workspace.json()['token']}"}
        endpoint = f"/v1/documents/{uuid4()}"
        assert first.get(endpoint, headers=bearer).status_code == 404
        assert (
            second.get(endpoint, headers=bearer).json()["error"]["code"]
            == "SIGN_IN_REQUIRED"
        )
        assert second.post(_SESSION, json=_LOGIN, headers=_HEADERS).status_code == 200
        assert (
            second.get(endpoint, headers=bearer).json()["error"]["code"]
            == "UNAUTHORIZED"
        )

        old_cookie = first.cookies.get("__Host-vectorization")
        assert first.delete(_SESSION, headers=_HEADERS).status_code == 204
        assert first.get(_SESSION).json()["email"] is None
        assert (
            first.get(
                endpoint,
                headers={**bearer, "Cookie": f"__Host-vectorization={old_cookie}"},
            ).status_code
            == 401
        )
        assert second.post("/v1/workspaces", headers=_HEADERS).status_code == 201


def test_private_login_throttles_attempts_and_expired_sessions_release_capacity(
    monkeypatch,
):
    now = 0
    monkeypatch.setattr(access, "monotonic", lambda: now)
    app = create_app(
        registry=Registry(max_workspaces=1), access=AccessSettings(**_LOGIN)
    )
    with TestClient(app, base_url="http://localhost") as client:
        origin = {"Origin": "http://localhost"}
        for _ in range(12):
            response = client.post(
                _SESSION, json={**_LOGIN, "password": "wrong"}, headers=origin
            )
            assert response.status_code == 401
        assert client.post(_SESSION, json=_LOGIN, headers=origin).status_code == 429
        now += 60
        assert client.post(_SESSION, json=_LOGIN, headers=origin).status_code == 200
        assert client.post("/v1/workspaces", headers=origin).status_code == 201
        now += access.SESSION_SECONDS + 1
        assert client.post("/v1/workspaces", headers=origin).status_code == 401
        assert client.post(_SESSION, json=_LOGIN, headers=origin).status_code == 200
        assert client.post("/v1/workspaces", headers=origin).status_code == 201


def test_network_listener_fails_closed_without_complete_configuration(
    monkeypatch, capsys
):
    for setting in (
        "VECTORIZATION_PUBLIC_ORIGIN",
        "VECTORIZATION_DEV_LOGIN",
        "VECTORIZATION_EMAIL",
        "VECTORIZATION_PASSWORD",
    ):
        monkeypatch.delenv(setting, raising=False)
    with pytest.raises(SystemExit) as error:
        main(["--host", "0.0.0.0"])
    assert error.value.code == 2
    assert "requires VECTORIZATION_PUBLIC_ORIGIN" in capsys.readouterr().err
    monkeypatch.setenv("VECTORIZATION_PUBLIC_ORIGIN", _ORIGIN)
    with pytest.raises(ValueError, match="VECTORIZATION_EMAIL"):
        create_app()


def test_development_login_only_works_on_loopback(monkeypatch):
    monkeypatch.setenv("VECTORIZATION_DEV_LOGIN", "1")
    with TestClient(create_app(), base_url="http://localhost") as client:
        assert client.get(_SESSION).json() == {"required": True, "email": None}
        response = client.post(
            _SESSION,
            headers={"Origin": "http://localhost"},
            json={"email": "admin", "password": "admin"},
        )
        assert response.status_code == 200
        assert client.get(_SESSION).json() == {"required": True, "email": "admin"}
    with pytest.raises(SystemExit):
        main(["--host", "0.0.0.0"])
    monkeypatch.setenv("VECTORIZATION_PUBLIC_ORIGIN", _ORIGIN)
    with pytest.raises(ValueError, match="Development login"):
        create_app()
