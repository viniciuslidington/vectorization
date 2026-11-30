"""HTTP API for document inspection and editable selections."""

import argparse
from asyncio import CancelledError, create_task, sleep, timeout
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from os import environ
from pathlib import Path
from re import fullmatch
from subprocess import DEVNULL, SubprocessError, run
from sys import executable
from typing import Annotated, Any
from urllib.parse import urlsplit
from uuid import UUID

import uvicorn
from fastapi import Depends, FastAPI, Header, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import ClientDisconnect
from starlette.staticfiles import StaticFiles

from ..core import Config, ErrorCode, StageError, resolve_config
from ..ingestion import MemoryArtifactStore
from ..pipeline import baseline_pipeline
from .auth import HostedSessions, LoginRequest
from .contracts import (
    OUTLINE_SUFFIX,
    DocumentView,
    ErrorEnvelope,
    JobStart,
    JobView,
    PrintRequest,
    Selection,
    SelectionWrite,
    WorkspaceAccess,
)
from .jobs import Jobs
from .printing import render_job_pdf, render_outline, render_print
from .state import ApiError, Inspected, Registry

_STORE_BUDGET = 48 * 1024**2
_JSON_LIMIT = 128 * 1024
_bearer = HTTPBearer(auto_error=False)
_PUBLIC_PATHS = frozenset(
    {
        "/",
        "/icon.png",
        "/healthz",
        "/v1/auth/session",
        "/v1/auth/login",
        "/v1/auth/logout",
    }
)
_EDITOR_POLICY = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; "
    "object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
)


class _ProductAPI(FastAPI):
    def openapi(self) -> dict[str, Any]:
        spec = super().openapi()
        schemas = spec.setdefault("components", {}).setdefault("schemas", {})
        for model in (SelectionWrite, JobStart, PrintRequest):
            if model.__name__ not in schemas:
                schema = model.model_json_schema(
                    ref_template="#/components/schemas/{model}"
                )
                for name, definition in schema.pop("$defs", {}).items():
                    schemas.setdefault(name, definition)
                schemas[model.__name__] = schema
        return spec


def _error(error: ApiError) -> JSONResponse:
    return JSONResponse(
        {
            "error": {
                "code": error.code,
                "message": error.message,
                "issue": error.issue.model_dump(mode="json") if error.issue else None,
            }
        },
        status_code=error.status,
        headers={"WWW-Authenticate": "Bearer"} if error.status == 401 else None,
    )


async def _body(request: Request, maximum: int, media_type: str) -> bytes:
    if (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
        != media_type
    ):
        raise ApiError(415, "MEDIA_TYPE", f"Use {media_type}.")
    length = request.headers.get("content-length")
    if length is not None:
        if not length.isascii() or not length.isdecimal() or len(length) > 18:
            raise ApiError(422, "INVALID_REQUEST", "Invalid content length.")
        if int(length) > maximum:
            raise ApiError(413, "LIMIT_EXCEEDED", "Request exceeds its byte budget.")
    data = bytearray()
    try:
        async with timeout(15):
            async for chunk in request.stream():
                if len(data) + len(chunk) > maximum:
                    raise ApiError(
                        413, "LIMIT_EXCEEDED", "Request exceeds its byte budget."
                    )
                data.extend(chunk)
    except TimeoutError:
        raise ApiError(408, "TIMEOUT", "Request body timed out.") from None
    except ClientDisconnect:
        raise ApiError(
            400, "INVALID_REQUEST", "Request body was interrupted."
        ) from None
    return bytes(data)


def _inspect(data: bytes, config: Config) -> Inspected:
    store = MemoryArtifactStore(max_resident_bytes=_STORE_BUDGET)
    source = store.add_source(data, config=config)
    document, results = baseline_pipeline(store).inspect(source, config)
    return Inspected(document, results, store)


