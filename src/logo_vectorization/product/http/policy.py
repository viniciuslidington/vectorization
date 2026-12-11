"""Origin and session checks and public HTTP error responses."""

from collections.abc import Awaitable, Callable
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from ...core import ErrorCode, StageError
from ..application.errors import ApiError
from ..auth import HostedSessions
from ..platform.http import is_v2_or_health_path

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


def install(
    app: FastAPI,
    *,
    hosts: list[str],
    public_origin: str | None,
    sessions: HostedSessions | None,
    editor: Path | None,
) -> None:
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=hosts,
        www_redirect=False,
    )

    @app.middleware("http")
    async def request_boundary(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if is_v2_or_health_path(request.url.path):
            return await call_next(request)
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
            and not await run_in_threadpool(sessions.authenticated, request)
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
