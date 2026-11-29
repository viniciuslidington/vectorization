"""Clip a verified raster enclosure while preserving the enclosed artwork."""

from collections.abc import Callable
from io import BytesIO
from math import isclose
from xml.etree import ElementTree as ET

import numpy as np
from PIL import Image, ImageChops, ImageDraw
from scipy.ndimage import binary_fill_holes  # type: ignore[import-untyped]
from skimage.measure import approximate_polygon, find_contours

from ..core import (
    ArtifactRef,
    Bounds,
    Config,
    ErrorCode,
    EvaluationReference,
    Frame,
    IsolatedLogo,
    LogoInstance,
    Option,
    QualityReport,
    QualityStatus,
    StageError,
    Transform,
    VectorAsset,
    asset_id,
    digest_bytes,
    local_to_page,
)
from ..detection import RASTER_FRAME_METHOD
from ..evaluation import RasterQualityEvaluator
from ..evaluation._svg import inspect_svg
from ..ingestion import MemoryArtifactStore
from ..tracing import VTracerRasterTracer
from ._circular_edge import circular_edge
from ._interior import reconstruct_interior
from ._reference import _publish
from ._rounded_frame import RoundedRect, fit_rounded_frame

_SVG = "{http://www.w3.org/2000/svg}"


def _wrap_svg(
    root: ET.Element,
    points: tuple[tuple[float, float], ...],
    transform: Transform,
    rounded: tuple[RoundedRect, RoundedRect, str, str] | None,
    edge: ET.Element | None,
    interior_art: ET.Element | None,
) -> bytes:
    used_ids = {node.get("id") for node in root.iter()}
    identifier = "logo-frame-contour"
    while identifier in used_ids or f"{identifier}-interior" in used_ids:
        identifier += "_"
    art = list(root)
    root = ET.Element(root.tag, root.attrib)
    defs = ET.SubElement(root, _SVG + "defs")
    clip = ET.SubElement(defs, _SVG + "clipPath", {"id": identifier})
    group = ET.SubElement(root, _SVG + "g", {"clip-path": f"url(#{identifier})"})
    if rounded is None:
        path = (
            "M"
            + " L".join(f"{x:.6f},{y:.6f}" for x, y in map(transform.point, points))
            + " Z"
        )
        ET.SubElement(clip, _SVG + "path", {"d": path})
    else:
        outer, inner, border_color, background = rounded
        outer_attributes = outer.svg_attributes(transform)
        ET.SubElement(clip, _SVG + "rect", outer_attributes)
        ET.SubElement(group, _SVG + "rect", {**outer_attributes, "fill": border_color})
        ET.SubElement(
            group,
            _SVG + "rect",
            {**inner.svg_attributes(transform), "fill": background},
        )
        interior_id = f"{identifier}-interior"
        interior = ET.SubElement(defs, _SVG + "clipPath", {"id": interior_id})
        ET.SubElement(interior, _SVG + "rect", inner.inset(2).svg_attributes(transform))
        group = ET.SubElement(group, _SVG + "g", {"clip-path": f"url(#{interior_id})"})
    group.extend(art if interior_art is None else (interior_art,))
    if edge is not None:
        group.append(edge)
    output: bytes = ET.tostring(root, encoding="utf-8")
    return output


