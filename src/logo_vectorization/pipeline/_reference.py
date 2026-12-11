"""Build the quality reference independently from the reconstructed SVG."""

from io import BytesIO
from math import isqrt
from subprocess import DEVNULL, TimeoutExpired, run
from tempfile import TemporaryDirectory, TemporaryFile

import numpy as np
from PIL import Image

from .._local_worker import run_worker_subprocess, worker_command
from ..core import (
    ArtifactRef,
    Bounds,
    Config,
    ErrorCode,
    EvaluationReference,
    EvaluationSettings,
    Frame,
    IsolatedLogo,
    Issue,
    Page,
    RasterRef,
    ReferenceKind,
    Route,
    Scope,
    Stage,
    StageError,
    VectorAsset,
    digest_bytes,
    local_to_page,
)
from ..evaluation import RENDERER
from ..extraction._protocol import Request
from ..ingestion.parser import ArtifactStore
from ..isolation import PaintRole, read_selection


def _issue(logo: IsolatedLogo, code: ErrorCode) -> StageError:
    return StageError(
        Issue.create(code, Scope.INSTANCE, Stage.EVALUATION, logo.logo_id)
    )


def _publish(store: ArtifactStore, data: bytes, mapping: RasterRef) -> RasterRef:
    digest = digest_bytes(data)
    ref = ArtifactRef(
        key=f"reference/{digest}.png",
        content_type="image/png",
        sha256=digest,
        size_bytes=len(data),
    )
    store.publish({ref: data})
    return mapping.model_copy(update={"artifact": ref})


def _render_pdf(
    store: ArtifactStore,
    logo: IsolatedLogo,
    config: Config,
    size: tuple[int, int],
    *,
    without_backdrop: bool,
) -> bytes:
    source = logo.source_ref
    limit = config.limits
    data = store.read(source.artifact, max_bytes=limit.max_input_bytes)
    if len(data) > limit.max_input_bytes:
        raise _issue(logo, ErrorCode.LIMIT_EXCEEDED)
    if (
        source.artifact.content_type != "application/pdf"
        or not source.artifact.verifies(data)
    ):
        raise _issue(logo, ErrorCode.INVALID_INPUT)
    width, height = size
    request = (
        Request(logo=logo, config=config).model_dump_json().encode()
        if without_backdrop
        else b""
    )
    max_output = min(
        5 * width * height + 4096,
        limit.max_decompressed_bytes_per_document or 256 * 1024**2,
    )
    try:
        with (
            TemporaryDirectory(prefix="logo-reference-") as directory,
            TemporaryFile() as output,
        ):
            child = run_worker_subprocess(
                (
                    *worker_command("logo_vectorization.pipeline._pdf_worker"),
                    str(source.page_index),
                    str(width),
                    str(height),
                    str(limit.max_input_bytes),
                    str(limit.max_worker_rss_bytes or 1024**3),
                    str(max_output),
                    str(len(request)),
                    *map(str, logo.bbox.root),
                ),
                input=request + data,
                stdout=output,
                stderr=DEVNULL,
                cwd=directory,
                env={},
                timeout=min(limit.max_instance_seconds, limit.max_document_seconds),
                fallback_run=run,
            )
            output.seek(0)
            png = output.read(max_output + 1)
    except TimeoutExpired:
        raise _issue(logo, ErrorCode.TIMEOUT) from None
    except OSError:
        raise _issue(logo, ErrorCode.INTERNAL_ERROR) from None
    if child.returncode or not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise _issue(logo, ErrorCode.UNSUPPORTED_FEATURE)
    return png


def _backdrop_mask(
    page: Page, logo: IsolatedLogo, original: Image.Image
) -> bytes | None:
    x0, y0, x1, y1 = logo.bbox.root
    matches = [
        bg.srgb
        for bg in page.backgrounds
        if bg.srgb is not None
        and bg.alpha == 1
        and bg.bbox.root[0] <= x0
        and bg.bbox.root[1] <= y0
        and bg.bbox.root[2] >= x1
        and bg.bbox.root[3] >= y1
    ]
    if len(matches) != 1:
        return None
    pixels = np.asarray(original)
    rgb = np.rint(np.asarray(matches[0]) * 255)
    foreground = (pixels[..., 3] >= 128) & (
        np.max(np.abs(pixels[..., :3] - rgb), axis=2) > 16
    )
    if not foreground.any() or foreground.all():
        return None
    stream = BytesIO()
    Image.fromarray(foreground.astype(np.uint8) * 255).save(stream, format="PNG")
    return stream.getvalue()


def make_reference(
    store: ArtifactStore,
    page: Page,
    logo: IsolatedLogo,
    asset: VectorAsset,
    config: Config,
) -> EvaluationReference:
    limits = config.limits
    cap = min(
        1536,
        limits.max_preview_edge_px,
        isqrt(min(2_000_000, limits.max_decoded_pixels_per_page)),
    )
    x0, y0, x1, y1 = asset.view_box.root
    width, height = x1 - x0, y1 - y0
    if logo.route == Route.RASTER_TRACING and logo.crop is not None:
        width, height = logo.crop.width, logo.crop.height
    scale = (
        min(1.0, cap / max(width, height))
        if logo.route == Route.RASTER_TRACING
        else cap / max(width, height)
    )
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    raster, mask = logo.crop, logo.mask
    if logo.route == Route.NATIVE_EXTRACTION:
        without_backdrop = any(
            paint.role == PaintRole.REMOVED_BACKDROP
            for paint in read_selection(logo).paints
        )
        png = _render_pdf(store, logo, config, size, without_backdrop=without_backdrop)
        pixel_to_page = local_to_page(
            Frame.CROP_PIXELS, Bounds((0, 0, *size)), logo.bbox
        )
        digest = digest_bytes(png)
        raster = RasterRef(
            artifact=ArtifactRef(
                key=f"reference/{digest}.png",
                content_type="image/png",
                sha256=digest,
                size_bytes=len(png),
            ),
            width=size[0],
            height=size[1],
            to_page=pixel_to_page,
        )
        store.publish({raster.artifact: png})
        if mask is None:
            with Image.open(BytesIO(png), formats=["PNG"]) as image:
                if image.size != size:
                    raise _issue(logo, ErrorCode.INVALID_INPUT)
                original = image.convert("RGBA")
                annotated: bytes | None
                if without_backdrop:
                    alpha = BytesIO()
                    original.getchannel("A").save(alpha, format="PNG")
                    annotated = alpha.getvalue()
                else:
                    annotated = _backdrop_mask(page, logo, original)
            if annotated is not None:
                mask = _publish(store, annotated, raster)
    return EvaluationReference(
        logo_id=logo.logo_id,
        source_ref=logo.source_ref,
        raster=raster,
        mask=mask,
        bbox=logo.bbox,
        local_to_page=logo.local_to_page,
        background=logo.background,
        kind=ReferenceKind.PROXY,
        settings=EvaluationSettings(renderer=RENDERER, width=size[0], height=size[1]),
    )
