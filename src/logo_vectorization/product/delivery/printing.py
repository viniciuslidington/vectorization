"""Delivery print renderer adapter delegating to ProcessingService."""

from __future__ import annotations

from ..processing.service import ProcessingService
from .models import ExportFormat, OutlineStyle, PrintDpi, PrintRenderer


class DeliveryPrintRenderer(PrintRenderer):
    """Render export files via the sandboxed processing service."""

    def __init__(self, processing: ProcessingService) -> None:
        self._processing = processing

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
    ) -> bytes:
        return self._processing.render_asset_export(
            svg,
            fmt=fmt,
            width_mm=width_mm,
            height_mm=height_mm,
            margin_mm=margin_mm,
            dpi=dpi,
            outline=outline,
        )

    def render_batch_pdf(
        self,
        svgs: tuple[bytes, ...],
        *,
        width_mm: int,
        height_mm: int,
        margin_mm: int,
        outline: OutlineStyle,
    ) -> bytes:
        return self._processing.render_batch_pdf(
            svgs,
            width_mm=width_mm,
            height_mm=height_mm,
            margin_mm=margin_mm,
            outline=outline,
        )
