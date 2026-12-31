"""FastAPI routers for /v2/projects, /v2/uploads, /v2/documents, and /v2/assets."""

from __future__ import annotations

from asyncio import timeout
from typing import Annotated
from urllib.parse import unquote
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse
from starlette.requests import ClientDisconnect

from ..identity.models import User
from ..identity.service import require_user
from ..platform.errors import AppError, ErrorEnvelopeModel
from .inspection import MAX_DIRECT_UPLOAD_BYTES
from .models import (
    AssetDetail,
    AssetUpdateRequest,
    DocumentDetailView,
    PaginatedAssets,
    PaginatedProjects,
    ProjectCreateRequest,
    ProjectDetail,
    ProjectSummary,
    ProjectUpdateRequest,
    SelectionHistoryView,
    SelectionV2,
    SelectionWriteV2,
    UploadCreateRequest,
    UploadCreateResponse,
)
from .service import LibraryService

_ACCEPTED_BINARY_MEDIA_TYPES = frozenset(
    {
        "application/octet-stream",
        "application/pdf",
        "image/png",
        "image/jpeg",
        "image/webp",
    }
)


async def _read_direct_upload_body(request: Request) -> bytes:
    media_type = (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
    )
    if media_type and media_type not in _ACCEPTED_BINARY_MEDIA_TYPES:
        raise AppError(
            415,
            "MEDIA_TYPE",
            "Use application/octet-stream ou o tipo MIME da imagem/PDF.",
        )
    length_raw = request.headers.get("content-length")
    if length_raw is not None:
        if (
            not length_raw.isascii()
            or not length_raw.isdecimal()
            or len(length_raw) > 18
        ):
            raise AppError(422, "INVALID_REQUEST", "Content-Length inválido.")
        if int(length_raw) > MAX_DIRECT_UPLOAD_BYTES:
            raise AppError(
                413,
                "LIMIT_EXCEEDED",
                "Envio direto limitado a 4 MiB; utilize /v2/uploads para arquivos maiores.",
            )
    data = bytearray()
    try:
        async with timeout(20):
            async for chunk in request.stream():
                if len(data) + len(chunk) > MAX_DIRECT_UPLOAD_BYTES:
                    raise AppError(
                        413,
                        "LIMIT_EXCEEDED",
                        "Envio direto limitado a 4 MiB; utilize /v2/uploads para arquivos maiores.",
                    )
                data.extend(chunk)
    except TimeoutError:
        raise AppError(408, "TIMEOUT", "Tempo limite de envio excedido.") from None
    except ClientDisconnect:
        raise AppError(
            400, "INVALID_REQUEST", "Envio interrompido pelo cliente."
        ) from None
    return bytes(data)


