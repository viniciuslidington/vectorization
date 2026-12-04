"""Delivery of approved vector assets, bundles and print layouts."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.concurrency import run_in_threadpool

from ..application.exports import ExportAssets
from ..application.ports import JobQueue
from ..contracts import OUTLINE_SUFFIX, ErrorEnvelope, PrintRequest
from .access import WorkspaceAuth
from .payloads import download, read_model


def build_router(
    jobs: JobQueue, exports: ExportAssets, workspace_key: WorkspaceAuth
) -> APIRouter:
    router = APIRouter()

    @router.get(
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
        svg, outline = await run_in_threadpool(
            exports.svg,
            key,
            identifier,
            region_id,
            request.query_params.getlist("outline"),
        )
        return download(
            svg,
            media_type="image/svg+xml",
            headers={
                "Content-Disposition": f'attachment; filename="logo-{region_id}{OUTLINE_SUFFIX[outline]}.svg"',
                "Content-Security-Policy": "sandbox; default-src 'none'",
            },
        )

    @router.get("/v1/jobs/{identifier}/bundle")
    def bundle(
        key: Annotated[str, Depends(workspace_key)], identifier: UUID
    ) -> Response:
        return download(
            jobs.bundle(key, identifier),
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="logo-job-{identifier}.zip"'
            },
        )

    @router.get(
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
        pdf = await run_in_threadpool(
            exports.job_pdf, key, identifier, width_mm, height_mm
        )
        return download(
            pdf,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="logos-{identifier}.pdf"',
                "Content-Security-Policy": "sandbox; default-src 'none'",
            },
        )

    @router.post(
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
        output, layout = await exports.print_asset(
            key,
            identifier,
            region_id,
            lambda: read_model(
                request, PrintRequest, "Invalid print settings.", maximum=1024
            ),
        )
        return download(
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

    return router
