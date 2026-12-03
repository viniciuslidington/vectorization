"""Trace isolated color/opacity masks in a bounded local subprocess."""

import re
import resource
import sys
import warnings
from collections.abc import Iterator
from importlib.metadata import version
from io import BytesIO
from xml.etree import ElementTree as ET

import vtracer  # type: ignore[import-untyped]
from PIL import Image, ImageChops, ImageCms

from logo_vectorization.core import BackgroundPolicy, ErrorCode, Route

from ._palette import IndexedCrop, grayscale_bands, index_crop, opaque_backdrop
from ._protocol import Request, Response, TraceError

_SVG = "http://www.w3.org/2000/svg"
_GEOMETRY = re.compile(r"[MLHVCSQTAZmlhvcsqtaz0-9Ee+.,\-\s]+")
_OFFSET = re.compile(r"translate\((-?[0-9]+(?:\.[0-9]+)?),(-?[0-9]+(?:\.[0-9]+)?)\)")
_COMMANDS = re.compile("[MLHVCSQTAZ]", re.IGNORECASE)


def _cap(kind: int, limit: int) -> None:
    _, hard = resource.getrlimit(kind)
    resource.setrlimit(
        kind, (min(hard, limit) if hard != resource.RLIM_INFINITY else limit,) * 2
    )


def _color(path: Image.Image) -> tuple[Image.Image, str]:
    profile = path.info.get("icc_profile")
    normalized = path.convert("RGBA")
    if not profile:
        return normalized, "srgb_assumed"
    try:
        source = ImageCms.ImageCmsProfile(BytesIO(profile))
        rgb = path.convert("L" if path.mode in {"L", "LA", "1"} else "RGB")
        transformed = ImageCms.profileToProfile(
            rgb,
            source,
            ImageCms.createProfile("sRGB"),
            outputMode="RGB",
            renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC,
        )
        if transformed is None:
            raise TraceError(ErrorCode.UNSUPPORTED_FEATURE)
        transformed.putalpha(normalized.getchannel("A"))
    except (OSError, TypeError, ValueError, ImageCms.PyCMSError):
        raise TraceError(ErrorCode.UNSUPPORTED_FEATURE) from None
    return transformed, "icc_to_srgb"


def _paths(ink: Image.Image, mode: str) -> tuple[tuple[str, str, str], ...]:
    buffer = BytesIO()
    ImageChops.invert(ink).save(buffer, format="PNG")
    data: str = vtracer.convert_raw_image_to_svg(
        buffer.getvalue(),
        img_format="png",
        colormode="binary",
        mode=mode,
        filter_speckle=0,
        path_precision=5,
    )
    if "<!DOCTYPE" in data.upper() or "<!ENTITY" in data.upper():
        raise TraceError(ErrorCode.EXTRACTION_FAILED)
    root = ET.fromstring(data)
    if root.tag != f"{{{_SVG}}}svg":
        raise TraceError(ErrorCode.EXTRACTION_FAILED)
    paths = []
    for child in root:
        d = child.get("d", "")
        offset = _OFFSET.fullmatch(child.get("transform", "translate(0,0)"))
        if (
            child.tag != f"{{{_SVG}}}path"
            or child.get("fill") != "#000000"
            or offset is None
        ):
            raise TraceError(ErrorCode.EXTRACTION_FAILED)
        if not d.strip():
            paths.append(("", offset[1], offset[2]))
            continue
        if not _GEOMETRY.fullmatch(d):
            raise TraceError(ErrorCode.EXTRACTION_FAILED)
        paths.append((d, offset[1], offset[2]))
    return tuple(paths)


def _nondegenerate(path: str) -> bool:
    subpaths = re.split("[Mm]", path)[1:]
    return bool(subpaths) and all(
        len(_COMMANDS.findall(part)) >= 3 for part in subpaths
    )


def _indexed_layers(indexed: IndexedCrop) -> Iterator[tuple[str, int, Image.Image]]:
    for slot, (r, g, b) in enumerate(indexed.palette):
        selected = indexed.indices.point([255 if i == slot else 0 for i in range(256)])
        color = f"#{r:02x}{g:02x}{b:02x}"
        for opacity in indexed.alpha_levels[1:]:
            layer = indexed.alpha.point(
                [255 if i == opacity else 0 for i in range(256)]
            )
            yield color, opacity, ImageChops.multiply(layer, selected)


def _gray_color(value: int) -> str:
    return "#" + f"{value:02x}" * 3


