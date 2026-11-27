"""Bounded subprocess for native PDF extraction."""

import resource
import sys

from logo_vectorization.core import ErrorCode

from ._pdf import extract_pdf
from ._protocol import NativeError, Request, Response


def _cap(kind: int, limit: int) -> None:
    _, hard = resource.getrlimit(kind)
    if hard != resource.RLIM_INFINITY:
        limit = min(limit, hard)
    resource.setrlimit(kind, (limit, limit))


def main() -> None:
    try:
        request = Request.model_validate_json(sys.stdin.buffer.readline())
        limits = request.config.limits
        payload = sys.stdin.buffer.read(limits.max_input_bytes + 1)
        if len(payload) > limits.max_input_bytes:
            raise NativeError(ErrorCode.LIMIT_EXCEEDED)
        output_limit = limits.max_decompressed_bytes_per_document or 256 * 1024 * 1024
        _cap(resource.RLIMIT_FSIZE, output_limit + 4096)
        if sys.platform.startswith("linux"):
            _cap(resource.RLIMIT_AS, limits.max_worker_rss_bytes or 1024 * 1024 * 1024)
        svg, width, height, version = extract_pdf(payload, request.logo, request.config)
        response = Response(width=width, height=height, engine_version=version)
    except NativeError as error:
        response, svg = Response(code=error.code), b""
    except MemoryError:
        response, svg = Response(code=ErrorCode.LIMIT_EXCEEDED), b""
    except (OSError, ValueError):
        response, svg = Response(code=ErrorCode.INVALID_INPUT), b""
    except Exception:
        response, svg = Response(code=ErrorCode.EXTRACTION_FAILED), b""
    sys.stdout.buffer.write(response.model_dump_json().encode() + b"\n")
    sys.stdout.buffer.write(svg)


if __name__ == "__main__":
    main()