def create_app(
    *,
    registry: Registry | None = None,
    config: Config | None = None,
    editor: Path | None = None,
    public_origin: str | None = None,
    access_key: str | None = None,
) -> FastAPI:
    hosts = ["127.0.0.1", "localhost"]
    sessions = None
    if public_origin is not None or access_key is not None:
        origin = urlsplit(public_origin or "")
        if (
            origin.scheme != "https"
            or origin.hostname is None
            or fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", origin.hostname) is None
            or origin.port in {0, 443}
            or public_origin
            != f"https://{origin.hostname}" + (f":{origin.port}" if origin.port else "")
        ):
            raise ValueError(
                "VECTORIZATION_PUBLIC_ORIGIN must be a canonical HTTPS origin."
            )
        if access_key is None or fullmatch(r"[0-9a-f]{64}", access_key) is None:
            raise ValueError(
                "Set VECTORIZATION_ACCESS_KEY with a key generated by openssl rand -hex 32."
            )
        hosts = [origin.hostname]
        sessions = HostedSessions(access_key)
    if editor is not None and (
        not (editor / "index.html").is_file()
        or not (editor / "_next" / "static").is_dir()
    ):
        raise ValueError("--editor requires a built frontend export")

    state = registry if registry is not None else Registry()
    effective = (
        config
        if config is not None
        else resolve_config(
            {
                "limits.max_decompressed_bytes_per_document": 32 * 1024**2,
            }
        )
    )

    jobs = Jobs(state, effective)

    async def janitor() -> None:
        while True:
            await sleep(min(state.ttl_seconds, 30))
            state.purge_expired()
            jobs.purge()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if sessions is not None:
            await run_in_threadpool(_check_worker_sandbox)
        task = create_task(janitor())
        try:
            yield
        finally:
            task.cancel()
            with suppress(CancelledError):
                await task
            await run_in_threadpool(jobs.close)

    app = _ProductAPI(
        title="Logo Vectorization API",
        version="1",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        responses={
            401: {"model": ErrorEnvelope},
            404: {"model": ErrorEnvelope},
            422: {"model": ErrorEnvelope},
        },
    )
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=hosts,
        www_redirect=False,
    )

    @app.middleware("http")
    async def request_boundary(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        origin = request.headers.get("origin")
        expected_origin = (
            public_origin or f"{request.url.scheme}://{request.headers.get('host', '')}"
        )
        needs_origin = public_origin is not None and request.method not in {
            "GET",
            "HEAD",
            "OPTIONS",
        }
        if (needs_origin or origin is not None) and origin != expected_origin:
            response: Response = _error(
                ApiError(403, "ORIGIN_REJECTED", "Use a same-origin client.")
            )
        elif (
            sessions is not None
            and request.url.path not in _PUBLIC_PATHS
            and not request.url.path.startswith("/_next/static/")
            and not sessions.authenticated(request)
        ):
            if (
                editor is not None
                and request.method == "GET"
                and request.url.path == "/mesa"
            ):
                response = RedirectResponse("/?entrar=1", status_code=303)
            else:
                response = _error(
                    ApiError(401, "LOGIN_REQUIRED", "Sign in to continue.")
                )
        else:
            try:
                response = await call_next(request)
            except Exception:
                response = _error(
                    ApiError(500, "INTERNAL_ERROR", "Unexpected processing failure.")
                )
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(ApiError)
    async def api_error(_: Request, error: ApiError) -> JSONResponse:
        return _error(error)

    @app.exception_handler(StageError)
    async def stage_error(_: Request, error: StageError) -> JSONResponse:
        status = {
            ErrorCode.LIMIT_EXCEEDED: 413,
            ErrorCode.INVALID_INPUT: 422,
            ErrorCode.UNSUPPORTED_FEATURE: 422,
            ErrorCode.TIMEOUT: 408,
        }.get(error.issue.code, 500)
        return _error(
            ApiError(
                status, error.issue.code.value, error.issue.message, issue=error.issue
            )
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(
        _: Request, error: RequestValidationError
    ) -> JSONResponse:
        return _error(
            ApiError(422, "INVALID_REQUEST", "Request does not match the API contract.")
        )

    @app.get("/v1/auth/session", include_in_schema=False)
    async def auth_session(request: Request) -> dict[str, str | bool]:
        if sessions is None:
            return {"mode": "local", "authenticated": True}
        return {"mode": "hosted", "authenticated": sessions.authenticated(request)}

    if sessions is not None:

        @app.get("/healthz", include_in_schema=False)
        async def health() -> dict[str, str]:
            return {"status": "ok"}

        @app.post("/v1/auth/login", include_in_schema=False)
        async def login(request: Request) -> Response:
            raw = await _body(request, 1024, "application/json")
            try:
                credentials = LoginRequest.model_validate_json(raw)
            except ValidationError:
                raise ApiError(
                    422, "INVALID_REQUEST", "Provide an access key."
                ) from None
            if not sessions.accepts(credentials.access_key):
                raise ApiError(401, "INVALID_ACCESS_KEY", "Invalid access key.")
            response = Response(status_code=204)
            sessions.start(request, response)
            return response

        @app.post("/v1/auth/logout", include_in_schema=False)
        async def logout(request: Request) -> Response:
            response = Response(status_code=204)
            sessions.end(request, response)
            return response

    def workspace_key(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    ) -> str:
        return state.authenticate(credentials.credentials if credentials else "")

    @app.post("/v1/workspaces", status_code=201)
    def new_workspace() -> WorkspaceAccess:
        return state.create()

    @app.delete("/v1/workspace", status_code=204)
    def revoke_workspace(key: Annotated[str, Depends(workspace_key)]) -> Response:
        state.revoke(key)
        jobs.purge()
        return Response(status_code=204)

    @app.post(
        "/v1/documents",
        status_code=201,
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "application/octet-stream": {
                        "schema": {"type": "string", "format": "binary"}
                    },
                },
            }
        },
    )
    async def upload(
        key: Annotated[str, Depends(workspace_key)], request: Request
    ) -> DocumentView:
        with state.upload_slot(key):
            data = await _body(
                request, effective.limits.max_input_bytes, "application/octet-stream"
            )
            inspected = await run_in_threadpool(_inspect, data, effective)
            return state.add(key, inspected)

    @app.get("/v1/documents/{identifier}")
    def document(
        key: Annotated[str, Depends(workspace_key)], identifier: UUID
    ) -> DocumentView:
        return state.document(key, identifier)

    @app.delete("/v1/documents/{identifier}", status_code=204)
    def delete_document(
        key: Annotated[str, Depends(workspace_key)], identifier: UUID
    ) -> Response:
        state.delete(key, identifier)
        jobs.purge()
        return Response(status_code=204)

    @app.get("/v1/documents/{identifier}/pages/{index}/preview")
    def preview(
        key: Annotated[str, Depends(workspace_key)], identifier: UUID, index: int
    ) -> Response:
        return Response(state.preview(key, identifier, index), media_type="image/png")

    @app.put(
        "/v1/documents/{identifier}/selection",
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "application/json": {
                        "schema": {"$ref": "#/components/schemas/SelectionWrite"}
                    },
                },
            }
        },
    )
    async def update_selection(
        key: Annotated[str, Depends(workspace_key)],
        identifier: UUID,
        request: Request,
    ) -> Selection:
        raw = await _body(request, _JSON_LIMIT, "application/json")
        try:
            edit = SelectionWrite.model_validate_json(raw)
        except ValidationError:
            raise ApiError(
                422, "INVALID_REQUEST", "Request does not match the selection contract."
            ) from None
        return state.edit(key, identifier, edit)

    @app.post(
        "/v1/documents/{identifier}/jobs",
        status_code=202,
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "application/json": {
                        "schema": {"$ref": "#/components/schemas/JobStart"}
                    },
                },
            }
        },
    )
    async def start_job(
        key: Annotated[str, Depends(workspace_key)],
        identifier: UUID,
        request: Request,
        idempotency_key: Annotated[str, Header()] = "",
    ) -> JobView:
        raw = await _body(request, _JSON_LIMIT, "application/json")
        try:
            start = JobStart.model_validate_json(raw)
        except ValidationError:
            raise ApiError(
                422, "INVALID_REQUEST", "Request does not match the job contract."
            ) from None
        return jobs.start(key, identifier, start.selection_revision, idempotency_key)

    @app.get("/v1/jobs/{identifier}")
    def job_status(
        key: Annotated[str, Depends(workspace_key)], identifier: UUID
    ) -> JobView:
        return jobs.status(key, identifier)

    @app.post("/v1/jobs/{identifier}/cancel")
    def cancel_job(
        key: Annotated[str, Depends(workspace_key)], identifier: UUID
    ) -> JobView:
        return jobs.cancel(key, identifier)

    @app.delete("/v1/jobs/{identifier}", status_code=204)
    def delete_job(
        key: Annotated[str, Depends(workspace_key)], identifier: UUID
    ) -> Response:
        jobs.delete(key, identifier)
        return Response(status_code=204)

    @app.get(
        "/v1/jobs/{identifier}/assets/{region_id}",
        openapi_extra={
            "parameters": [
                {
                    "name": "outline",
                    "in": "query",
                    "required": False,
                    "schema": {
                        "type": "string",
                        "enum": list(OUTLINE_SUFFIX),
                        "default": "none",
                    },
                },
            ],
        },
        responses={
            200: {"content": {"image/svg+xml": {}}},
            409: {"model": ErrorEnvelope},
            503: {"model": ErrorEnvelope},
        },
        response_class=Response,
    )
    async def asset(
        key: Annotated[str, Depends(workspace_key)],
        identifier: UUID,
        region_id: UUID,
        request: Request,
    ) -> Response:
        svg = jobs.asset(key, identifier, region_id)
        options = request.query_params.getlist("outline")
        if len(options) > 1:
            raise ApiError(422, "INVALID_REQUEST", "Specify one outline style.")
        option = options[0] if options else "none"
        outline = next((style for style in OUTLINE_SUFFIX if style == option), None)
        if outline is None:
            raise ApiError(422, "INVALID_REQUEST", "Invalid outline style.")
        if outline != "none":
            svg = await run_in_threadpool(render_outline, svg, outline, effective)
            jobs.asset(key, identifier, region_id)
        return Response(
            svg,
            media_type="image/svg+xml",
            headers={
                "Content-Disposition": f'attachment; filename="logo-{region_id}{OUTLINE_SUFFIX[outline]}.svg"',
                "Content-Security-Policy": "sandbox; default-src 'none'",
            },
        )

    @app.get("/v1/jobs/{identifier}/bundle")
    def bundle(
        key: Annotated[str, Depends(workspace_key)], identifier: UUID
    ) -> Response:
        return Response(
            jobs.bundle(key, identifier),
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="logo-job-{identifier}.zip"'
            },
        )

    @app.get(
        "/v1/jobs/{identifier}/pdf",
        responses={
            200: {"content": {"application/pdf": {}}},
            404: {"model": ErrorEnvelope},
            409: {"model": ErrorEnvelope},
            503: {"model": ErrorEnvelope},
        },
        response_class=Response,
    )
    async def job_pdf(
        key: Annotated[str, Depends(workspace_key)],
        identifier: UUID,
        width_mm: Annotated[int | None, Query(ge=10, le=2000)] = None,
        height_mm: Annotated[int | None, Query(ge=10, le=2000)] = None,
    ) -> Response:
        svgs = jobs.pdf_assets(key, identifier)
        if (width_mm is None) != (height_mm is None):
            raise ApiError(422, "INVALID_REQUEST", "Specify both page dimensions.")
        pdf = await run_in_threadpool(
            render_job_pdf, svgs, effective, width_mm or 210, height_mm or 297
        )
        jobs.status(key, identifier)
        return Response(
            pdf,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="logos-{identifier}.pdf"',
                "Content-Security-Policy": "sandbox; default-src 'none'",
            },
        )

    @app.post(
        "/v1/jobs/{identifier}/assets/{region_id}/print",
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "application/json": {
                        "schema": {"$ref": "#/components/schemas/PrintRequest"},
                    },
                },
            }
        },
        responses={
            200: {
                "content": {"application/pdf": {}, "image/png": {}, "image/svg+xml": {}}
            },
            409: {"model": ErrorEnvelope},
            503: {"model": ErrorEnvelope},
        },
        response_class=Response,
    )
    async def print_asset(
        key: Annotated[str, Depends(workspace_key)],
        identifier: UUID,
        region_id: UUID,
        request: Request,
    ) -> Response:
        svg = jobs.asset(key, identifier, region_id)
        raw = await _body(request, 1024, "application/json")
        try:
            layout = PrintRequest.model_validate_json(raw)
        except ValidationError:
            raise ApiError(422, "INVALID_REQUEST", "Invalid print settings.") from None
        output = await run_in_threadpool(render_print, svg, layout, effective)
        jobs.asset(key, identifier, region_id)
        return Response(
            output,
            media_type={
                "pdf": "application/pdf",
                "png": "image/png",
                "svg": "image/svg+xml",
            }[layout.format],
            headers={
                "Content-Disposition": f'attachment; filename="logo-{region_id}-{layout.width_mm}x{layout.height_mm}mm{OUTLINE_SUFFIX[layout.outline]}.{layout.format}"',
                "Content-Security-Policy": "sandbox; default-src 'none'",
            },
        )

    if editor is not None:
        index = editor / "index.html"

        @app.get("/", include_in_schema=False)
        def editor_index() -> FileResponse:
            return FileResponse(
                index, headers={"Content-Security-Policy": _EDITOR_POLICY}
            )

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

    return app