def _rgb_color(color: tuple[int, int, int]) -> str:
    r, g, b = color
    return f"#{r:02x}{g:02x}{b:02x}"


def _opaque_color_layers(
    indexed: IndexedCrop, backdrop: tuple[float, ...]
) -> tuple[str, Iterator[tuple[str, int, Image.Image]]]:
    # Each layer also covers the pixels of the layers above it. Adjacent
    # colors then blend over paint, with full opacity at their shared edges.
    order = sorted(
        range(len(indexed.palette)),
        key=lambda slot: sum(
            (value - base) ** 2
            for value, base in zip(indexed.palette[slot], backdrop, strict=True)
        ),
    )
    rank = {slot: position for position, slot in enumerate(order)}
    layers = (
        (
            _rgb_color(indexed.palette[slot]),
            255,
            indexed.indices.point(
                [255 if rank.get(index, 0) >= position else 0 for index in range(256)]
            ),
        )
        for position, slot in enumerate(order[1:], 1)
    )
    return _rgb_color(indexed.palette[order[0]]), layers


def _grayscale_layers(
    indices: Image.Image, colors: tuple[int, ...]
) -> Iterator[tuple[str, int, Image.Image]]:
    for slot in reversed(range(len(colors))):
        yield (
            _gray_color(colors[slot]),
            255,
            indices.point([255 if i <= slot else 0 for i in range(256)]),
        )


