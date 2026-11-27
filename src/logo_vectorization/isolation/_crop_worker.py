"""Decode one original raster and crop it without resampling."""

import resource
import sys
import warnings
from io import BytesIO

from PIL import Image, ImageOps

from logo_vectorization.core import ErrorCode

from ._crop import CropError, CropRequest, CropResponse


def _cap(kind: int, value: int) -> None:
    _, hard = resource.getrlimit(kind)
    value = min(value, hard) if hard != resource.RLIM_INFINITY else value
    resource.setrlimit(kind, (value, value))


def _embedded(request: CropRequest, payload: bytes) -> Image.Image:
    import pymupdf

    assert request.page_index is not None and request.image_number is not None
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
    with pymupdf.open(stream=payload, filetype="pdf") as document:
        if (
            document.is_encrypted
            or document.is_repaired
            or request.page_index >= document.page_count
        ):
            raise CropError(ErrorCode.INVALID_INPUT)
        page = document[request.page_index]
        occurrences = page.get_image_info(xrefs=True)
        matches = [
            info for info in occurrences if info["number"] == request.image_number
        ]
        if len(matches) != 1 or not (xref := matches[0].get("xref")):
            raise CropError(ErrorCode.UNSUPPORTED_FEATURE)
        selected = matches[0]
        # MuPDF matches resources by image digest. Repeated colors with different
        # soft masks can share that digest, so require an unambiguous alpha source.
        if any(
            info["number"] != selected["number"]
            and info["digest"] == selected["digest"]
            and (info.get("has-mask") or selected.get("has-mask"))
            for info in occurrences
        ):
            raise CropError(ErrorCode.UNSUPPORTED_FEATURE)
        if (selected["width"], selected["height"]) != (
            request.width,
            request.height,
        ):
            raise CropError(ErrorCode.INVALID_INPUT)
        entry = document.extract_image(xref)
        with Image.open(
            BytesIO(entry["image"]), formats=["PNG", "JPEG", "WEBP"]
        ) as source:
            source.load()
            image = source.copy()
        if mask_xref := entry.get("smask"):
            mask_entry = document.extract_image(mask_xref)
            with Image.open(
                BytesIO(mask_entry["image"]), formats=["PNG", "JPEG"]
            ) as mask:
                if mask.size != image.size:
                    raise CropError(ErrorCode.UNSUPPORTED_FEATURE)
                if image.mode not in {"L", "RGB"}:
                    raise CropError(ErrorCode.UNSUPPORTED_FEATURE)
                image.putalpha(mask.convert("L"))
        elif selected.get("has-mask") and "A" not in image.getbands():
            raise CropError(ErrorCode.UNSUPPORTED_FEATURE)
        return image


def _decode(request: CropRequest, payload: bytes) -> Image.Image:
    if request.page_index is not None:
        return _embedded(request, payload)
    with Image.open(BytesIO(payload), formats=["PNG", "JPEG", "WEBP"]) as source:
        if (
            getattr(source, "n_frames", 1) != 1
            or source.width * source.height != request.width * request.height
        ):
            raise CropError(ErrorCode.INVALID_INPUT)
        return ImageOps.exif_transpose(source)


def _crop(request: CropRequest, payload: bytes) -> tuple[bytes, bool]:
    limits = request.config.limits
    decoded = limits.max_decompressed_bytes_per_document or 256 * 1024 * 1024
    if sys.platform.startswith("linux"):
        _cap(resource.RLIMIT_AS, limits.max_worker_rss_bytes or 1024 * 1024 * 1024)
    _cap(resource.RLIMIT_FSIZE, decoded + 4096)
    pixels = request.width * request.height
    if pixels > limits.max_decoded_pixels_per_page or pixels * 12 > decoded:
        raise CropError(ErrorCode.LIMIT_EXCEEDED)
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        image = _decode(request, payload)
    if image.size != (request.width, request.height):
        raise CropError(ErrorCode.INVALID_INPUT)
    if image.mode not in {"1", "L", "LA", "P", "RGB", "RGBA", "I;16"}:
        raise CropError(ErrorCode.UNSUPPORTED_FEATURE)
    if image.mode == "P":
        image = image.convert("RGBA")
    elif "transparency" in image.info and image.mode in {"L", "RGB"}:
        image = image.convert("LA" if image.mode == "L" else "RGBA")
    transparent_border = False
    if "A" in image.getbands():
        alpha = image.getchannel("A")
        w, h = image.size
        edges = ((0, 0, w, 1), (0, h - 1, w, h), (0, 0, 1, h), (w - 1, 0, w, h))
        transparent_border = all(
            alpha.crop(edge).getextrema()[1] == 0 for edge in edges
        )
    left, top, right, bottom = request.bounds.root
    if right > image.width or bottom > image.height:
        raise CropError(ErrorCode.INVALID_INPUT)
    result = image.crop((left, top, right, bottom))
    profile = result.info.get("icc_profile")
    result.info.clear()
    output = BytesIO()
    image_args = (
        {"icc_profile": profile} if isinstance(profile, bytes) and profile else {}
    )
    result.save(output, format="PNG", **image_args)
    if output.tell() > decoded:
        raise CropError(ErrorCode.LIMIT_EXCEEDED)
    return output.getvalue(), transparent_border


def main() -> None:
    try:
        request = CropRequest.model_validate_json(sys.stdin.buffer.readline())
        limit = request.config.limits.max_input_bytes
        payload = sys.stdin.buffer.read(limit + 1)
        if len(payload) > limit:
            raise CropError(ErrorCode.LIMIT_EXCEEDED)
        png, transparent = _crop(request, payload)
        response = CropResponse(transparent_border=transparent)
    except CropError as error:
        response, png = CropResponse(code=error.code), b""
    except (MemoryError, Image.DecompressionBombWarning, Image.DecompressionBombError):
        response, png = CropResponse(code=ErrorCode.LIMIT_EXCEEDED), b""
    except (OSError, ValueError):
        response, png = CropResponse(code=ErrorCode.INVALID_INPUT), b""
    except Exception:
        response, png = CropResponse(code=ErrorCode.INTERNAL_ERROR), b""
    sys.stdout.buffer.write(response.model_dump_json().encode() + b"\n")
    sys.stdout.buffer.write(png)


if __name__ == "__main__":
    main()
