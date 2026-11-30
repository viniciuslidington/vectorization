import pytest
from fastapi.testclient import TestClient

from logo_vectorization.product.api import create_app

_ORIGIN = "https://editor.example.test"
_ACCESS_KEY = "b1d4c3e587f0a256b1d4c3e587f0a256b1d4c3e587f0a256b1d4c3e587f0a256"


@pytest.fixture
def hosted():
    with TestClient(
        create_app(public_origin=_ORIGIN, access_key=_ACCESS_KEY), base_url=_ORIGIN
    ) as client:
        yield client


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/v1/workspaces"),
        ("POST", "/v1/documents"),
        ("GET", "/v1/jobs/00000000-0000-0000-0000-000000000000/bundle"),
        ("GET", "/openapi.json"),
    ],
)
def test_hosted_api_requires_login(hosted, method, path):
    response = hosted.request(method, path, headers={"Origin": _ORIGIN})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "LOGIN_REQUIRED"


def test_correct_access_key_opens_a_browser_session(hosted):
    assert hosted.get("/v1/auth/session").json() == {
        "mode": "hosted",
        "authenticated": False,
    }
    response = hosted.post(
        "/v1/auth/login", json={"access_key": _ACCESS_KEY}, headers={"Origin": _ORIGIN}
    )
    assert response.status_code == 204
    cookie = response.headers["set-cookie"].lower()
    assert cookie.startswith("__host-vectorization=")
    assert all(
        flag in cookie for flag in ("httponly", "secure", "samesite=strict", "path=/")
    )
    assert hosted.get("/v1/auth/session").json() == {
        "mode": "hosted",
        "authenticated": True,
    }
    assert hosted.post("/v1/workspaces", headers={"Origin": _ORIGIN}).status_code == 201


def test_logout_revokes_the_cookie_even_if_it_is_reused(hosted):
    headers = {"Origin": _ORIGIN}
    assert (
        hosted.post(
            "/v1/auth/login", json={"access_key": _ACCESS_KEY}, headers=headers
        ).status_code
        == 204
    )
    token = hosted.cookies.get("__Host-vectorization")
    assert token
    logout = hosted.post("/v1/auth/logout", headers=headers)
    assert logout.status_code == 204
    assert "Max-Age=0" in logout.headers["set-cookie"]
    assert "__Host-vectorization" not in hosted.cookies

    assert (
        hosted.post(
            "/v1/workspaces",
            headers={**headers, "Cookie": f"__Host-vectorization={token}"},
        ).status_code
        == 401
    )


@pytest.mark.parametrize(
    "origin", [None, "http://editor.example.test", "https://foreign.test"]
)
def test_hosted_login_rejects_requests_from_other_origins(hosted, origin):
    response = hosted.post(
        "/v1/auth/login",
        json={"access_key": _ACCESS_KEY},
        headers={} if origin is None else {"Origin": origin},
    )
    assert response.status_code == 403
    assert "set-cookie" not in response.headers


def test_incorrect_access_key_does_not_start_a_session(hosted):
    response = hosted.post(
        "/v1/auth/login",
        json={"access_key": "incorrect"},
        headers={"Origin": _ORIGIN},
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_ACCESS_KEY"
    assert "set-cookie" not in response.headers
    assert hosted.get("/v1/auth/session").json()["authenticated"] is False


def test_hosted_entry_point_requires_configuration_and_serves_health(
    monkeypatch, tmp_path
):
    from logo_vectorization.product.api import create_hosted_app

    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("VECTORIZATION_PUBLIC_ORIGIN", raising=False)
    monkeypatch.delenv("VECTORIZATION_ACCESS_KEY", raising=False)
    with pytest.raises(ValueError, match="VECTORIZATION_PUBLIC_ORIGIN"):
        create_hosted_app()
    monkeypatch.setenv("VECTORIZATION_PUBLIC_ORIGIN", _ORIGIN)
    with pytest.raises(ValueError, match="VECTORIZATION_ACCESS_KEY"):
        create_hosted_app()
    monkeypatch.setenv("VECTORIZATION_ACCESS_KEY", _ACCESS_KEY)

    editor = tmp_path / "frontend/out"
    (editor / "_next/static").mkdir(parents=True)
    (editor / "index.html").write_text("<title>Editor</title>", encoding="utf-8")
    (editor / "mesa.html").write_text("<title>Mesa</title>", encoding="utf-8")
    with TestClient(create_hosted_app(), base_url=_ORIGIN) as client:
        assert client.get("/healthz").json() == {"status": "ok"}
        assert client.get("/").status_code == 200
        assert client.get("/v1/auth/session").json()["authenticated"] is False
        private = client.get("/mesa", follow_redirects=False)
        assert private.status_code == 303
        assert private.headers["location"] == "/?entrar=1"
        assert (
            client.post(
                "/v1/auth/login",
                json={"access_key": _ACCESS_KEY},
                headers={"Origin": _ORIGIN},
            ).status_code
            == 204
        )
        assert client.get("/mesa").text == "<title>Mesa</title>"
