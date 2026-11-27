"""Local MuPDF adapter for a conservative, static PDF inventory."""

from collections import defaultdict, deque
from dataclasses import dataclass
from math import hypot
from typing import Any, cast

import pymupdf

from logo_vectorization.core import (
    ArtifactRef,
    BackgroundEvidence,
    BBox,
    Bounds,
    ComponentKind,
    ContentType,
    ErrorCode,
    Frame,
    Option,
    Page,
    Producer,
    SourceSelector,
    Support,
    VisualComponent,
    component_id,
    page_id,
    pdf_to_page,
)
from logo_vectorization.core.coordinates import Rotation

from ._common import Budget, Preview, ingestion_error

_ACTIONS = {
    "/JavaScript",
    "/Launch",
    "/URI",
    "/SubmitForm",
    "/ImportData",
    "/GoToR",
    "/GoToE",
    "/Rendition",
    "/RichMediaExecute",
    "/Sound",
    "/Movie",
}
_ACTIVE_KEYS = {
    "AA",
    "OpenAction",
    "JavaScript",
    "JS",
    "XFA",
    "EmbeddedFiles",
    "RichMediaContent",
}
_PATH_PAINTS = {"fill-path", "stroke-path"}
_TEXT_PAINTS = {"fill-text", "stroke-text"}


def _preflight(document: pymupdf.Document, budget: Budget) -> set[str]:
    if document.is_encrypted or document.xref_get_key(-1, "Encrypt")[0] != "null":
        raise ingestion_error(ErrorCode.UNSUPPORTED_FEATURE)
    if document.is_repaired or document.page_count < 1:
        raise ingestion_error(ErrorCode.INVALID_INPUT)
    if (
        document.page_count > budget.config.limits.max_pages
        or document.xref_length() > max(4096, budget.components * 4)
    ):
        raise ingestion_error(ErrorCode.LIMIT_EXCEEDED)
    features = set()
    for xref in range(1, document.xref_length()):
        keys = set(document.xref_get_keys(xref))
        if (
            keys & _ACTIVE_KEYS
            or "S" in keys
            and document.xref_get_key(xref, "S")[1] in _ACTIONS
            or "A" in keys
            and document.xref_get_key(xref, "A/S")[1] in _ACTIONS
            or "Names" in keys
            and any(
                document.xref_get_key(xref, f"Names/{key}")[0] != "null"
                for key in ("JavaScript", "EmbeddedFiles")
            )
            or "F" in keys
            and document.xref_is_stream(xref)
            or "Type" in keys
            and document.xref_get_key(xref, "Type")[1] == "/Filespec"
        ):
            raise ingestion_error(ErrorCode.UNSUPPORTED_FEATURE)
        if "SMask" in keys and document.xref_get_key(xref, "Subtype")[1] != "/Image":
            if document.xref_get_key(xref, "SMask")[1] not in {"/None", "null"}:
                features.add("pdf.soft_mask")
    return features


def _preflight_images(page: pymupdf.Page, budget: Budget) -> None:
    # Resources include unused images: they count toward defensive preflight, not the inventory.
    images = page.get_images()
    if len(images) > budget.components:
        raise ingestion_error(ErrorCode.LIMIT_EXCEEDED)
    checked = set()
    pixels = 0
    for xref, mask, width, height, *_ in images:
        if xref not in checked:
            budget.check_pixels(width, height)
            pixels += width * height
            checked.add(xref)
        if mask and mask not in checked:
            document = page.parent
            mask_width = int(document.xref_get_key(mask, "Width")[1])
            mask_height = int(document.xref_get_key(mask, "Height")[1])
            budget.check_pixels(mask_width, mask_height)
            pixels += mask_width * mask_height
            checked.add(mask)
    if pixels > budget.config.limits.max_decoded_pixels_per_page:
        raise ingestion_error(ErrorCode.LIMIT_EXCEEDED)
    budget.charge(pixels * 4)


@dataclass(frozen=True)
class _Path:
    details: dict[str, Any]
    clips: tuple[pymupdf.Rect, ...]
    features: frozenset[str]


