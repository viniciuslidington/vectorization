"""Delivery of approved vector assets, bundles and print layouts."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.concurrency import run_in_threadpool

from ...core import Config
from ..contracts import OUTLINE_SUFFIX, ErrorEnvelope, PrintRequest
from ..database import DbJobs
from ..jobs import Jobs
from ..printing import render_job_pdf, render_outline, render_print
from ..state import ApiError
from .access import WorkspaceAuth
from .payloads import download, read_model


def build_router(
    jobs: Jobs | DbJobs, effective: Config, workspace_key: WorkspaceAuth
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
        svg = await run_in_threadpool(jobs.asset, key, identifier, region_id)
        options = request.query_params.getlist("outline")
        if len(options) > 1:
            raise ApiError(422, "INVALID_REQUEST", "Specify one outline style.")
        option = options[0] if options else "none"
        outline = next((style for style in OUTLINE_SUFFIX if style == option), None)
        if outline is None:
            raise ApiError(422, "INVALID_REQUEST", "Invalid outline style.")
        if outline != "none":
            svg = await run_in_threadpool(render_outline, svg, outline, effective)
            await run_in_threadpool(jobs.asset, key, identifier, region_id)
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
        svgs = await run_in_threadpool(jobs.pdf_assets, key, identifier)
        if (width_mm is None) != (height_mm is None):
            raise ApiError(422, "INVALID_REQUEST", "Specify both page dimensions.")
        pdf = await run_in_threadpool(
            render_job_pdf, svgs, effective, width_mm or 210, height_mm or 297
        )
        await run_in_threadpool(jobs.status, key, identifier)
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
        svg = await run_in_threadpool(jobs.asset, key, identifier, region_id)
        layout = await read_model(
            request, PrintRequest, "Invalid print settings.", maximum=1024
        )
        output = await run_in_threadpool(render_print, svg, layout, effective)
        await run_in_threadpool(jobs.asset, key, identifier, region_id)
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