def _check_worker_sandbox() -> None:
    try:
        run(
            [
                executable,
                "-I",
                "-c",
                "from logo_vectorization._local_worker import restrict_worker; restrict_worker()",
            ],
            env={},
            stdin=DEVNULL,
            stdout=DEVNULL,
            stderr=DEVNULL,
            timeout=5,
            check=True,
        )
    except (OSError, SubprocessError):
        raise RuntimeError(
            "Could not initialize the document worker sandbox."
        ) from None


def create_hosted_app() -> FastAPI:
    public_origin = environ.get("VECTORIZATION_PUBLIC_ORIGIN")
    if not public_origin:
        raise ValueError(
            "Set VECTORIZATION_PUBLIC_ORIGIN to the editor's HTTPS origin."
        )
    return create_app(
        editor=Path("frontend/out"),
        public_origin=public_origin,
        access_key=environ.get("VECTORIZATION_ACCESS_KEY"),
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--port", type=int, default=8765, choices=range(1, 65536), metavar="PORT"
    )
    parser.add_argument("--ttl-seconds", type=int, default=3600)
    parser.add_argument("--editor", type=Path, metavar="DIRECTORY")
    args = parser.parse_args(argv)
    if args.ttl_seconds < 1:
        parser.error("--ttl-seconds must be positive")
    try:
        app = create_app(
            registry=Registry(ttl_seconds=args.ttl_seconds), editor=args.editor
        )
    except ValueError as error:
        parser.error(str(error))
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=args.port,
        proxy_headers=False,
        access_log=False,
        limit_concurrency=32,
    )