class _StrokeRadii(pymupdf.mupdf.FzDevice2):  # type: ignore[misc]  # SWIG has no base-class stubs.
    """Capture actual axis radii so anisotropic strokes keep their extent."""

    def __init__(self) -> None:
        super().__init__()
        self.use_virtual_stroke_path()
        self.radii: list[tuple[float, float]] = []

    def stroke_path(
        self,
        ctx: Any,
        path: Any,
        stroke: Any,
        matrix: Any,
        colorspace: Any,
        color: Any,
        alpha: float,
        color_params: Any,
    ) -> None:
        radius = stroke.linewidth / 2
        self.radii.append(
            (radius * hypot(matrix.a, matrix.c), radius * hypot(matrix.b, matrix.d))
        )


def _smooth_closed_stroke(details: dict[str, Any]) -> bool:
    curves = details["items"]
    if (
        not curves
        or details.get("dashes") != "[] 0"
        or not details.get("width")
        or any(item[0] != "c" for item in curves)
        or any(cap not in {0, 1} for cap in details.get("lineCap", ()))
    ):
        return False
    for previous, following in zip(curves, curves[1:] + curves[:1], strict=True):
        endpoint, start = previous[4], following[1]
        if endpoint != start:
            return False
        incoming, outgoing = endpoint - previous[3], following[2] - start
        lengths = hypot(incoming.x, incoming.y) * hypot(outgoing.x, outgoing.y)
        cross = incoming.x * outgoing.y - incoming.y * outgoing.x
        dot = incoming.x * outgoing.x + incoming.y * outgoing.y
        if not lengths or abs(cross) > lengths * 1e-8 or dot <= 0:
            return False
    return True


def _smooth_stroke_bounds(
    page: pymupdf.Page,
    paints: list[tuple[str, Any]],
    paths: dict[int, _Path],
) -> dict[int, pymupdf.Rect]:
    smooth = {
        seq + (path.details["type"] == "fs"): path.details["rect"]
        for seq, path in paths.items()
        if _smooth_closed_stroke(path.details)
    }
    if not smooth:
        return {}
    orders = [seq for seq, (kind, _) in enumerate(paints) if kind == "stroke-path"]
    device = _StrokeRadii()
    rotation = page.rotation
    if rotation:
        page.set_rotation(0)
    try:
        engine = pymupdf.mupdf
        engine.fz_run_page(page.this, device, engine.FzMatrix(), engine.FzCookie())
        engine.fz_close_device(device)
    finally:
        if rotation:
            page.set_rotation(rotation)
    if len(device.radii) != len(orders):
        return {}
    return {
        order: pymupdf.Rect(path.x0 - rx, path.y0 - ry, path.x1 + rx, path.y1 + ry)
        for order, (rx, ry) in zip(orders, device.radii, strict=True)
        if rx > 0 and ry > 0 and (path := smooth.get(order)) is not None
    }


def _path_context(
    page: pymupdf.Page, unrotated: pymupdf.Rect, budget: Budget
) -> tuple[dict[int, _Path], set[str]]:
    paths: dict[int, _Path] = {}
    features: set[str] = set()
    contexts: list[tuple[int, pymupdf.Rect | None, str | None]] = []
    segments = 0
    for entry in page.get_drawings(extended=True):
        level, paint = int(entry["level"]), entry["type"]
        while contexts and contexts[-1][0] >= level:
            contexts.pop()
        segments += len(entry.get("items", ()))
        if segments > budget.path_segments or len(paths) > budget.components:
            raise ingestion_error(ErrorCode.LIMIT_EXCEEDED)
        if paint == "clip":
            scissor = pymupdf.Rect(entry["scissor"])
            rectangular = len(entry["items"]) == 1 and entry["items"][0][0] == "re"
            tag = None if rectangular else "pdf.complex_clip"
            if scissor != unrotated:
                features.add("pdf.clipped_paint")
            if tag:
                features.add(tag)
            contexts.append((level, scissor, tag))
        elif paint == "group":
            tag = None
            if (
                entry["blendmode"] != "Normal"
                or entry["opacity"] != 1
                or entry["knockout"]
            ):
                tag = "pdf.transparency_group"
                features.add(tag)
            contexts.append((level, None, tag))
        else:
            paths[int(entry["seqno"])] = _Path(
                details=entry,
                clips=tuple(clip for _, clip, _ in contexts if clip is not None),
                features=frozenset(tag for _, _, tag in contexts if tag is not None),
            )
    if len(paths) > budget.components:
        raise ingestion_error(ErrorCode.LIMIT_EXCEEDED)
    return paths, features


