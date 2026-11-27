"""Internal ingestion transport, geometry and resource accounting."""

from dataclasses import dataclass, field
from math import isfinite, sqrt

from pydantic import BaseModel, ConfigDict

from logo_vectorization.core import (
    ArtifactRef,
    BBox,
    Bounds,
    Config,
    Document,
    ErrorCode,
    Frame,
    Issue,
    RasterRef,
    Scope,
    SourceFormat,
    SourceInput,
    Stage,
    StageError,
    digest_bytes,
    local_to_page,
)

_FULL_PAGE = BBox((0, 0, 1, 1))
MAX_RESPONSE_JSON = 64 * 1024 * 1024
MIME_TYPES = {
    SourceFormat.PDF: "application/pdf",
    SourceFormat.PNG: "image/png",
    SourceFormat.JPEG: "image/jpeg",
    SourceFormat.WEBP: "image/webp",
}


def ingestion_error(code: ErrorCode) -> StageError:
    return StageError(Issue.create(code, Scope.DOCUMENT, Stage.INGESTION))


def identify(data: bytes) -> SourceFormat:
    if data.startswith(b"%PDF-"):
        return SourceFormat.PDF
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return SourceFormat.PNG
    if data.startswith(b"\xff\xd8\xff"):
        return SourceFormat.JPEG
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return SourceFormat.WEBP
    raise ingestion_error(
        ErrorCode.UNSUPPORTED_FEATURE if data else ErrorCode.INVALID_INPUT
    )


def preview_size(
    width: float, height: float, edge_limit: int, pixel_limit: int
) -> tuple[int, int]:
    if not all(isfinite(size) and size > 0 for size in (width, height)):
        raise ingestion_error(ErrorCode.INVALID_INPUT)
    if width >= height:
        ratio = height / width
        edge = min(width, edge_limit, pixel_limit)
        if ratio:
            edge = min(edge, sqrt(pixel_limit / ratio))
        return max(1, int(edge)), max(1, int(edge * ratio))
    short, long = preview_size(height, width, edge_limit, pixel_limit)
    return long, short


@dataclass
class Budget:
    config: Config
    decoded_bytes: int = field(init=False, default=0)

    @property
    def components(self) -> int:
        limit = self.config.limits.max_components_per_page
        return 50_000 if limit is None else limit

    @property
    def path_segments(self) -> int:
        limit = self.config.limits.max_path_segments_per_page
        return 250_000 if limit is None else limit

    @property
    def decompressed_bytes(self) -> int:
        limit = self.config.limits.max_decompressed_bytes_per_document
        return 256 * 1024 * 1024 if limit is None else limit

    @property
    def memory_bytes(self) -> int:
        limit = self.config.limits.max_worker_rss_bytes
        return 1024 * 1024 * 1024 if limit is None else limit

    def charge(self, size: int) -> None:
        self.decoded_bytes += size
        if self.decoded_bytes > self.decompressed_bytes:
            raise ingestion_error(ErrorCode.LIMIT_EXCEEDED)

    def check_pixels(self, width: int, height: int) -> None:
        if width <= 0 or height <= 0:
            raise ingestion_error(ErrorCode.INVALID_INPUT)
        if width * height > self.config.limits.max_decoded_pixels_per_page:
            raise ingestion_error(ErrorCode.LIMIT_EXCEEDED)

    def preview_dimensions(self, width: float, height: float) -> tuple[int, int]:
        return preview_size(
            width,
            height,
            self.config.limits.max_preview_edge_px,
            self.config.limits.max_decoded_pixels_per_page,
        )


@dataclass(frozen=True)
class Preview:
    ref: RasterRef
    content: bytes

    @classmethod
    def create(cls, content: bytes, width: int, height: int) -> "Preview":
        digest = digest_bytes(content)
        artifact = ArtifactRef(
            key=f"preview/{digest}.png",
            content_type="image/png",
            sha256=digest,
            size_bytes=len(content),
        )
        transform = local_to_page(
            Frame.PREVIEW_PIXELS, Bounds((0, 0, width, height)), _FULL_PAGE
        )
        return cls(
            RasterRef(artifact=artifact, width=width, height=height, to_page=transform),
            content,
        )


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    source: SourceInput
    config: Config


class Response(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    document: Document | None = None
    issue: Issue | None = None
