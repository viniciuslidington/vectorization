"""FastAPI router for /v2/exports and /v2/exports/{id} (SPEC-16 DLV-01..04)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from ..identity.models import User
from ..identity.service import require_user
from ..platform.errors import ErrorEnvelopeModel
from .models import ExportCreateRequest, ExportView
from .service import DeliveryService


def build_delivery_router(service: DeliveryService) -> APIRouter:
    """Build the /v2 delivery/exports router."""
    router = APIRouter(
        prefix="/v2",
        responses={
            401: {"model": ErrorEnvelopeModel},
            402: {"model": ErrorEnvelopeModel},
            403: {"model": ErrorEnvelopeModel},
            404: {"model": ErrorEnvelopeModel},
            409: {"model": ErrorEnvelopeModel},
            422: {"model": ErrorEnvelopeModel},
            503: {"model": ErrorEnvelopeModel},
        },
    )

    @router.post(
        "/exports",
        response_model=ExportView,
        responses={
            200: {"model": ExportView},
            202: {"model": ExportView},
        },
        tags=["exports"],
    )
    async def create_export(
        payload: ExportCreateRequest,
        user: Annotated[User, Depends(require_user)],
        idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    ) -> JSONResponse:
        view, is_sync_ready = await run_in_threadpool(
            service.create_export,
            user=user,
            request=payload,
            idempotency_key=idempotency_key,
        )
        return JSONResponse(
            content=view.model_dump(mode="json"),
            status_code=200 if is_sync_ready else 202,
        )

    @router.get(
        "/exports/{export_id}",
        response_model=ExportView,
        tags=["exports"],
    )
    def get_export(
        export_id: UUID,
        user: Annotated[User, Depends(require_user)],
    ) -> ExportView:
        return service.get_export(user=user, export_id=export_id)

    return router
