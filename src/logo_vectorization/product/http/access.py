"""Workspace bearer authentication and browser session endpoints."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ..application.errors import ApiError
from ..application.ports import WorkspaceStore
from ..auth import HostedSessions, LoginRequest
from ..contracts import WorkspaceAccess
from .payloads import read_model

_bearer = HTTPBearer(auto_error=False)


@dataclass(eq=False)
class WorkspaceAuth:
    registry: WorkspaceStore

    def __call__(
        self,
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    ) -> str:
        return self.registry.authenticate(
            credentials.credentials if credentials else ""
        )


def build_router(
    sessions: HostedSessions | None,
    state: WorkspaceStore,
    workspace_key: WorkspaceAuth,
    *,
    after_revoke: Callable[[], None] | None = None,
) -> APIRouter:
    router = APIRouter()

    @router.get("/v1/auth/session", include_in_schema=False)
    async def auth_session(request: Request) -> dict[str, str | bool]:
        if sessions is None:
            return {"mode": "local", "authenticated": True}
        return {
            "mode": "hosted",
            "authenticated": await run_in_threadpool(sessions.authenticated, request),
        }

    if sessions is not None:

        @router.get("/healthz", include_in_schema=False)
        async def health() -> dict[str, str]:
            return {"status": "ok"}

        @router.post("/v1/auth/login", include_in_schema=False)
        async def login(request: Request) -> Response:
            credentials = await read_model(
                request, LoginRequest, "Provide an access key.", maximum=1024
            )
            if not sessions.accepts(credentials.access_key):
                raise ApiError(401, "INVALID_ACCESS_KEY", "Invalid access key.")
            response = Response(status_code=204)
            await run_in_threadpool(sessions.start, request, response)
            return response

        @router.post("/v1/auth/logout", include_in_schema=False)
        async def logout(request: Request) -> Response:
            response = Response(status_code=204)
            await run_in_threadpool(sessions.end, request, response)
            return response

    @router.post("/v1/workspaces", status_code=201)
    def new_workspace() -> WorkspaceAccess:
        return state.create()

    @router.delete("/v1/workspace", status_code=204)
    def revoke_workspace(key: Annotated[str, Depends(workspace_key)]) -> Response:
        state.revoke(key)
        if after_revoke is not None:
            after_revoke()
        return Response(status_code=204)

    return router
