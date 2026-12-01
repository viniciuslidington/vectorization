"""Document uploads, previews and editable selections."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.concurrency import run_in_threadpool

from ...core import Config
from .. import inspection
from ..contracts import DocumentView, Selection, SelectionWrite
from ..database import CHUNK_BYTES, DbJobs, DbRegistry
from ..jobs import Jobs
from ..state import Registry
from .access import WorkspaceAuth
from .payloads import download, read_body, read_model


def build_router(
    state: Registry | DbRegistry,
    jobs: Jobs | DbJobs,
    effective: Config,
    workspace_key: WorkspaceAuth,
) -> APIRouter:
    router = APIRouter()

    @router.post(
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
        if isinstance(state, DbRegistry):
            slot = await run_in_threadpool(state.reserve_upload, key)
            try:
                data = await read_body(
                    request,
                    effective.limits.max_input_bytes,
                    "application/octet-stream",
                )
                inspected = await run_in_threadpool(
                    inspection.inspect_document, data, effective
                )
                return await run_in_threadpool(
                    state.add, key, inspected, upload_id=slot
                )
            finally:
                await run_in_threadpool(state.discard_upload, key, slot)
        with state.upload_slot(key):
            data = await read_body(
                request, effective.limits.max_input_bytes, "application/octet-stream"
            )
            inspected = await run_in_threadpool(
                inspection.inspect_document, data, effective
            )
            return state.add(key, inspected)

    if isinstance(state, DbRegistry):
        shared = state

        @router.post("/v1/uploads", status_code=201)
        def reserve_upload(
            key: Annotated[str, Depends(workspace_key)],
        ) -> dict[str, UUID]:
            return {"id": shared.reserve_upload(key)}

        @router.put("/v1/uploads/{identifier}/parts/{index}", status_code=204)
        async def upload_part(
            key: Annotated[str, Depends(workspace_key)],
            identifier: UUID,
            index: int,
            request: Request,
        ) -> Response:
            data = await read_body(request, CHUNK_BYTES, "application/octet-stream")
            await run_in_threadpool(
                shared.put_chunk,
                key,
                identifier,
                index,
                data,
                effective.limits.max_input_bytes,
            )
            return Response(status_code=204)

        @router.post("/v1/uploads/{identifier}/complete", status_code=201)
        def complete_upload(
            key: Annotated[str, Depends(workspace_key)],
            identifier: UUID,
            parts: Annotated[int, Query(ge=1)],
        ) -> DocumentView:
            return shared.complete_upload(
                key,
                identifier,
                parts,
                lambda data: inspection.inspect_document(data, effective),
            )

        @router.delete("/v1/uploads/{identifier}", status_code=204)
        def discard_upload(
            key: Annotated[str, Depends(workspace_key)], identifier: UUID
        ) -> Response:
            shared.discard_upload(key, identifier)
            return Response(status_code=204)

    @router.get("/v1/documents/{identifier}")
    def document(
        key: Annotated[str, Depends(workspace_key)], identifier: UUID
    ) -> DocumentView:
        return state.document(key, identifier)

    @router.delete("/v1/documents/{identifier}", status_code=204)
    def delete_document(
        key: Annotated[str, Depends(workspace_key)], identifier: UUID
    ) -> Response:
        state.delete(key, identifier)
        if isinstance(jobs, Jobs):
            jobs.purge()
        return Response(status_code=204)

    @router.get("/v1/documents/{identifier}/pages/{index}/preview")
    def preview(
        key: Annotated[str, Depends(workspace_key)], identifier: UUID, index: int
    ) -> Response:
        return download(state.preview(key, identifier, index), media_type="image/png")

    @router.put(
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
        edit = await read_model(
            request, SelectionWrite, "Request does not match the selection contract."
        )
        return await run_in_threadpool(state.edit, key, identifier, edit)

    return router
