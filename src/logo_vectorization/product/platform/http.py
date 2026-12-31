"""HTTP platform policies: CORS, Origin allowlist, CSRF presence, request-id, and JSON logging."""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from time import monotonic
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from starlette.staticfiles import StaticFiles

from .errors import AppError, app_error_response
from .observability import get_product_logger, log_structured

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{8,64}$")

_CSRF_EXEMPT_V2_PATHS = frozenset(
    {
        "/v2/auth/register",
        "/v2/auth/login",
        "/v2/auth/password/forgot",
        "/v2/auth/password/reset",
        "/v2/auth/refresh",
        "/v2/auth/verify-email",
    }
)


def is_v2_or_health_path(path: str) -> bool:
    """Return True when the request targets /v2/* or health endpoints."""
    return path == "/v2" or path.startswith("/v2/") or path in {"/healthz", "/readyz"}


def extract_client_ip(request: Request) -> str | None:
    """Extract client IP from X-Forwarded-For or connection peer."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",", 1)[0].strip()
    if request.client is not None:
        return request.client.host
    return None


def _resolve_request_id(request: Request) -> str:
    incoming = request.headers.get("x-request-id", "").strip()
    if incoming and _REQUEST_ID_RE.fullmatch(incoming) is not None:
        return incoming
    return uuid4().hex


def install_v2_cors(
    app: FastAPI,
    *,
    allow_origins: Sequence[str],
    preview_origin_regex: str | None = None,
) -> None:
    """Install CORSMiddleware for /v2 according to SPEC-13 AUTH-12."""
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(allow_origins),
        allow_origin_regex=preview_origin_regex,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=[
            "Content-Type",
            "X-CSRF-Token",
            "Idempotency-Key",
            "X-Filename",
        ],
        max_age=600,
    )


def install_v2_boundary(
    app: FastAPI,
    *,
    allow_origins: Sequence[str],
    preview_origin_regex: str | None = None,
    logger: logging.Logger | None = None,
) -> None:
    """Install /v2 request-id, Origin/CSRF boundary, error handling, and JSON logging."""
    exact_origins = frozenset(allow_origins)
    regex_compiled = re.compile(preview_origin_regex) if preview_origin_regex else None
    app_logger = logger or get_product_logger()

    def _origin_allowed(origin: str | None) -> bool:
        if not origin:
            return False
        if origin in exact_origins:
            return True
        if regex_compiled is not None and regex_compiled.fullmatch(origin) is not None:
            return True
        return False

    @app.middleware("http")
    async def v2_request_boundary(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if not is_v2_or_health_path(request.url.path):
            return await call_next(request)

        request_id = _resolve_request_id(request)
        request.state.request_id = request_id
        request.state.pseudonym_user_id = None
        request.state.job_id = None
        start = monotonic()
        response: Response

        try:
            if (
                request.url.path.startswith("/v2/")
                and request.method not in _SAFE_METHODS
            ):
                origin = request.headers.get("origin")
                if not _origin_allowed(origin):
                    response = app_error_response(
                        AppError(
                            403,
                            "ORIGIN_REJECTED",
                            "Origem da requisição não permitida.",
                        ),
                        request_id=request_id,
                    )
                elif _requires_csrf_header(request):
                    response = app_error_response(
                        AppError(
                            403,
                            "CSRF_REJECTED",
                            "Token CSRF ausente.",
                        ),
                        request_id=request_id,
                    )
                else:
                    response = await call_next(request)
            else:
                response = await call_next(request)
        except AppError as exc:
            response = app_error_response(exc, request_id=request_id)
        except Exception:
            log_structured(
                app_logger,
                logging.ERROR,
                "http.unhandled_error",
                request_id=request_id,
                user_id=getattr(request.state, "pseudonym_user_id", None),
                method=request.method,
                route=_route_label(request),
                status=500,
                job_id=getattr(request.state, "job_id", None),
            )
            response = app_error_response(
                AppError(
                    500,
                    "INTERNAL_ERROR",
                    "Erro interno inesperado.",
                ),
                request_id=request_id,
            )

        latency_ms = round((monotonic() - start) * 1000.0, 2)
        response.headers["X-Request-ID"] = request_id
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

        log_structured(
            app_logger,
            logging.INFO,
            "http.request",
            request_id=request_id,
            user_id=getattr(request.state, "pseudonym_user_id", None),
            method=request.method,
            route=_route_label(request),
            status=response.status_code,
            latency_ms=latency_ms,
            job_id=getattr(request.state, "job_id", None),
        )
        return response

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, error: AppError) -> Response:
        request_id = getattr(request.state, "request_id", None)
        return app_error_response(error, request_id=request_id)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, _: RequestValidationError
    ) -> Response:
        request_id = getattr(request.state, "request_id", None)
        return app_error_response(
            AppError(422, "INVALID_REQUEST", "Requisição fora do contrato da API."),
            request_id=request_id,
        )


_EDITOR_POLICY = (
    "default-src 'self'; script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; "
    "object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
)


def mount_editor(app: FastAPI, editor: Path) -> None:
    """Serve the optional static editor export for local/single-container setups."""
    app.mount("/_next/static", StaticFiles(directory=editor / "_next" / "static"))

    # Only the exported files are reachable, each under the URL the frontend links:
    # pages without ".html", and navigation payloads and icons under their own name.
    exported: dict[str, Path] = {}
    for file in editor.rglob("*"):
        name = file.relative_to(editor).as_posix()
        if name.startswith("_next/") or not file.is_file():
            continue
        exported["" if name == "index.html" else name.removesuffix(".html")] = file

    # Registered after the API routes, which therefore keep precedence.
    @app.get("/{path:path}", include_in_schema=False)
    def editor_file(path: str) -> FileResponse:
        file = exported.get(path)
        if file is None:
            raise HTTPException(status_code=404)
        headers = (
            {"Content-Security-Policy": _EDITOR_POLICY}
            if file.suffix == ".html"
            else None
        )
        return FileResponse(file, headers=headers)


def _requires_csrf_header(request: Request) -> bool:
    path = request.url.path
    if path in _CSRF_EXEMPT_V2_PATHS:
        return False
    if path == "/v2/auth/logout" and not (
        request.cookies.get("__Host-vz_at") or request.cookies.get("__Secure-vz_rt")
    ):
        return False
    return not request.headers.get("x-csrf-token", "").strip()


def _route_label(request: Request) -> str:
    route = request.scope.get("route")
    path_template = getattr(route, "path", None)
    if isinstance(path_template, str) and path_template:
        return path_template
    return request.url.path
