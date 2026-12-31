"""FastAPI routers for /v2/jobs* and /v2/metrics (SPEC-16 PROC-01..08)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import JSONResponse

from ..identity.models import User
from ..identity.service import require_user
from ..platform.errors import ErrorEnvelopeModel
from .models import (
    JobCreateRequest,
    JobDetailView,
    PaginatedJobs,
    compute_job_etag,
)
from .service import ProcessingService


def _etag_matches(if_none_match: str | None, current_etag: str) -> bool:
    if not if_none_match:
        return False
    raw = if_none_match.strip()
    if raw == "*":
        return True
    candidates = [item.strip() for item in raw.split(",") if item.strip()]
    stripped_current = current_etag.removeprefix("W/").strip()
    for candidate in candidates:
        normalized = candidate.removeprefix("W/").strip()
        if normalized == stripped_current or normalized == current_etag:
            return True
    return False


def build_processing_router(service: ProcessingService) -> APIRouter:
    """Build the /v2 processing queue and metrics router."""
    router = APIRouter(
        responses={
            401: {"model": ErrorEnvelopeModel},
            402: {"model": ErrorEnvelopeModel},
            403: {"model": ErrorEnvelopeModel},
            404: {"model": ErrorEnvelopeModel},
            409: {"model": ErrorEnvelopeModel},
            422: {"model": ErrorEnvelopeModel},
            429: {"model": ErrorEnvelopeModel},
        },
    )

    @router.post(
        "/v2/jobs",
        response_model=JobDetailView,
        status_code=202,
        tags=["jobs"],
    )
    def create_job(
        payload: JobCreateRequest,
        request: Request,
        user: Annotated[User, Depends(require_user)],
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> JobDetailView:
        job = service.create_job(
            user=user,
            document_id=payload.document_id,
            revision=payload.revision,
            idempotency_key=idempotency_key,
        )
        request.state.job_id = str(job.id)
        return job

    @router.get("/v2/jobs", response_model=PaginatedJobs, tags=["jobs"])
    def list_jobs(
        user: Annotated[User, Depends(require_user)],
        document_id: UUID | None = None,
        cursor: str | None = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 24,
    ) -> PaginatedJobs:
        return service.list_jobs(
            user=user,
            document_id=document_id,
            cursor=cursor,
            limit=limit,
        )

    @router.get(
        "/v2/jobs/{job_id}",
        response_model=JobDetailView,
        responses={304: {"description": "Not Modified"}},
        tags=["jobs"],
    )
    def get_job(
        job_id: UUID,
        request: Request,
        response: Response,
        user: Annotated[User, Depends(require_user)],
        if_none_match: Annotated[str | None, Header(alias="If-None-Match")] = None,
    ) -> Response:
        request.state.job_id = str(job_id)
        job = service.get_job(user=user, job_id=job_id)
        etag = compute_job_etag(job)
        if _etag_matches(if_none_match, etag):
            return Response(status_code=304, headers={"ETag": etag})
        return JSONResponse(
            content=job.model_dump(mode="json"),
            status_code=200,
            headers={"ETag": etag},
        )

    @router.post(
        "/v2/jobs/{job_id}/cancel",
        response_model=JobDetailView,
        tags=["jobs"],
    )
    def cancel_job(
        job_id: UUID,
        request: Request,
        response: Response,
        user: Annotated[User, Depends(require_user)],
    ) -> JobDetailView:
        request.state.job_id = str(job_id)
        job = service.cancel_job(user=user, job_id=job_id)
        response.headers["ETag"] = compute_job_etag(job)
        return job

    @router.get("/v2/metrics", tags=["observability"])
    def v2_metrics() -> Response:
        return Response(
            content=service.render_prometheus_metrics(),
            media_type="text/plain; version=0.0.4; charset=utf-8",
        )

    @router.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        return Response(
            content=service.render_prometheus_metrics(),
            media_type="text/plain; version=0.0.4; charset=utf-8",
        )

    return router