def build_library_router(service: LibraryService) -> APIRouter:
    """Build the /v2 library router bound to `service`."""
    router = APIRouter(
        prefix="/v2",
        responses={
            401: {"model": ErrorEnvelopeModel},
            402: {"model": ErrorEnvelopeModel},
            403: {"model": ErrorEnvelopeModel},
            404: {"model": ErrorEnvelopeModel},
            409: {"model": ErrorEnvelopeModel},
            413: {"model": ErrorEnvelopeModel},
            422: {"model": ErrorEnvelopeModel},
            429: {"model": ErrorEnvelopeModel},
        },
    )

    # ---- Projects (LIB-02) ----

    @router.get("/projects", response_model=PaginatedProjects, tags=["projects"])
    def list_projects(
        user: Annotated[User, Depends(require_user)],
        cursor: str | None = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 24,
        q: str | None = None,
    ) -> PaginatedProjects:
        return service.list_projects(user=user, cursor=cursor, limit=limit, q=q)

    @router.post(
        "/projects",
        response_model=ProjectSummary,
        status_code=201,
        tags=["projects"],
    )
    def create_project(
        payload: ProjectCreateRequest,
        user: Annotated[User, Depends(require_user)],
    ) -> ProjectSummary:
        return service.create_project(user=user, name=payload.name)

    @router.get(
        "/projects/{project_id}", response_model=ProjectDetail, tags=["projects"]
    )
    def get_project(
        project_id: UUID,
        user: Annotated[User, Depends(require_user)],
    ) -> ProjectDetail:
        return service.get_project(user=user, project_id=project_id)

    @router.patch(
        "/projects/{project_id}",
        response_model=ProjectSummary,
        tags=["projects"],
    )
    def update_project(
        project_id: UUID,
        payload: ProjectUpdateRequest,
        user: Annotated[User, Depends(require_user)],
    ) -> ProjectSummary:
        return service.update_project(
            user=user, project_id=project_id, name=payload.name
        )

    @router.delete("/projects/{project_id}", status_code=204, tags=["projects"])
    def delete_project(
        project_id: UUID,
        user: Annotated[User, Depends(require_user)],
    ) -> Response:
        service.delete_project(user=user, project_id=project_id)
        return Response(status_code=204)

    # ---- Documents & Uploads (LIB-03) ----

    @router.post(
        "/projects/{project_id}/documents",
        response_model=DocumentDetailView,
        status_code=201,
        tags=["documents"],
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "application/octet-stream": {
                        "schema": {"type": "string", "format": "binary"}
                    }
                },
            }
        },
    )
    async def upload_project_document(
        project_id: UUID,
        request: Request,
        user: Annotated[User, Depends(require_user)],
    ) -> DocumentDetailView:
        # Check project ownership before reading large payloads to enforce 404 isolation
        await run_in_threadpool(service.get_project, user=user, project_id=project_id)
        data = await _read_direct_upload_body(request)
        raw_filename = request.headers.get("x-filename")
        filename = unquote(raw_filename) if raw_filename else None
        return await run_in_threadpool(
            service.upload_direct_document,
            user=user,
            project_id=project_id,
            data=data,
            filename=filename,
        )

    @router.post(
        "/uploads",
        response_model=UploadCreateResponse,
        status_code=201,
        tags=["uploads"],
    )
    def create_upload(
        payload: UploadCreateRequest,
        user: Annotated[User, Depends(require_user)],
    ) -> UploadCreateResponse:
        return service.create_presigned_upload(
            user=user,
            project_id=payload.project_id,
            size=payload.size,
            sha256=payload.sha256,
            filename=payload.filename,
        )

    @router.post(
        "/uploads/{upload_id}/complete",
        response_model=DocumentDetailView,
        status_code=201,
        tags=["uploads"],
    )
    def complete_upload(
        upload_id: UUID,
        user: Annotated[User, Depends(require_user)],
    ) -> DocumentDetailView:
        return service.complete_presigned_upload(user=user, upload_id=upload_id)

    @router.get(
        "/documents/{document_id}",
        response_model=DocumentDetailView,
        tags=["documents"],
    )
    def get_document(
        document_id: UUID,
        user: Annotated[User, Depends(require_user)],
    ) -> DocumentDetailView:
        return service.get_document(user=user, document_id=document_id)

    @router.get(
        "/documents/{document_id}/pages/{page}/preview",
        status_code=302,
        tags=["documents"],
    )
    def get_document_preview(
        document_id: UUID,
        page: int,
        user: Annotated[User, Depends(require_user)],
    ) -> Response:
        url = service.get_document_preview_url(
            user=user, document_id=document_id, page=page
        )
        return RedirectResponse(
            url=url, status_code=302, headers={"Cache-Control": "no-store"}
        )

    @router.delete("/documents/{document_id}", status_code=204, tags=["documents"])
    def delete_document(
        document_id: UUID,
        user: Annotated[User, Depends(require_user)],
    ) -> Response:
        service.delete_document(user=user, document_id=document_id)
        return Response(status_code=204)

    # ---- Selections (LIB-04) ----

    @router.get(
        "/documents/{document_id}/selection",
        response_model=SelectionV2,
        tags=["documents"],
    )
    def get_selection(
        document_id: UUID,
        user: Annotated[User, Depends(require_user)],
    ) -> SelectionV2:
        return service.get_selection(user=user, document_id=document_id)

    @router.put(
        "/documents/{document_id}/selection",
        response_model=SelectionV2,
        tags=["documents"],
    )
    def update_selection(
        document_id: UUID,
        payload: SelectionWriteV2,
        user: Annotated[User, Depends(require_user)],
    ) -> SelectionV2:
        return service.update_selection(
            user=user, document_id=document_id, request=payload
        )

    @router.get(
        "/documents/{document_id}/selection/history",
        response_model=SelectionHistoryView,
        tags=["documents"],
    )
    def get_selection_history(
        document_id: UUID,
        user: Annotated[User, Depends(require_user)],
        limit: Annotated[int, Query(ge=1, le=50)] = 20,
    ) -> SelectionHistoryView:
        return service.get_selection_history(
            user=user, document_id=document_id, limit=limit
        )

    # ---- Assets (LIB-05) ----

    @router.get("/assets", response_model=PaginatedAssets, tags=["assets"])
    def list_assets(
        user: Annotated[User, Depends(require_user)],
        project_id: UUID | None = None,
        cursor: str | None = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 24,
    ) -> PaginatedAssets:
        return service.list_assets(
            user=user, project_id=project_id, cursor=cursor, limit=limit
        )

    @router.get("/assets/{asset_id}", response_model=AssetDetail, tags=["assets"])
    def get_asset(
        asset_id: UUID,
        user: Annotated[User, Depends(require_user)],
    ) -> AssetDetail:
        return service.get_asset(user=user, asset_id=asset_id)

    @router.patch("/assets/{asset_id}", response_model=AssetDetail, tags=["assets"])
    def update_asset(
        asset_id: UUID,
        payload: AssetUpdateRequest,
        user: Annotated[User, Depends(require_user)],
    ) -> AssetDetail:
        return service.update_asset(user=user, asset_id=asset_id, name=payload.name)

    @router.delete("/assets/{asset_id}", status_code=204, tags=["assets"])
    def delete_asset(
        asset_id: UUID,
        user: Annotated[User, Depends(require_user)],
    ) -> Response:
        service.delete_asset(user=user, asset_id=asset_id)
        return Response(status_code=204)

    @router.get("/assets/{asset_id}/svg", status_code=302, tags=["assets"])
    def download_asset_svg(
        asset_id: UUID,
        user: Annotated[User, Depends(require_user)],
    ) -> Response:
        url = service.get_asset_svg_url(user=user, asset_id=asset_id)
        return RedirectResponse(
            url=url, status_code=302, headers={"Cache-Control": "no-store"}
        )

    @router.get("/assets/{asset_id}/preview", status_code=302, tags=["assets"])
    def preview_asset_svg(
        asset_id: UUID,
        user: Annotated[User, Depends(require_user)],
    ) -> Response:
        url = service.get_asset_preview_url(user=user, asset_id=asset_id)
        return RedirectResponse(
            url=url, status_code=302, headers={"Cache-Control": "no-store"}
        )

    return router
