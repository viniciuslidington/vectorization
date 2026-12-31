"""Content-addressed export key computation and cache helpers (SPEC-16 DLV-02, DLV-03)."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence

from .models import RENDERER_VERSION, ExportFormat, ExportLayout, OutlineStyle


def compute_export_key(
    *,
    asset_sha256s: Sequence[str],
    fmt: ExportFormat,
    layout: ExportLayout,
    effective_dpi: int | None,
    renderer_version: str = RENDERER_VERSION,
) -> str:
    """Compute SHA-256 export_key from asset digests, layout params, and renderer version."""
    asset_part = (
        asset_sha256s[0]
        if len(asset_sha256s) == 1
        else f"batch:{','.join(asset_sha256s)}"
    )
    dpi_part = str(effective_dpi) if effective_dpi is not None else "none"
    outline: OutlineStyle = layout.outline
    canonical = "|".join(
        (
            asset_part,
            fmt,
            str(layout.width_mm),
            str(layout.height_mm),
            str(layout.margin_mm),
            dpi_part,
            outline,
            renderer_version,
        )
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
