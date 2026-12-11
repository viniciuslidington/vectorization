"""Bound rendering of export files from approved SVGs."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from subprocess import DEVNULL, TimeoutExpired, run
from tempfile import TemporaryDirectory, TemporaryFile
from threading import BoundedSemaphore
from time import monotonic
from typing import Literal

from .._local_worker import run_worker_subprocess, worker_command
from ..core import Config
from .application.errors import ApiError
from .contracts import (
    OUTLINE_BUDGET_EXIT,
    STANDARD_PRINT_PIXELS,
    OutlineStyle,
    PrintRequest,
)
from .platform.errors import AppError

_RENDER_SLOT = BoundedSemaphore(1)
_MAX_OUTPUT_BYTES = 128 * 1024**2


@contextmanager
def _render_slot() -> Iterator[None]:
    if not _RENDER_SLOT.acquire(blocking=False):
        raise ApiError(409, "CAPACITY", "Another export is being rendered.")
    try:
        yield
    finally:
        _RENDER_SLOT.release()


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
                    *worker_command("logo_vectorization.product._print_worker"),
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
                raise ApiError(422, "LIMIT_EXCEEDED", "Outline exceeds the SVG limit.")
            output.seek(0)
            if completed.returncode == 0 and output.read(len(marker)) == marker:
                output.seek(0)
                result = output.read(output_limit + 1)
                if len(result) <= output_limit:
                    return result
    except (TimeoutExpired, OSError):
        pass
    if is_print:
        raise ApiError(503, "PRINT_FAILED", "Could not render the print file.")
    raise ApiError(503, "OUTLINE_FAILED", "Could not render the outline.")


def render_outline(svg: bytes, outline: OutlineStyle, config: Config) -> bytes:
    if outline == "none":
        return svg
    with _render_slot():
        deadline = monotonic() + min(30, config.limits.max_instance_seconds)
        return _render((svg,), outline, config, deadline)


def render_print(svg: bytes, layout: PrintRequest, config: Config) -> bytes:
    if 2 * layout.margin_mm >= min(layout.width_mm, layout.height_mm):
        raise ApiError(422, "INVALID_REQUEST", "Margin must leave room for the logo.")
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
            raise ApiError(
                422, "LIMIT_EXCEEDED", "PNG dimensions exceed the print limit."
            )

    with _render_slot():
        started = monotonic()
        seconds = (
            120 if pixels and pixels[0] * pixels[1] > STANDARD_PRINT_PIXELS else 30
        )
        deadline = started + min(seconds, config.limits.max_instance_seconds)
        if layout.outline != "none":
            svg = _render((svg,), layout.outline, config, min(deadline, started + 30))
        return _render((svg,), layout, config, deadline, pixels)


def render_job_pdf(
    svgs: tuple[bytes, ...], config: Config, width_mm: int, height_mm: int
) -> bytes:
    layout = PrintRequest(
        width_mm=width_mm,
        height_mm=height_mm,
        margin_mm=min(10, min(width_mm, height_mm) // 10),
        format="pdf",
    )
    with _render_slot():
        deadline = monotonic() + min(120, config.limits.max_instance_seconds)
        return _render(svgs, layout, config, deadline)


class SandboxPrintRenderer:
    """Render through the existing isolated print worker."""

    def __init__(self, config: Config) -> None:
        self._config = config

    def outline(self, svg: bytes, style: OutlineStyle) -> bytes:
        return render_outline(svg, style, self._config)

    def print(self, svg: bytes, layout: PrintRequest) -> bytes:
        return render_print(svg, layout, self._config)

    def pdf(self, svgs: tuple[bytes, ...], width_mm: int, height_mm: int) -> bytes:
        return render_job_pdf(svgs, self._config, width_mm, height_mm)


class V2SandboxPrintRenderer:
    """Concurrent-safe sandboxed print renderer adapter for /v2 delivery."""

    def __init__(self, config: Config) -> None:
        self._config = config

    def render_asset_export(
        self,
        svg: bytes,
        *,
        fmt: Literal["svg", "png", "pdf"],
        width_mm: int,
        height_mm: int,
        margin_mm: int,
        dpi: Literal[150, 300, 600],
        outline: OutlineStyle,
    ) -> bytes:
        layout = PrintRequest(
            width_mm=width_mm,
            height_mm=height_mm,
            margin_mm=margin_mm,
            format=fmt,
            dpi=dpi,
            outline=outline,
        )
        if 2 * layout.margin_mm >= min(layout.width_mm, layout.height_mm):
            raise AppError(
                422, "INVALID_REQUEST", "Margin must leave room for the logo."
            )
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
        seconds = (
            120 if pixels and pixels[0] * pixels[1] > STANDARD_PRINT_PIXELS else 30
        )
        deadline = started + min(seconds, self._config.limits.max_instance_seconds)
        try:
            current_svg = svg
            if layout.outline != "none":
                current_svg = _render(
                    (current_svg,),
                    layout.outline,
                    self._config,
                    min(deadline, started + 30),
                )
            return _render((current_svg,), layout, self._config, deadline, pixels)
        except ApiError as exc:
            raise AppError(exc.status, exc.code, exc.message) from None

    def render_batch_pdf(
        self,
        svgs: tuple[bytes, ...],
        *,
        width_mm: int,
        height_mm: int,
        margin_mm: int,
        outline: OutlineStyle,
    ) -> bytes:
        if 2 * margin_mm >= min(width_mm, height_mm):
            raise AppError(
                422, "INVALID_REQUEST", "Margin must leave room for the logo."
            )
        layout = PrintRequest(
            width_mm=width_mm,
            height_mm=height_mm,
            margin_mm=margin_mm,
            format="pdf",
            outline="none",
        )
        started = monotonic()
        deadline = started + min(120, self._config.limits.max_instance_seconds)
        try:
            prepared = svgs
            if outline != "none":
                prepared = tuple(
                    _render((item,), outline, self._config, min(deadline, started + 60))
                    for item in svgs
                )
            return _render(prepared, layout, self._config, deadline)
        except ApiError as exc:
            raise AppError(exc.status, exc.code, exc.message) from None
