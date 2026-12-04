"""Submission, progress and cancellation of vectorization jobs."""

from collections.abc import Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.concurrency import run_in_threadpool

from ..application.ports import JobQueue
from ..contracts import JobStart, JobView
from .access import WorkspaceAuth
from .payloads import read_model


def build_router(
    jobs: JobQueue,
    workspace_key: WorkspaceAuth,
    *,
    advance: Callable[[str, UUID], bool] | None = None,
) -> APIRouter:
    router = APIRouter()

    @router.post(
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
        start = await read_model(
            request, JobStart, "Request does not match the job contract."
        )
        return await run_in_threadpool(
            jobs.start, key, identifier, start.selection_revision, idempotency_key
        )

    @router.get("/v1/jobs/{identifier}")
    def job_status(
        key: Annotated[str, Depends(workspace_key)], identifier: UUID
    ) -> JobView:
        return jobs.status(key, identifier)

    @router.post("/v1/jobs/{identifier}/cancel")
    def cancel_job(
        key: Annotated[str, Depends(workspace_key)], identifier: UUID
    ) -> JobView:
        return jobs.cancel(key, identifier)

    @router.delete("/v1/jobs/{identifier}", status_code=204)
    def delete_job(
        key: Annotated[str, Depends(workspace_key)], identifier: UUID
    ) -> Response:
        jobs.delete(key, identifier)
        return Response(status_code=204)

    if advance is not None:
        advance_queue = advance

        @router.post("/v1/jobs/{identifier}/advance")
        def advance_job(
            key: Annotated[str, Depends(workspace_key)], identifier: UUID
        ) -> JobView:
            advance_queue(key, identifier)
            return jobs.status(key, identifier)

    return router