def _options(items: dict[str, Any], names: tuple[str, ...]) -> list[Option]:
    return [
        Option(key=f"pdf.{name}", value=value)
        for name in names
        if isinstance((value := items.get(name)), (str, bool, int, float))
    ]


def _path_metadata(path: _Path, stroke_order: int | None) -> tuple[Option, ...]:
    details = path.details
    metadata = _options(
        details,
        ("width", "dashes", "fill_opacity", "stroke_opacity", "even_odd", "level"),
    )
    metadata.append(Option(key="pdf.path_type", value=details["type"]))
    metadata.append(Option(key="pdf.clip_count", value=len(path.clips)))
    if stroke_order is not None:
        metadata.append(Option(key="pdf.stroke_order", value=stroke_order))
    for name, name_on_wire in (("fill", "fill"), ("color", "stroke")):
        if isinstance((color := details.get(name)), tuple):
            metadata.extend(
                Option(key=f"pdf.{name_on_wire}_{index}", value=value)
                for index, value in enumerate(color)
            )
    if isinstance((line_caps := details.get("lineCap")), tuple):
        metadata.extend(
            Option(key=f"pdf.line_cap_{index}", value=value)
            for index, value in enumerate(line_caps)
        )
    if isinstance((join := details.get("lineJoin")), (int, float)):
        metadata.append(Option(key="pdf.line_join", value=join))
    if isinstance((closed := details.get("closePath")), bool):
        metadata.append(Option(key="pdf.close_path", value=closed))
    return tuple(metadata)


def _native_rect(
    rect: pymupdf.Rect, crop: Bounds, scale_x: float, scale_y: float
) -> Bounds:
    left, _, _, top = crop.root
    return Bounds(
        (
            left + rect.x0 / scale_x,
            top - rect.y1 / scale_y,
            left + rect.x1 / scale_x,
            top - rect.y0 / scale_y,
        )
    )


def _normalized(rect: pymupdf.Rect, displayed: pymupdf.Rect) -> BBox:
    return BBox(
        (
            max(0.0, rect.x0 / displayed.width),
            max(0.0, rect.y0 / displayed.height),
            min(1.0, rect.x1 / displayed.width),
            min(1.0, rect.y1 / displayed.height),
        )
    )


def _background(
    component: VisualComponent, path: _Path, page: pymupdf.Rect
) -> BackgroundEvidence | None:
    details = path.details
    items, fill = details["items"], details.get("fill")
    if (
        details["type"] not in {"f", "fs"}
        or details["fill_opacity"] != 1
        or path.features
        or len(items) != 1
        or items[0][0] != "re"
        or not isinstance(fill, tuple)
        or len(fill) != 3
    ):
        return None
    if (
        details["type"] == "fs"
        and details["stroke_opacity"] > 0
        and details["width"] > 0.01 * min(page.width, page.height)
    ):
        return None
    fill_rect = pymupdf.Rect(items[0][1]) & page
    for clip in path.clips:
        fill_rect &= clip
    coverage = min(1.0, fill_rect.get_area() / page.get_area())
    if coverage < 0.95:
        return None
    return BackgroundEvidence(
        bbox=component.bbox,
        coverage=coverage,
        paint_order=component.paint_order,
        srgb=fill,
        alpha=1,
    )