def clip_frame(
    store: MemoryArtifactStore,
    logo: LogoInstance,
    asset: VectorAsset,
    reference: EvaluationReference,
    remaining: Callable[[], Config],
) -> tuple[VectorAsset, QualityReport] | None:
    mask, raster = logo.mask, reference.raster
    if (
        logo.method != RASTER_FRAME_METHOD
        or mask is None
        or raster is None
        or reference.mask != mask
    ):
        return None
    config = remaining()

    size_limit = config.limits.max_decompressed_bytes_per_document or 256 * 1024**2
    with Image.open(
        BytesIO(store.read(mask.artifact, max_bytes=size_limit)), formats=["PNG"]
    ) as image:
        ink = np.asarray(image.convert("1"))
    silhouette = binary_fill_holes(ink)
    if silhouette.all() or not silhouette.any():
        return None
    contours = find_contours(np.pad(silhouette, 1), 0.5)  # type: ignore[no-untyped-call]
    if len(contours) != 1:
        return None
    # The detector's mask uses pixel-edge coordinates. Marching squares uses
    # pixel centers, and padding supplies the edge for ink at the mask bounds.
    vertices = approximate_polygon(contours[0] - 0.5, tolerance=0.4)  # type: ignore[no-untyped-call]
    if not 4 <= len(vertices) <= 4096:
        return None
    points = tuple((float(x), float(y)) for y, x in vertices)
    to_svg = mask.to_page.then(reference.local_to_page.inverse())
    to_raster = mask.to_page.then(raster.to_page.inverse())

    # Rasterize the detected outline on the source crop, independently of both SVG candidates.
    # Use the evaluator's bounded comparison grid for the supersampled edge.
    width, height = reference.settings.width, reference.settings.height
    cut = Image.new("L", (width * 2, height * 2))
    ImageDraw.Draw(cut).polygon(
        [
            (x * 2 * width / raster.width - 0.5, y * 2 * height / raster.height - 0.5)
            for x, y in map(to_raster.point, points)
        ],
        fill=255,
    )
    with Image.open(
        BytesIO(store.read(raster.artifact, max_bytes=size_limit)), formats=["PNG"]
    ) as decoded:
        original = decoded.convert("RGBA")
    source = original.resize((width, height), Image.Resampling.LANCZOS)
    alpha = ImageChops.multiply(
        source.getchannel("A"), cut.resize(source.size, Image.Resampling.BOX)
    )
    source.putalpha(alpha)
    raster_mapping = raster.model_copy(
        update={
            "width": width,
            "height": height,
            "to_page": local_to_page(
                Frame.CROP_PIXELS, Bounds((0, 0, width, height)), reference.bbox
            ),
        }
    )
    source_png, mask_png = BytesIO(), BytesIO()
    source.save(source_png, format="PNG")
    alpha.save(mask_png, format="PNG")
    comparison = MemoryArtifactStore()
    clipped_reference = reference.model_copy(
        update={
            "raster": _publish(comparison, source_png.getvalue(), raster_mapping),
            "mask": _publish(comparison, mask_png.getvalue(), raster_mapping),
        }
    )
    limit = config.limits.max_svg_artifact_bytes
    raw = store.read(asset.svg, max_bytes=limit)
    root, _ = inspect_svg(raw)

    def evaluate(
        frame: tuple[RoundedRect, RoundedRect, str, str] | None,
        edge: ET.Element | None = None,
        interior_art: ET.Element | None = None,
    ) -> tuple[VectorAsset, QualityReport, bytes] | None:
        svg = _wrap_svg(root, points, to_svg, frame, edge, interior_art)
        if len(svg) > limit:
            return None
        digest = digest_bytes(svg)
        artifact = ArtifactRef(
            key=f"svg/{digest}.svg",
            content_type="image/svg+xml",
            sha256=digest,
            size_bytes=len(svg),
        )
        provenance = (*asset.provenance, Option(key="export.frame_contour", value=True))
        if frame is not None:
            provenance += (Option(key="export.rounded_frame", value=True),)
        if edge is not None:
            provenance += (Option(key="export.circular_edge", value=True),)
        if interior_art is not None:
            provenance += (Option(key="export.reconstructed_interior", value=True),)
        candidate = asset.model_copy(
            update={
                "id": asset_id(asset.logo_id, asset.strategy, digest),
                "svg": artifact,
                "provenance": provenance,
            }
        )
        # Keep failed variants out of the resident store so a rounded trial
        # cannot consume the space needed by the polygon fallback.
        trial = comparison.fork(
            max_resident_bytes=source_png.tell() + mask_png.tell() + limit
        )
        trial.publish({artifact: svg})
        report = RasterQualityEvaluator(trial).evaluate(
            candidate, clipped_reference, remaining()
        )
        if report.status != QualityStatus.PASSED:
            return None
        remaining()
        return candidate, report, svg

    polygon = evaluate(None)
    if polygon is None:
        return None
    rounded = None
    fitted = None
    sx, skew_y, skew_x, sy, _, _ = to_svg.coefficients
    if not (skew_x or skew_y) and min(sx, sy) > 0:
        try:
            remaining()
            fitted = fit_rounded_frame(ink, original, to_raster)
            if fitted is not None:
                rounded = evaluate(fitted)
        except StageError as error:
            if error.issue.code not in {ErrorCode.TIMEOUT, ErrorCode.LIMIT_EXCEEDED}:
                raise

    curved = reconstructed = None
    crop_to_svg = raster.to_page.then(reference.local_to_page.inverse())
    scale_x, shear_y, shear_x, scale_y, _, _ = crop_to_svg.coefficients
    raster_box = crop_to_svg.bounds(Bounds((0, 0, raster.width, raster.height)))
    if (
        not (shear_x or shear_y)
        and min(scale_x, scale_y) > 0
        and original.getchannel("A").getextrema() == (255, 255)
        and Option(key="tracing.mode", value="none") in asset.provenance
        and Option(key="tracing.source_crop_sha256", value=raster.artifact.sha256)
        in asset.provenance
        and all(
            isclose(a, b, rel_tol=0, abs_tol=1e-7)
            for a, b in zip(raster_box.root, asset.view_box.root, strict=True)
        )
    ):
        try:
            if fitted is not None and rounded is not None:
                art = reconstruct_interior(
                    original, fitted, to_raster, crop_to_svg, remaining
                )
                if art is not None:
                    reconstructed = evaluate(fitted, interior_art=art)
            if reconstructed is None:
                edge = circular_edge(root, original.size, remaining)
                if edge is not None:
                    curved = evaluate(fitted if rounded is not None else None, edge)
        except StageError as error:
            if error.issue.code not in {ErrorCode.TIMEOUT, ErrorCode.LIMIT_EXCEEDED}:
                raise

    for result in (reconstructed, curved, rounded, polygon):
        if result is None:
            continue
        candidate, report, svg = result
        try:
            store.publish({candidate.svg: svg})
        except StageError as error:
            if error.issue.code != ErrorCode.LIMIT_EXCEEDED:
                raise
            continue
        return candidate, report
    return None


