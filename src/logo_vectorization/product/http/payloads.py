"""Bounded request decoding and binary download responses."""

from asyncio import timeout

from fastapi import Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ValidationError
from starlette.requests import ClientDisconnect

from ..application.errors import ApiError

JSON_LIMIT = 128 * 1024


async def read_body(request: Request, maximum: int, media_type: str) -> bytes:
    if (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
        != media_type
    ):
        raise ApiError(415, "MEDIA_TYPE", f"Use {media_type}.")
    length = request.headers.get("content-length")
    if length is not None:
        if not length.isascii() or not length.isdecimal() or len(length) > 18:
            raise ApiError(422, "INVALID_REQUEST", "Invalid content length.")
        if int(length) > maximum:
            raise ApiError(413, "LIMIT_EXCEEDED", "Request exceeds its byte budget.")
    data = bytearray()
    try:
        async with timeout(15):
            async for chunk in request.stream():
                if len(data) + len(chunk) > maximum:
                    raise ApiError(
                        413, "LIMIT_EXCEEDED", "Request exceeds its byte budget."
                    )
                data.extend(chunk)
    except TimeoutError:
        raise ApiError(408, "TIMEOUT", "Request body timed out.") from None
    except ClientDisconnect:
        raise ApiError(
            400, "INVALID_REQUEST", "Request body was interrupted."
        ) from None
    return bytes(data)


async def read_model[T: BaseModel](
    request: Request, model: type[T], message: str, *, maximum: int = JSON_LIMIT
) -> T:
    raw = await read_body(request, maximum, "application/json")
    try:
        return model.model_validate_json(raw)
    except ValidationError:
        raise ApiError(422, "INVALID_REQUEST", message) from None


def download(
    payload: bytes, *, media_type: str, headers: dict[str, str] | None = None
) -> Response:
    # Chunked transfer lets the Vercel gateway stream large exports.
    if len(payload) < 4 * 1024**2:
        return Response(payload, media_type=media_type, headers=headers)
    step = 256 * 1024
    return StreamingResponse(
        (payload[i : i + step] for i in range(0, len(payload), step)),
        media_type=media_type,
        headers=headers,
    )
