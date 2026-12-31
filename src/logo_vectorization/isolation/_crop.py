"""Transport for lossless pixel crops from validated source artifacts."""

from collections.abc import Mapping
from dataclasses import dataclass
from subprocess import DEVNULL, TimeoutExpired, run
from tempfile import TemporaryDirectory, TemporaryFile
from typing import Protocol

from pydantic import ValidationError

from logo_vectorization._local_worker import run_worker_subprocess, worker_command
from logo_vectorization.core import (
    ArtifactRef,
    Config,
    ErrorCode,
    Frame,
    PixelBounds,
    RasterRef,
    Transform,
    digest_bytes,
)
from logo_vectorization.core._wire import Index, PositiveInt, WireModel


class IsolationArtifacts(Protocol):
    def read(self, reference: ArtifactRef, *, max_bytes: int) -> bytes: ...
    def publish(self, artifacts: Mapping[ArtifactRef, bytes]) -> None: ...


class CropError(Exception):
    def __init__(self, code: ErrorCode) -> None:
        self.code = code
        super().__init__(code.value)


class CropRequest(WireModel):
    width: PositiveInt
    height: PositiveInt
    bounds: PixelBounds
    config: Config
    page_index: Index | None = None
    image_number: Index | None = None


class CropResponse(WireModel):
    code: ErrorCode | None = None
    transparent_border: bool = False


@dataclass(frozen=True)
class Crop:
    ref: RasterRef
    data: bytes
    transparent_border: bool


def create_crop(
    store: IsolationArtifacts,
    source: ArtifactRef,
    request: CropRequest,
    display_to_page: Transform,
) -> Crop:
    limits = request.config.limits
    if source.size_bytes is not None and source.size_bytes > limits.max_input_bytes:
        raise CropError(ErrorCode.LIMIT_EXCEEDED)
    try:
        payload = store.read(source, max_bytes=limits.max_input_bytes)
    except (OSError, KeyError):
        raise CropError(ErrorCode.INVALID_INPUT) from None
    if len(payload) > limits.max_input_bytes:
        raise CropError(ErrorCode.LIMIT_EXCEEDED)
    if not source.verifies(payload):
        raise CropError(ErrorCode.INVALID_INPUT)
    header = request.model_dump_json().encode() + b"\n"
    output_limit = limits.max_decompressed_bytes_per_document or 256 * 1024 * 1024
    try:
        with (
            TemporaryDirectory(prefix="logo-crop-") as directory,
            TemporaryFile() as output,
        ):
            result = run_worker_subprocess(
                worker_command("logo_vectorization.isolation._crop_worker"),
                input=header + payload,
                stdout=output,
                stderr=DEVNULL,
                cwd=directory,
                env={},
                timeout=min(limits.max_document_seconds, limits.max_instance_seconds),
                fallback_run=run,
            )
            if result.returncode != 0:
                raise CropError(ErrorCode.INTERNAL_ERROR)
            output.seek(0)
            response = CropResponse.model_validate_json(output.readline(4096))
            if response.code is not None:
                raise CropError(response.code)
            data = output.read(output_limit + 1)
    except TimeoutExpired:
        raise CropError(ErrorCode.TIMEOUT) from None
    except (OSError, ValidationError):
        raise CropError(ErrorCode.INTERNAL_ERROR) from None
    if len(data) > output_limit:
        raise CropError(ErrorCode.LIMIT_EXCEEDED)
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise CropError(ErrorCode.INTERNAL_ERROR)
    digest = digest_bytes(data)
    ref = ArtifactRef(
        key=f"crop/{digest}.png",
        content_type="image/png",
        sha256=digest,
        size_bytes=len(data),
    )
    x0, y0, x1, y1 = request.bounds.root
    offset = Transform(
        source=Frame.CROP_PIXELS,
        target=Frame.DISPLAY_PIXELS,
        coefficients=(1, 0, 0, 1, x0, y0),
    )
    return Crop(
        RasterRef(
            artifact=ref,
            width=x1 - x0,
            height=y1 - y0,
            to_page=offset.then(display_to_page),
        ),
        data,
        response.transparent_border,
    )