def _trace(
    request: Request, payload: bytes, mask_payload: bytes = b""
) -> tuple[bytes, Response]:
    isolated, settings, limits = (
        request.isolated,
        request.settings,
        request.config.limits,
    )
    crop = isolated.crop
    if isolated.route != Route.RASTER_TRACING or crop is None:
        raise TraceError(ErrorCode.UNSUPPORTED_FEATURE)
    if not crop.artifact.verifies(payload):
        raise TraceError(ErrorCode.INVALID_INPUT)
    pixel_count = crop.width * crop.height
    output_limit = limits.max_decompressed_bytes_per_document or 256 * 1024 * 1024
    rss_limit = limits.max_worker_rss_bytes or 1024**3
    if pixel_count > min(
        settings.max_pixels, limits.max_decoded_pixels_per_page
    ) or pixel_count * 24 > min(settings.max_working_bytes, rss_limit):
        raise TraceError(ErrorCode.LIMIT_EXCEEDED)
    if sys.platform.startswith("linux"):
        _cap(resource.RLIMIT_AS, rss_limit)
    _cap(resource.RLIMIT_FSIZE, output_limit + 4096)

    mask = None
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(BytesIO(payload), formats=["PNG"]) as image:
            if (
                image.size != (crop.width, crop.height)
                or getattr(image, "n_frames", 1) != 1
            ):
                raise TraceError(ErrorCode.INVALID_INPUT)
            rgba, color_source = _color(image)
        if mask_payload:
            reference = isolated.mask
            if reference is None or not reference.artifact.verifies(mask_payload):
                raise TraceError(ErrorCode.INVALID_INPUT)
            if reference.width * reference.height > limits.max_decoded_pixels_per_page:
                raise TraceError(ErrorCode.LIMIT_EXCEEDED)
            with Image.open(BytesIO(mask_payload), formats=["PNG"]) as image:
                if image.size != (reference.width, reference.height):
                    raise TraceError(ErrorCode.INVALID_INPUT)
                xx, yx, xy, yy, tx, ty = crop.to_page.then(
                    reference.to_page.inverse()
                ).coefficients
                if xx <= 0 or yy <= 0 or yx != 0 or xy != 0:
                    raise TraceError(ErrorCode.UNSUPPORTED_FEATURE)
                mask = (
                    image.convert("L")
                    .transform(
                        rgba.size,
                        Image.Transform.AFFINE,
                        (xx, xy, tx, yx, yy, ty),
                        Image.Resampling.NEAREST,
                    )
                    .point([0] * 128 + [255] * 128)
                )
    xmin, ymin, width, height = (
        isolated.local_to_page.inverse().bounds(isolated.bbox).root
    )
    if abs(xmin) > 1e-7 or abs(ymin) > 1e-7:
        raise TraceError(ErrorCode.INVALID_INPUT)
    transform = crop.to_page.then(isolated.local_to_page.inverse())
    root = ET.Element(
        "svg",
        {
            "xmlns": _SVG,
            "width": repr(width),
            "height": repr(height),
            "viewBox": f"0 0 {width!r} {height!r}",
            "overflow": "hidden",
        },
    )
    content = ET.SubElement(
        root,
        "g",
        {"transform": "matrix(" + " ".join(map(repr, transform.coefficients)) + ")"},
    )
    colors: list[str] = []
    alpha_levels: tuple[int, ...]
    base_color = None
    if request.paint == "compact":
        if mask is None or isolated.background != BackgroundPolicy.PRESERVE:
            raise TraceError(ErrorCode.UNSUPPORTED_FEATURE)
        indices, bands, background = grayscale_bands(rgba, mask)
        base_color = _gray_color(background)
        layers = _grayscale_layers(indices, bands)
        alpha_levels = (0, 255)
        palette_review = False
    elif request.paint == "layered":
        if (
            mask is None
            or isolated.background != BackgroundPolicy.PRESERVE
            or rgba.getchannel("A").getextrema() != (255, 255)
        ):
            raise TraceError(ErrorCode.UNSUPPORTED_FEATURE)
        backdrop = opaque_backdrop(rgba.convert("RGB"), mask)
        indexed = index_crop(rgba, settings)
        base_color, layers = _opaque_color_layers(indexed, backdrop)
        alpha_levels = indexed.alpha_levels
        palette_review = indexed.review
    else:
        indexed = index_crop(rgba, settings, mask)
        layers = _indexed_layers(indexed)
        alpha_levels = indexed.alpha_levels
        palette_review = indexed.review
    if base_color is not None:
        colors.append(base_color)
        ET.SubElement(
            content,
            "rect",
            {"width": str(crop.width), "height": str(crop.height), "fill": base_color},
        )
    paths = commands = 0
    fallback = False
    command_limit = limits.max_path_segments_per_page or 250_000
    path_limit = limits.max_components_per_page or 50_000
    for color, opacity, ink in layers:
        box = ink.getbbox()
        if box is None:
            continue
        tight = ink.crop(box)
        traces = _paths(tight, settings.mode)
        if settings.mode == "polygon" and (
            not traces or any(not _nondegenerate(d) for d, _, _ in traces)
        ):
            traces = _paths(tight, "none")
            fallback = True
        if not traces or any(not _nondegenerate(d) for d, _, _ in traces):
            raise TraceError(ErrorCode.EXTRACTION_FAILED)
        if color not in colors:
            colors.append(color)
        for d, dx, dy in traces:
            paths += 1
            commands += len(_COMMANDS.findall(d))
            if paths > path_limit or commands > command_limit:
                raise TraceError(ErrorCode.LIMIT_EXCEEDED)
            attrs = {
                "d": d,
                "fill": color,
                "fill-rule": "evenodd",
                "transform": f"translate({box[0] + float(dx)!r} {box[1] + float(dy)!r})",
            }
            if opacity != 255:
                attrs["fill-opacity"] = repr(opacity / 255)
            ET.SubElement(content, "path", attrs)
    if not paths:
        raise TraceError(ErrorCode.EXTRACTION_FAILED)
    svg = ET.tostring(root, encoding="utf-8") + b"\n"
    if len(svg) > output_limit:
        raise TraceError(ErrorCode.LIMIT_EXCEEDED)
    return svg, Response(
        engine_version=version("vtracer"),
        color_source=color_source,
        colors=tuple(colors),
        alpha_levels=alpha_levels,
        paths=paths,
        commands=commands,
        palette_review=palette_review,
        used_pixel_fallback=fallback,
    )


def main() -> None:
    try:
        request = Request.model_validate_json(sys.stdin.buffer.readline())
        cap = (
            request.config.limits.max_decompressed_bytes_per_document
            or 256 * 1024 * 1024
        )
        data = sys.stdin.buffer.read(cap + 1)
        if len(data) > cap:
            raise TraceError(ErrorCode.LIMIT_EXCEEDED)
        if request.mask_bytes:
            if request.mask_bytes >= len(data):
                raise TraceError(ErrorCode.INVALID_INPUT)
            svg, result = _trace(
                request, data[: -request.mask_bytes], data[-request.mask_bytes :]
            )
        else:
            svg, result = _trace(request, data)
    except TraceError as error:
        result, svg = Response(code=error.code), b""
    except (MemoryError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        result, svg = Response(code=ErrorCode.LIMIT_EXCEEDED), b""
    except (OSError, ValueError):
        result, svg = Response(code=ErrorCode.INVALID_INPUT), b""
    except Exception:
        result, svg = Response(code=ErrorCode.EXTRACTION_FAILED), b""
    sys.stdout.buffer.write(result.model_dump_json().encode() + b"\n")
    sys.stdout.buffer.write(svg)


if __name__ == "__main__":
    main()
