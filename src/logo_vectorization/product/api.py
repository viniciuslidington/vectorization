"""Loopback HTTP API for local document inspection and editable selections."""

import argparse
from asyncio import CancelledError, create_task, sleep, timeout
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from os import environ
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit
from uuid import UUID

import uvicorn
from fastapi import Depends, FastAPI, Header, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, SecretStr, ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import ClientDisconnect
from starlette.staticfiles import StaticFiles

from ..core import Config, ErrorCode, StageError, resolve_config
from ..ingestion import MemoryArtifactStore
from ..pipeline import baseline_pipeline
from .access import SESSION_SECONDS, AccessGate, AccessSettings, _session_required
from .contracts import (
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
from .printing import render_print
from .state import ApiError, Inspected, Registry

_STORE_BUDGET = 48 * 1024**2
_JSON_LIMIT = 128 * 1024
_bearer = HTTPBearer(auto_error=False)
_SESSION_PATH = "/v1/auth/session"
_EDITOR_POLICY = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; "
    "object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
)


class _Login(BaseModel):
    email: Annotated[str, Field(max_length=254)]
    password: Annotated[SecretStr, Field(max_length=1024)]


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
    access: AccessSettings | None = None,
) -> FastAPI:
    if editor is not None and (
        not (editor / "index.html").is_file()
        or not (editor / "_next" / "static").is_dir()
    ):
        raise ValueError("--editor requires a built frontend export")

    state = registry if registry is not None else Registry()
    access = access if access is not None else AccessSettings.from_env(environ)
    gate = AccessGate(access, state) if access else None
    public_origin = access.public_origin if access else None
    public_host = urlsplit(public_origin).netloc if public_origin else None
    cookie = access.cookie if access else ""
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
            if gate:
                gate.sweep()
            jobs.purge()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        task = create_task(janitor())
        try:
            yield
        finally:
            task.cancel()
            with suppress(CancelledError):
                await task
            await run_in_threadpool(jobs.close)

    app = _ProductAPI(
        title="Logo Vectorization Local API",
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
        allowed_hosts=[access.host]
        if access and access.host
        else ["127.0.0.1", "localhost"],
        www_redirect=False,
    )

    @app.middleware("http")
    async def local_boundary(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        origin = request.headers.get("origin")
        host = request.headers.get("host", "")
        expected_origin = public_origin or f"{request.url.scheme}://{host}"
        product_request = request.url.path.startswith("/v1/")
        mutation = request.method not in {"GET", "HEAD", "OPTIONS"}
        try:
            if public_host and host.lower() != public_host:
                raise ApiError(400, "INVALID_HOST", "Use the configured public host.")
            if (
                origin is not None or (gate and product_request and mutation)
            ) and origin != expected_origin:
                raise ApiError(403, "ORIGIN_REJECTED", "Use a same-origin client.")
            if gate and product_request and request.url.path != _SESSION_PATH:
                owner = gate.owner(request.cookies.get(cookie, ""))
                if owner is None:
                    raise _session_required()
                request.state.owner = owner
            response = await call_next(request)
        except ApiError as error:
            response = _error(error)
        except Exception:
            response = _error(
                ApiError(500, "INTERNAL_ERROR", "Unexpected processing failure.")
            )
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        if public_host and host.lower() == public_host:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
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

    @app.get(_SESSION_PATH)
    def session(request: Request) -> dict[str, bool | str | None]:
        active = (
            gate is not None and gate.owner(request.cookies.get(cookie, "")) is not None
        )
        return {
            "required": gate is not None,
            "email": gate.email if active and gate else None,
        }

    @app.post(_SESSION_PATH)
    async def login(request: Request, response: Response) -> dict[str, str]:
        if gate is None:
            raise ApiError(404, "NOT_FOUND", "Sign-in is disabled.")
        payload = await _body(request, 8 * 1024, "application/json")
        try:
            login_data = _Login.model_validate_json(payload)
            password = login_data.password.get_secret_value()
            if len(password.encode()) > 1024:
                raise ValueError("Password exceeds its byte budget.")
        except ValueError:
            raise ApiError(422, "INVALID_REQUEST", "Invalid sign-in request.") from None
        token = await run_in_threadpool(
            gate.sign_in, login_data.email, password, request.cookies.get(cookie, "")
        )
        response.set_cookie(
            cookie,
            token,
            max_age=SESSION_SECONDS,
            secure=public_origin is not None,
            httponly=True,
            samesite="strict",
        )
        return {"email": gate.email}

    @app.delete(_SESSION_PATH, status_code=204)
    def logout(request: Request) -> Response:
        response = Response(status_code=204)
        if gate:
            gate.sign_out(request.cookies.get(cookie, ""))
            jobs.purge()
            response.delete_cookie(
                cookie,
                secure=public_origin is not None,
                httponly=True,
                samesite="strict",
            )
        return response

    def workspace_key(
        request: Request,
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    ) -> str:
        return state.authenticate(
            credentials.credentials if credentials else "",
            owner=request.state.owner if gate else None,
        )

    @app.post("/v1/workspaces", status_code=201)
    def new_workspace(request: Request) -> WorkspaceAccess:
        return gate.create_workspace(request.state.owner) if gate else state.create()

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

    @app.get("/v1/jobs/{identifier}/assets/{region_id}")
    def asset(
        key: Annotated[str, Depends(workspace_key)], identifier: UUID, region_id: UUID
    ) -> Response:
        return Response(
            jobs.asset(key, identifier, region_id),
            media_type="image/svg+xml",
            headers={
                "Content-Disposition": f'attachment; filename="logo-{region_id}.svg"',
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
                "content": {
                    "application/pdf": {},
                    "image/png": {},
                    "image/svg+xml": {},
                    "image/tiff": {},
                    "image/webp": {},
                }
            }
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
                "tiff": "image/tiff",
                "webp": "image/webp",
            }[layout.format],
            headers={
                "Content-Disposition": f'attachment; filename="logo-{region_id}-{layout.width_mm}x{layout.height_mm}mm.{layout.format}"',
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

        app.mount("/_next/static", StaticFiles(directory=editor / "_next" / "static"))

    return app


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--port", type=int, default=8765, choices=range(1, 65536), metavar="PORT"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--ttl-seconds", type=int, default=3600)
    parser.add_argument("--editor", type=Path, metavar="DIRECTORY")
    args = parser.parse_args(argv)
    if args.ttl_seconds < 1:
        parser.error("--ttl-seconds must be positive")
    try:
        access = AccessSettings.from_env(environ)
        if args.host not in {"127.0.0.1", "localhost"} and (
            not access or not access.public_origin
        ):
            raise ValueError(
                "A non-loopback bind requires VECTORIZATION_PUBLIC_ORIGIN and sign-in credentials."
            )
        app = create_app(
            registry=Registry(ttl_seconds=args.ttl_seconds),
            editor=args.editor,
            access=access,
        )
    except ValueError as error:
        parser.error(str(error))
    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        proxy_headers=False,
        access_log=False,
        limit_concurrency=32,
    )
