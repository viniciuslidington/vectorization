"""Render approved assets and recheck ownership before releasing the result."""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from anyio.to_thread import run_sync

from ..contracts import OUTLINE_SUFFIX, OutlineStyle, PrintRequest
from .errors import ApiError
from .ports import JobQueue


class PrintRenderer(Protocol):
    def outline(self, svg: bytes, style: OutlineStyle) -> bytes: ...
    def print(self, svg: bytes, layout: PrintRequest) -> bytes: ...
    def pdf(self, svgs: tuple[bytes, ...], width_mm: int, height_mm: int) -> bytes: ...


@dataclass(frozen=True)
class ExportAssets:
    jobs: JobQueue
    renderer: PrintRenderer

    def svg(
        self, key: str, job_id: UUID, region_id: UUID, options: Sequence[str]
    ) -> tuple[bytes, OutlineStyle]:
        svg = self.jobs.asset(key, job_id, region_id)
        if len(options) > 1:
            raise ApiError(422, "INVALID_REQUEST", "Specify one outline style.")
        option = options[0] if options else "none"
        outline = next((style for style in OUTLINE_SUFFIX if style == option), None)
        if outline is None:
            raise ApiError(422, "INVALID_REQUEST", "Invalid outline style.")
        if outline != "none":
            svg = self.renderer.outline(svg, outline)
            self.jobs.asset(key, job_id, region_id)
        return svg, outline

    def job_pdf(
        self, key: str, job_id: UUID, width_mm: int | None, height_mm: int | None
    ) -> bytes:
        svgs = self.jobs.pdf_assets(key, job_id)
        if (width_mm is None) != (height_mm is None):
            raise ApiError(422, "INVALID_REQUEST", "Specify both page dimensions.")
        pdf = self.renderer.pdf(svgs, width_mm or 210, height_mm or 297)
        self.jobs.status(key, job_id)
        return pdf

    async def print_asset(
        self,
        key: str,
        job_id: UUID,
        region_id: UUID,
        read_layout: Callable[[], Awaitable[PrintRequest]],
    ) -> tuple[bytes, PrintRequest]:
        svg = await run_sync(self.jobs.asset, key, job_id, region_id)
        layout = await read_layout()
        output = await run_sync(self.renderer.print, svg, layout)
        await run_sync(self.jobs.asset, key, job_id, region_id)
        return output, layout
