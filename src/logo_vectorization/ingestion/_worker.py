"""One-shot worker for bounded native parser and renderer execution."""

import resource
import sys
import warnings

import pymupdf
from PIL import Image
from PIL import __version__ as pillow_version
from pydantic import ValidationError

from logo_vectorization.core import (
    Document,
    ErrorCode,
    Producer,
    SourceFormat,
    SourceSelector,
    StageError,
    document_id,
    page_id,
)

from ._common import (
    MAX_RESPONSE_JSON,
    Budget,
    Request,
    Response,
    identify,
    ingestion_error,
)
from ._pdf import pdf_pages
from ._raster import raster_page


def _set_cap(kind: int, limit: int) -> None:
    _, hard = resource.getrlimit(kind)
    actual = limit if hard == resource.RLIM_INFINITY else min(limit, hard)
    resource.setrlimit(kind, (actual, actual))


def _inspect(request: Request, data: bytes) -> None:
    source = request.source.artifact
    format_ = identify(data)
    identifier = document_id(source.sha256)
    budget = Budget(request.config)
    # The worker uses address-space limiting on Linux and bounds the spool file on POSIX.
    # macOS uses the process deadline and semantic limits, plus Seatbelt when available.
    if sys.platform.startswith("linux"):
        _set_cap(resource.RLIMIT_AS, budget.memory_bytes)
    _set_cap(resource.RLIMIT_FSIZE, budget.decompressed_bytes + MAX_RESPONSE_JSON)
    if format_ == SourceFormat.PDF:
        pymupdf.TOOLS.mupdf_display_errors(False)
        pymupdf.TOOLS.mupdf_display_warnings(False)
        inspected = pdf_pages(data, source, identifier, budget)
    else:
        selector = SourceSelector(
            artifact=source,
            page_index=0,
            adapter=Producer(name="pillow", version=pillow_version),
            object_key="frame:0",
        )
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            inspected = (
                raster_page(data, format_, selector, page_id(identifier, 0), budget),
            )
    document = Document(
        id=identifier,
        sha256=source.sha256,
        source_format=format_,
        source_ref=source,
        pages=tuple(page for page, _ in inspected),
    )
    encoded = Response(document=document).model_dump_json().encode()
    previews = tuple(preview.content for _, preview in inspected)
    if (
        len(encoded) >= MAX_RESPONSE_JSON
        or sum(map(len, previews)) > budget.decompressed_bytes
    ):
        raise ingestion_error(ErrorCode.LIMIT_EXCEEDED)
    sys.stdout.buffer.write(encoded + b"\n")
    for preview in previews:
        sys.stdout.buffer.write(preview)


def main() -> None:
    try:
        request = Request.model_validate_json(sys.stdin.buffer.readline())
        data = sys.stdin.buffer.read(request.config.limits.max_input_bytes + 1)
        if len(data) > request.config.limits.max_input_bytes:
            raise ingestion_error(ErrorCode.LIMIT_EXCEEDED)
        _inspect(request, data)
        return
    except StageError as error:
        issue = error.issue
    except (MemoryError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        issue = ingestion_error(ErrorCode.LIMIT_EXCEEDED).issue
    except (
        OSError,
        ValidationError,
        ValueError,
        pymupdf.FileDataError,
        pymupdf.EmptyFileError,
    ):
        issue = ingestion_error(ErrorCode.INVALID_INPUT).issue
    except Exception:
        issue = ingestion_error(ErrorCode.INTERNAL_ERROR).issue
    sys.stdout.buffer.write(Response(issue=issue).model_dump_json().encode() + b"\n")


if __name__ == "__main__":
    main()
