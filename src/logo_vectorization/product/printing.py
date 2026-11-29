"""Bound rendering of physical print downloads from an approved SVG."""

import json
from subprocess import DEVNULL, TimeoutExpired, run
from tempfile import TemporaryDirectory, TemporaryFile
from threading import BoundedSemaphore

from .._local_worker import worker_command
from ..core import Config
from .contracts import PrintRequest
from .state import ApiError

_RENDER_SLOT = BoundedSemaphore(1)
_MAX_OUTPUT_BYTES = 128 * 1024**2


def render_print(svg: bytes, layout: PrintRequest, config: Config) -> bytes:
    if 2 * layout.margin_mm >= min(layout.width_mm, layout.height_mm):
        raise ApiError(422, "INVALID_REQUEST", "Margin must leave room for the logo.")
    pixels: tuple[int, int] | None = None
    if layout.format in {"png", "tiff", "webp"}:
        pixels = (
            round(layout.width_mm * layout.dpi / 25.4),
            round(layout.height_mm * layout.dpi / 25.4),
        )
        if max(pixels) > 8192 or pixels[0] * pixels[1] > 40_000_000:
            raise ApiError(
                422, "LIMIT_EXCEEDED", "Raster dimensions exceed the export limit."
            )

    if not _RENDER_SLOT.acquire(blocking=False):
        raise ApiError(409, "CAPACITY", "Another print export is being rendered.")
    try:
        with (
            TemporaryDirectory(prefix="logo-print-") as directory,
            TemporaryFile() as output,
        ):
            payload = json.dumps([layout.model_dump(), pixels]).encode() + b"\n" + svg
            completed = run(
                (
                    *worker_command("logo_vectorization.product._print_worker"),
                    str(config.limits.max_svg_artifact_bytes),
                    str(_MAX_OUTPUT_BYTES),
                    str(config.limits.max_worker_rss_bytes or 1024**3),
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
                timeout=min(30, config.limits.max_instance_seconds),
                check=False,
            )
            output.seek(0)
            header = output.read(12)
            valid = {
                "pdf": header.startswith(b"%PDF-"),
                "png": header.startswith(b"\x89PNG\r\n\x1a\n"),
                "svg": header.startswith(b"<svg"),
                "tiff": header.startswith((b"II*\x00", b"MM\x00*")),
                "webp": header.startswith(b"RIFF") and header[8:12] == b"WEBP",
            }
            if completed.returncode == 0 and valid[layout.format]:
                output.seek(0)
                result = output.read(_MAX_OUTPUT_BYTES + 1)
                if len(result) <= _MAX_OUTPUT_BYTES:
                    return result
    except (TimeoutExpired, OSError):
        pass
    finally:
        _RENDER_SLOT.release()
    raise ApiError(503, "PRINT_FAILED", "Could not render the print file.")