def _inventory(
    page: pymupdf.Page,
    source: ArtifactRef,
    identifier: str,
    producer: Producer,
    crop: Bounds,
    unrotated: pymupdf.Rect,
    budget: Budget,
    features: set[str],
) -> tuple[tuple[VisualComponent, ...], tuple[BackgroundEvidence, ...]]:
    paints = page.get_bboxlog()
    if len(paints) > budget.components:
        raise ingestion_error(ErrorCode.LIMIT_EXCEEDED)
    paths, path_features = _path_context(page, unrotated, budget)
    features.update(path_features)
    stroke_bounds = _smooth_stroke_bounds(page, paints, paths)
    text = {span["seqno"]: span for span in page.get_texttrace()}
    has_image_paint = any(paint == "fill-image" for paint, _ in paints)
    image_info: dict[tuple[float, ...], deque[dict[str, Any]]] = defaultdict(deque)
    if has_image_paint:
        for occurrence in page.get_image_info():
            image_info[tuple(occurrence["bbox"])].append(occurrence)
    scale_x = unrotated.width / (crop.root[2] - crop.root[0])
    scale_y = unrotated.height / (crop.root[3] - crop.root[1])
    components: list[VisualComponent] = []
    backgrounds: list[BackgroundEvidence] = []
    consumed_strokes: set[int] = set()
    used_image_pixels = 0

    for seq, (paint, raw_bbox) in enumerate(paints):
        if paint == "ignore-text" or seq in consumed_strokes:
            continue
        rect = stroke_bounds.get(seq, pymupdf.Rect(raw_bbox))
        paths_record = paths.get(seq)
        metadata: tuple[Option, ...] = ()
        kind, support = ComponentKind.OTHER, Support.UNSUPPORTED
        if paint in _PATH_PAINTS:
            kind, support = ComponentKind.PATH, Support.SUPPORTED
            if paths_record is None:
                support = Support.UNKNOWN
                features.add("pdf.path_metadata_unavailable")
            else:
                path = paths_record.details
                stroke_order = None
                if (
                    path["type"] == "fs"
                    and seq + 1 < len(paints)
                    and paints[seq + 1][0] == "stroke-path"
                ):
                    stroke_order = seq + 1
                    consumed_strokes.add(stroke_order)
                    stroke_rect = stroke_bounds.get(
                        stroke_order, pymupdf.Rect(paints[stroke_order][1])
                    )
                    if path["fill_opacity"] <= 0:
                        rect = stroke_rect
                    elif path["stroke_opacity"] > 0:
                        rect |= stroke_rect
                if all(
                    (path.get(alpha) or 0) <= 0
                    for alpha in ("fill_opacity", "stroke_opacity")
                ):
                    continue
                metadata = _path_metadata(paths_record, stroke_order)
                if paths_record.features:
                    support = Support.UNKNOWN
        elif paint in _TEXT_PAINTS:
            if text.get(seq, {}).get("opacity") == 0:
                continue
            kind, support = ComponentKind.TEXT, Support.UNKNOWN
            metadata = tuple(
                _options(text.get(seq, {}), ("opacity", "wmode", "size", "colorspace"))
            )
        elif paint == "fill-image":
            kind, support = ComponentKind.IMAGE, Support.SUPPORTED
            matching = image_info.get(tuple(raw_bbox))
            info = matching.popleft() if matching else None
            if info is None:
                support = Support.UNKNOWN
                features.add("pdf.image_metadata_unavailable")
            if info is not None:
                width, height = int(info["width"]), int(info["height"])
                budget.check_pixels(width, height)
                used_image_pixels += width * height
                if used_image_pixels > budget.config.limits.max_decoded_pixels_per_page:
                    raise ingestion_error(ErrorCode.LIMIT_EXCEEDED)
                metadata = tuple(
                    _options(info, ("width", "height", "colorspace", "bpc", "number"))
                    + [Option(key="pdf.has_mask", value=bool(info.get("has-mask")))]
                    + [
                        Option(key=f"pdf.image_transform_{index}", value=value)
                        for index, value in enumerate(info["transform"])
                    ]
                )
        else:
            features.add(
                "pdf.shading" if paint == "fill-shade" else "pdf.unknown_paint"
            )
        if (
            kind in {ComponentKind.IMAGE, ComponentKind.TEXT}
            and "pdf.clipped_paint" in path_features
        ):
            support = Support.UNKNOWN
            features.add("pdf.nonpath_clip_unresolved")
        if not rect.is_valid or rect.is_empty or rect.is_infinite:
            continue
        visible = rect & unrotated
        if paths_record:
            for clip in paths_record.clips:
                visible &= clip
        if visible.is_empty:
            continue
        rotated = (visible * page.rotation_matrix) & page.rect
        if rotated.is_empty:
            continue
        component = VisualComponent(
            id=component_id(identifier, seq),
            page_id=identifier,
            paint_order=seq,
            bbox=_normalized(rotated, page.rect),
            kind=kind,
            support=support,
            native_bbox=_native_rect(rect, crop, scale_x, scale_y),
            native_frame=Frame.PDF_USER,
            source_ref=SourceSelector(
                artifact=source,
                page_index=page.number,
                adapter=producer,
                object_key=f"paint:{seq}",
            ),
            metadata=metadata,
        )
        if (
            not components
            and paths_record
            and (evidence := _background(component, paths_record, unrotated))
        ):
            backgrounds.append(evidence)
        components.append(component)
    # Include inline images and repeated display occurrences in the decoded work budget.
    budget.charge(used_image_pixels * 4)
    return tuple(components), tuple(backgrounds)


