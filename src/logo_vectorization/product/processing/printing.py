"""Sandboxed subprocess rendering for print exports and SVG outlines."""

from __future__ import annotations

import json
from subprocess import DEVNULL, TimeoutExpired, run
from tempfile import TemporaryDirectory, TemporaryFile
from time import monotonic
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..._local_worker import run_worker_subprocess, worker_command
from ...core import Config
from ..platform.errors import AppError

_MAX_OUTPUT_BYTES = 128 * 1024**2
STANDARD_PRINT_PIXELS = 40_000_000
OUTLINE_BUDGET_EXIT = 2

type OutlineStyle = Literal["none", "white", "black"]


class PrintRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    width_mm: int = Field(ge=10, le=2000)
    height_mm: int = Field(ge=10, le=2000)
    margin_mm: int = Field(default=0, ge=0, lt=1000)
    format: Literal["pdf", "png", "svg"]
    dpi: Literal[150, 300, 600] = 300
    outline: OutlineStyle = "none"

    @model_validator(mode="after")
    def _validate_margin(self) -> Self:
        if 2 * self.margin_mm >= min(self.width_mm, self.height_mm):
            raise ValueError("Margin must leave room for the logo")
        return self


def _render(
    svgs: tuple[bytes, ...],
    options: PrintRequest | OutlineStyle,
    config: Config,
    deadline: float,
    pixels: tuple[int, int] | None = None,
) -> bytes:
    is_print = isinstance(options, PrintRequest)
    settings: dict[str, object] | OutlineStyle
    if isinstance(options, PrintRequest):
        settings = options.model_dump()
        output_limit = _MAX_OUTPUT_BYTES
        marker = {"pdf": b"%PDF-", "png": b"\x89PNG\r\n\x1a\n", "svg": b"<svg"}[
            options.format
        ]
    else:
        settings = options
        output_limit = config.limits.max_svg_artifact_bytes
        marker = b"<svg"
    try:
        with (
            TemporaryDirectory(prefix="logo-print-") as directory,
            TemporaryFile() as output,
        ):
            header = json.dumps([settings, pixels, [len(svg) for svg in svgs]]).encode()
            payload = b"".join((header, b"\n", *svgs))
            completed = run_worker_subprocess(
                (
                    *worker_command(
                        "logo_vectorization.product.processing._print_worker"
                    ),
                    str(config.limits.max_svg_artifact_bytes),
                    str(output_limit),
                    str(config.limits.max_worker_rss_bytes or 1024**3),
                    str(min(config.limits.max_components_per_page or 50_000, 50_000)),
                    str(
                        min(
                            config.limits.max_path_segments_per_page or 250_000, 250_000
                        )
                    ),
                ),
                input=payload,
                stdout=output,
                stderr=DEVNULL,
                cwd=directory,
                env={
                    "RAYON_NUM_THREADS": "1",
                    "OPENBLAS_NUM_THREADS": "1",
                    "OMP_NUM_THREADS": "1",
                },
                timeout=max(0, deadline - monotonic()),
                fallback_run=run,
            )
            if not is_print and completed.returncode == OUTLINE_BUDGET_EXIT:
                raise AppError(422, "LIMIT_EXCEEDED", "Outline exceeds the SVG limit.")
            output.seek(0)
            if completed.returncode == 0 and output.read(len(marker)) == marker:
                output.seek(0)
                result = output.read(output_limit + 1)
                if len(result) <= output_limit:
                    return result
    except (TimeoutExpired, OSError):
        pass
    if is_print:
        raise AppError(503, "PRINT_FAILED", "Could not render the print file.")
    raise AppError(503, "OUTLINE_FAILED", "Could not render the outline.")


def render_outline(svg: bytes, outline: OutlineStyle, config: Config) -> bytes:
    """Render an outlined SVG variant in the sandboxed print worker."""
    if outline == "none":
        return svg
    deadline = monotonic() + min(30, config.limits.max_instance_seconds)
    return _render((svg,), outline, config, deadline)


def render_asset_export(
    svg: bytes,
    *,
    fmt: Literal["svg", "png", "pdf"],
    width_mm: int,
    height_mm: int,
    margin_mm: int,
    dpi: Literal[150, 300, 600],
    outline: OutlineStyle,
    config: Config,
) -> bytes:
    """Render a single approved SVG export inside the sandboxed print worker."""
    layout = PrintRequest(
        width_mm=width_mm,
        height_mm=height_mm,
        margin_mm=margin_mm,
        format=fmt,
        dpi=dpi,
        outline=outline,
    )
    if 2 * layout.margin_mm >= min(layout.width_mm, layout.height_mm):
        raise AppError(422, "INVALID_REQUEST", "Margin must leave room for the logo.")
    pixels: tuple[int, int] | None = None
    if layout.format == "png":
        pixels = (
            round(layout.width_mm * layout.dpi / 25.4),
            round(layout.height_mm * layout.dpi / 25.4),
        )
        side, area = (
            (16_384, 144_000_000)
            if layout.dpi == 600
            else (8192, STANDARD_PRINT_PIXELS)
        )
        if max(pixels) > side or pixels[0] * pixels[1] > area:
            raise AppError(
                422, "LIMIT_EXCEEDED", "PNG dimensions exceed the print limit."
            )
    started = monotonic()
    # Outlined or clipped logos can take most of 30 seconds at A2 and 300 DPI.
    seconds = 120 if pixels else 30
    deadline = started + min(seconds, config.limits.max_instance_seconds)
    current_svg = svg
    if layout.outline != "none":
        current_svg = _render(
            (current_svg,),
            layout.outline,
            config,
            min(deadline, started + 30),
        )
    return _render((current_svg,), layout, config, deadline, pixels)


def render_batch_pdf(
    svgs: tuple[bytes, ...],
    *,
    width_mm: int,
    height_mm: int,
    margin_mm: int,
    outline: OutlineStyle,
    config: Config,
) -> bytes:
    """Render a multi-page PDF from approved SVGs inside the sandboxed print worker."""
    if 2 * margin_mm >= min(width_mm, height_mm):
        raise AppError(422, "INVALID_REQUEST", "Margin must leave room for the logo.")
    layout = PrintRequest(
        width_mm=width_mm,
        height_mm=height_mm,
        margin_mm=margin_mm,
        format="pdf",
        outline="none",
    )
    started = monotonic()
    deadline = started + min(120, config.limits.max_instance_seconds)
    prepared = svgs
    if outline != "none":
        prepared = tuple(
            _render((item,), outline, config, min(deadline, started + 60))
            for item in svgs
        )
    return _render(prepared, layout, config, deadline)
