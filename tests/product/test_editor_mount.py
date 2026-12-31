from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from logo_vectorization.product.platform.http import mount_editor


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    export = tmp_path / "out"
    for name in (
        "index.html",
        "entrar.html",
        "entrar.txt",
        "icon.png",
        "app.html",
        "app/editor.html",
        "app/editor.txt",
        "app/editor/__next._tree.txt",
        "_next/static/chunk.js",
    ):
        file = export / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(name)
    (tmp_path / "secret.txt").write_text("secret")

    app = FastAPI()

    @app.get("/v2/ping")
    def ping() -> str:
        return "api"

    mount_editor(app, export)
    return TestClient(app)


@pytest.mark.parametrize(
    ("url", "name"),
    [
        ("/", "index.html"),
        ("/entrar?voltar=%2Fapp", "entrar.html"),
        ("/app", "app.html"),
        ("/app/editor", "app/editor.html"),
        ("/app/editor.txt?_rsc=1", "app/editor.txt"),
        ("/app/editor/__next._tree.txt", "app/editor/__next._tree.txt"),
        ("/icon.png", "icon.png"),
        ("/_next/static/chunk.js", "_next/static/chunk.js"),
    ],
)
def test_editor_serves_every_exported_file(
    client: TestClient, url: str, name: str
) -> None:
    response = client.get(url)
    assert response.status_code == 200
    assert response.text == name
    assert ("content-security-policy" in response.headers) == name.endswith(".html")


def test_editor_keeps_api_routes_and_hides_other_files(client: TestClient) -> None:
    assert client.get("/v2/ping").json() == "api"
    for url in ("/v2/missing", "/nada", "/%2e%2e/secret.txt", "/..%2fsecret.txt"):
        assert client.get(url).status_code == 404