def _content_type(
    components: tuple[VisualComponent, ...], features: set[str]
) -> ContentType:
    kinds = {component.kind for component in components}
    if "pdf.nonpath_clip_unresolved" in features and ComponentKind.PATH not in kinds:
        return ContentType.UNSUPPORTED
    raster = ComponentKind.IMAGE in kinds
    vector = bool(kinds & {ComponentKind.PATH, ComponentKind.TEXT})
    if raster and vector:
        return ContentType.HYBRID
    if raster:
        return ContentType.RASTER
    if vector:
        return ContentType.VECTOR
    return ContentType.UNSUPPORTED if features or components else ContentType.EMPTY


def _page(
    page: pymupdf.Page,
    source: ArtifactRef,
    identifier: str,
    budget: Budget,
    document_features: set[str],
) -> tuple[Page, Preview]:
    _preflight_images(page, budget)
    crop_box, media_box = page.cropbox, page.mediabox
    crop = Bounds(
        (
            max(crop_box.x0, media_box.x0),
            max(media_box.y1 - crop_box.y1, media_box.y0),
            min(crop_box.x1, media_box.x1),
            min(media_box.y1 - crop_box.y0, media_box.y1),
        )
    )
    rotation = cast(Rotation, page.rotation)
    displayed = page.rect
    unrotated = displayed * page.derotation_matrix
    if displayed.is_empty or unrotated.is_empty:
        raise ingestion_error(ErrorCode.INVALID_INPUT)
    identifier = page_id(identifier, page.number)
    producer = Producer(name="pymupdf", version=pymupdf.__version__)
    features = set(document_features)
    components, backgrounds = _inventory(
        page, source, identifier, producer, crop, unrotated, budget, features
    )
    width, height = budget.preview_dimensions(displayed.width, displayed.height)
    budget.check_pixels(width, height)
    budget.charge(width * height * 4)
    matrix = pymupdf.Matrix(width / displayed.width, height / displayed.height)
    bounds = (displayed * matrix).irect
    if (bounds.width, bounds.height) != (width, height):
        raise ingestion_error(ErrorCode.LIMIT_EXCEEDED)
    pixmap = page.get_pixmap(
        matrix=matrix, alpha=True, annots=False, colorspace=pymupdf.csRGB
    )
    if (pixmap.width, pixmap.height) != (width, height):
        raise ingestion_error(ErrorCode.LIMIT_EXCEEDED)
    preview = Preview.create(pixmap.tobytes("png"), width, height)
    crop_width, crop_height = crop.root[2] - crop.root[0], crop.root[3] - crop.root[1]
    if rotation in {90, 270}:
        crop_width, crop_height = crop_height, crop_width
    return (
        Page(
            id=identifier,
            index=page.number,
            width=crop_width,
            height=crop_height,
            native_units="pdf_user_unit",
            native_bounds=crop,
            rotation=rotation,
            native_to_page=pdf_to_page(crop, rotation),
            content_type=_content_type(components, features),
            components=components,
            preview=preview.ref,
            backgrounds=backgrounds,
            unsupported_features=tuple(sorted(features)),
            metadata=(Option(key="pdf.user_unit", value=displayed.width / crop_width),),
        ),
        preview,
    )


def pdf_pages(
    data: bytes, source: ArtifactRef, identifier: str, budget: Budget
) -> tuple[tuple[Page, Preview], ...]:
    if not data.rstrip().endswith(b"%%EOF"):
        raise ingestion_error(ErrorCode.INVALID_INPUT)
    with pymupdf.open(stream=data, filetype="pdf") as document:
        features = _preflight(document, budget)
        return tuple(
            _page(page, source, identifier, budget, features) for page in document
        )
