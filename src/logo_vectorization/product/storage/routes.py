"""Local dev/test HTTP endpoint for MemoryBlobStore and FsBlobStore signed URLs."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request, Response

from ._signing import LocalUrlSigner
from .fs import FsBlobStore
from .memory import MemoryBlobStore
from .models import BlobNotFoundError, BlobStore


def build_dev_storage_router(blob_store: BlobStore) -> APIRouter:
    """Expose `/_dev/storage` for HMAC-signed local URLs in dev/test only."""
    router = APIRouter(include_in_schema=False)

    @router.get("/_dev/storage")
    def get_signed_object(token: str = Query(...)) -> Response:
        if not isinstance(blob_store, (MemoryBlobStore, FsBlobStore)):
            return Response(status_code=404)
        try:
            payload = blob_store.verify_signed_token(token)
        except ValueError:
            return Response(status_code=403)
        if payload.op != "GET":
            return Response(status_code=403)
        try:
            data, meta = blob_store.get_with_metadata(payload.key)
        except BlobNotFoundError:
            return Response(status_code=404)
        content_type = payload.content_type or meta.content_type
        disposition = LocalUrlSigner.content_disposition_for(payload)
        return Response(
            content=data,
            media_type=content_type,
            headers={
                "Content-Disposition": disposition,
                "Cache-Control": "no-store",
            },
        )

    @router.put("/_dev/storage")
    async def put_signed_object(request: Request, token: str = Query(...)) -> Response:
        if not isinstance(blob_store, (MemoryBlobStore, FsBlobStore)):
            return Response(status_code=404)
        try:
            payload = blob_store.verify_signed_token(token)
        except ValueError:
            return Response(status_code=403)
        if payload.op != "PUT":
            return Response(status_code=403)
        body = await request.body()
        if payload.content_length is not None and len(body) != payload.content_length:
            return Response(status_code=403)
        content_type = (
            request.headers.get("content-type")
            or payload.content_type
            or "application/octet-stream"
        )
        blob_store.put_raw(payload.key, body, content_type=content_type)
        return Response(status_code=200)

    return router
