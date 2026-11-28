"""Clip a verified raster enclosure while preserving the enclosed artwork."""

from io import BytesIO
from xml.etree import ElementTree as ET

import numpy as np
from PIL import Image, ImageChops, ImageDraw
from scipy.ndimage import binary_fill_holes  # type: ignore[import-untyped]
from skimage.measure import approximate_polygon, find_contours

from ..core import (
    ArtifactRef,
    Bounds,
    Config,
    EvaluationReference,
    Frame,
    LogoInstance,
    Option,
    VectorAsset,
    asset_id,
    digest_bytes,
    local_to_page,
)
from ..detection import RASTER_FRAME_METHOD
from ..evaluation._svg import inspect_svg
from ..ingestion.parser import ArtifactStore
from ._reference import _publish

_SVG = "{http://www.w3.org/2000/svg}"


def clip_frame(
    store: ArtifactStore,
    logo: LogoInstance,
    asset: VectorAsset,
    reference: EvaluationReference,
    config: Config,
) -> tuple[VectorAsset, EvaluationReference] | None:
    mask, raster = logo.mask, reference.raster
    if (
        logo.method != RASTER_FRAME_METHOD
        or mask is None
        or raster is None
        or reference.mask != mask
    ):
        return None

    size_limit = config.limits.max_decompressed_bytes_per_document or 256 * 1024**2
    with Image.open(
        BytesIO(store.read(mask.artifact, max_bytes=size_limit)), formats=["PNG"]
    ) as image:
        silhouette = binary_fill_holes(np.asarray(image.convert("1")))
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

    limit = config.limits.max_svg_artifact_bytes
    root, _ = inspect_svg(store.read(asset.svg, max_bytes=limit))
    used_ids = {node.get("id") for node in root.iter()}
    identifier = "logo-frame-contour"
    while identifier in used_ids:
        identifier += "_"
    art = list(root)
    root[:] = []
    defs = ET.SubElement(root, _SVG + "defs")
    clip = ET.SubElement(defs, _SVG + "clipPath", {"id": identifier})
    path = (
        "M" + " L".join(f"{x:.6f},{y:.6f}" for x, y in map(to_svg.point, points)) + " Z"
    )
    ET.SubElement(clip, _SVG + "path", {"d": path})
    group = ET.SubElement(root, _SVG + "g", {"clip-path": f"url(#{identifier})"})
    group.extend(art)
    svg = ET.tostring(root, encoding="utf-8")
    if len(svg) > limit:
        return None

    # Rasterize the same outline on the source crop, independently of the SVG.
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
        source = decoded.convert("RGBA").resize(
            (width, height), Image.Resampling.LANCZOS
        )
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
    clipped_reference = reference.model_copy(
        update={
            "raster": _publish(store, source_png.getvalue(), raster_mapping),
            "mask": _publish(store, mask_png.getvalue(), raster_mapping),
        }
    )
    digest = digest_bytes(svg)
    artifact = ArtifactRef(
        key=f"svg/{digest}.svg",
        content_type="image/svg+xml",
        sha256=digest,
        size_bytes=len(svg),
    )
    store.publish({artifact: svg})
    clipped_asset = asset.model_copy(
        update={
            "id": asset_id(asset.logo_id, asset.strategy, digest),
            "svg": artifact,
            "provenance": (
                *asset.provenance,
                Option(key="export.frame_contour", value=True),
            ),
        }
    )
    return clipped_asset, clipped_reference
