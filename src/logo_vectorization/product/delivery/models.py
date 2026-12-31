"""Public domain models, renderer port, and HTTP v2 schemas for exports (SPEC-16 DLV-01..04)."""

from __future__ import annotations

from datetime import datetime
from importlib.metadata import PackageNotFoundError, version
from typing import Literal, Protocol, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

type ExportFormat = Literal["svg", "png", "pdf"]
type OutlineStyle = Literal["none", "white", "black"]
type ExportStatus = Literal["queued", "running", "completed", "failed", "cancelled"]
type PrintDpi = Literal[150, 300, 600]

STANDARD_PRINT_PIXELS = 40_000_000
MAX_PRINT_SIDE_PX = 16_384
MAX_PRINT_AREA_PX = 144_000_000
EXPORT_CACHE_TTL_DAYS = 7
DEFAULT_SYNC_EXPORT_BUDGET_SECONDS = 2.0

OUTLINE_SUFFIX: dict[OutlineStyle, str] = {
    "none": "",
    "white": "-contorno-branco",
    "black": "-contorno-preto",
}
CONTENT_TYPES: dict[ExportFormat, str] = {
    "svg": "image/svg+xml",
    "png": "image/png",
    "pdf": "application/pdf",
}


def _pkg_version(name: str) -> str:
    try:
        return version(name)
    except PackageNotFoundError:
        return "unknown"


RENDERER_VERSION = (
    f"typst={_pkg_version('typst')};resvg={_pkg_version('resvg-py')};print=1"
)


class PrintRenderer(Protocol):
    """Port for isolated print/outline rendering (implemented by V2SandboxPrintRenderer)."""

    def render_asset_export(
        self,
        svg: bytes,
        *,
        fmt: ExportFormat,
        width_mm: int,
        height_mm: int,
        margin_mm: int,
        dpi: PrintDpi,
        outline: OutlineStyle,
    ) -> bytes: ...

    def render_batch_pdf(
        self,
        svgs: tuple[bytes, ...],
        *,
        width_mm: int,
        height_mm: int,
        margin_mm: int,
        outline: OutlineStyle,
    ) -> bytes: ...


class ExportLayout(BaseModel):
    """Physical print/sheet layout parameters for POST /v2/exports."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    width_mm: int = Field(ge=10, le=2000)
    height_mm: int = Field(ge=10, le=2000)
    margin_mm: int = Field(default=0, ge=0, lt=1000)
    dpi: PrintDpi | None = None
    outline: OutlineStyle = "none"

    @model_validator(mode="after")
    def _validate_margins(self) -> Self:
        if 2 * self.margin_mm >= min(self.width_mm, self.height_mm):
            raise ValueError("Margin must leave positive room for the logo.")
        return self


class ExportCreateRequest(BaseModel):
    """Request payload for POST /v2/exports."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    asset_id: UUID | None = None
    job_id: UUID | None = None
    format: ExportFormat
    layout: ExportLayout

    @model_validator(mode="after")
    def _validate_target(self) -> Self:
        if (self.asset_id is None) == (self.job_id is None):
            raise ValueError("Specify exactly one of asset_id or job_id.")
        return self


class ExportView(BaseModel):
    """Response contract for POST /v2/exports and GET /v2/exports/{id}."""

    model_config = ConfigDict(frozen=True)

    export_id: UUID
    status: ExportStatus
    format: ExportFormat
    filename: str
    size_bytes: int | None = None
    download_url: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    created_at: datetime
    finished_at: datetime | None = None
