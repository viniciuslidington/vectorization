"""Serve the optional static editor export for the single-container setup."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from starlette.staticfiles import StaticFiles

_EDITOR_POLICY = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; "
    "object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
)


def mount_editor(app: FastAPI, editor: Path) -> None:
    index = editor / "index.html"

    @app.get("/", include_in_schema=False)
    def editor_index() -> FileResponse:
        return FileResponse(index, headers={"Content-Security-Policy": _EDITOR_POLICY})

    @app.get("/mesa", include_in_schema=False)
    def editor_workbench() -> FileResponse:
        return FileResponse(
            editor / "mesa.html",
            headers={"Content-Security-Policy": _EDITOR_POLICY},
        )

    @app.get("/icon.png", include_in_schema=False)
    def editor_icon() -> FileResponse:
        return FileResponse(editor / "icon.png", media_type="image/png")

    app.mount("/_next/static", StaticFiles(directory=editor / "_next" / "static"))