def refine_frame_dark_tones(
    store: MemoryArtifactStore,
    logo: LogoInstance,
    isolated: IsolatedLogo,
    trace: VectorAsset,
    approved_clip: VectorAsset,
    reference: EvaluationReference,
    remaining: Callable[[], Config],
) -> tuple[VectorAsset, QualityReport] | None:
    if (
        Option(key="export.reconstructed_interior", value=True)
        in approved_clip.provenance
    ):
        return None
    config = remaining()
    trial = store.fork()
    merged = VTracerRasterTracer(trial).trace_raster_merged_dark(
        isolated, trace, config
    )
    report = RasterQualityEvaluator(trial).evaluate(merged, reference, remaining())
    if report.status != QualityStatus.PASSED:
        return None
    clipped = clip_frame(trial, logo, merged, reference, remaining)
    if clipped is None:
        return None
    candidate, candidate_report = clipped
    geometry = (
        Option(key="export.rounded_frame", value=True),
        Option(key="export.circular_edge", value=True),
    )
    if any(
        mark in approved_clip.provenance and mark not in candidate.provenance
        for mark in geometry
    ):
        return None
    remaining()
    svg = trial.read(candidate.svg, max_bytes=config.limits.max_svg_artifact_bytes)
    store.publish({candidate.svg: svg})
    return candidate, candidate_report
