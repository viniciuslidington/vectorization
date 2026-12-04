"""Document uploads, previews and editable selections."""

from collections.abc import Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.concurrency import run_in_threadpool

from ..application.documents import UploadDocument
from ..application.ports import ChunkStore, DocumentStore
from ..contracts import DocumentView, Selection, SelectionWrite
from .access import WorkspaceAuth
from .payloads import download, read_body, read_model


def build_router(
    state: DocumentStore,
    upload_document: UploadDocument,
    workspace_key: WorkspaceAuth,
    *,
    max_input_bytes: int,
    chunk_bytes: int,
    chunks: ChunkStore | None = None,
    after_delete: Callable[[], None] | None = None,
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
        return await upload_document(
            key, lambda: read_body(request, max_input_bytes, "application/octet-stream")
        )

    if chunks is not None:
        shared = chunks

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
            data = await read_body(request, chunk_bytes, "application/octet-stream")
            await run_in_threadpool(
                shared.put_chunk,
                key,
                identifier,
                index,
                data,
                max_input_bytes,
            )
            return Response(status_code=204)

        @router.post("/v1/uploads/{identifier}/complete", status_code=201)
        def complete_upload(
            key: Annotated[str, Depends(workspace_key)],
            identifier: UUID,
            parts: Annotated[int, Query(ge=1)],
        ) -> DocumentView:
            return upload_document.complete(shared, key, identifier, parts)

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
        if after_delete is not None:
            after_delete()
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
