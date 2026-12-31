"""M04 adapter implementing the v1 VectorExtractor protocol."""

from collections.abc import Mapping
from subprocess import DEVNULL, TimeoutExpired, run
from tempfile import TemporaryDirectory, TemporaryFile
from typing import Protocol

from pydantic import ValidationError

from logo_vectorization._local_worker import run_worker_subprocess, worker_command
from logo_vectorization.core import (
    ArtifactRef,
    Bounds,
    Config,
    ErrorCode,
    IsolatedLogo,
    Issue,
    Option,
    Producer,
    Route,
    Scope,
    Stage,
    StageError,
    Strategy,
    VectorAsset,
    asset_id,
    digest_bytes,
)
from logo_vectorization.isolation import PaintRole, read_selection

from ._protocol import NativeError, Request, Response


class ExtractionArtifacts(Protocol):
    def read(self, reference: ArtifactRef, *, max_bytes: int) -> bytes: ...
    def publish(self, artifacts: Mapping[ArtifactRef, bytes]) -> None: ...


def _issue(logo: IsolatedLogo, code: ErrorCode) -> StageError:
    return StageError(
        Issue.create(code, Scope.INSTANCE, Stage.EXTRACTION, logo.logo_id)
    )


class NativePdfExtractor:
    """Export selected source PDF operations as a standalone SVG candidate."""

    def __init__(self, artifacts: ExtractionArtifacts) -> None:
        self._artifacts = artifacts

    def extract_vector(self, isolated: IsolatedLogo, config: Config) -> VectorAsset:
        if isolated.route != Route.NATIVE_EXTRACTION:
            raise _issue(isolated, ErrorCode.UNSUPPORTED_FEATURE)
        source = isolated.source_ref.artifact
        if source.content_type not in {"application/pdf", "application/octet-stream"}:
            raise _issue(isolated, ErrorCode.UNSUPPORTED_FEATURE)

        try:
            selection = read_selection(isolated)
            if not selection.paints:
                raise NativeError(ErrorCode.INVALID_INPUT)
            svg, response = self._render(isolated, config)
        except NativeError as error:
            raise _issue(isolated, error.code) from None
        except StageError as error:
            raise _issue(isolated, error.issue.code) from None
        except (OSError, KeyError, ValueError):
            raise _issue(isolated, ErrorCode.INVALID_INPUT) from None
        assert (
            response.width is not None
            and response.height is not None
            and response.engine_version is not None
        )
        digest = digest_bytes(svg)
        reference = ArtifactRef(
            key=f"svg/{digest}.svg",
            content_type="image/svg+xml",
            sha256=digest,
            size_bytes=len(svg),
        )
        strategy = Strategy.NATIVE_EXTRACTION
        asset = VectorAsset(
            id=asset_id(isolated.logo_id, strategy, digest),
            logo_id=isolated.logo_id,
            strategy=strategy,
            svg=reference,
            view_box=Bounds((0, 0, response.width, response.height)),
            producer=Producer(name="native_pdf_svg", version="1"),
            source_component_ids=tuple(
                paint.component_id
                for paint in selection.paints
                if paint.role != PaintRole.REMOVED_BACKDROP
            ),
            provenance=(
                Option(key="extraction.engine", value="pymupdf"),
                Option(key="extraction.engine_version", value=response.engine_version),
                Option(key="extraction.source_sha256", value=source.sha256),
                Option(key="extraction.background", value=isolated.background.value),
            ),
            issues=isolated.issues,
        )
        try:
            self._artifacts.publish({reference: svg})
        except StageError as error:
            raise _issue(isolated, error.issue.code) from None
        except OSError:
            raise _issue(isolated, ErrorCode.INTERNAL_ERROR) from None
        return asset

    def _render(self, isolated: IsolatedLogo, config: Config) -> tuple[bytes, Response]:
        limits = config.limits
        reference = isolated.source_ref.artifact
        if (
            reference.size_bytes is not None
            and reference.size_bytes > limits.max_input_bytes
        ):
            raise NativeError(ErrorCode.LIMIT_EXCEEDED)
        payload = self._artifacts.read(reference, max_bytes=limits.max_input_bytes)
        if len(payload) > limits.max_input_bytes:
            raise NativeError(ErrorCode.LIMIT_EXCEEDED)
        if not reference.verifies(payload):
            raise NativeError(ErrorCode.INVALID_INPUT)
        request = (
            Request(logo=isolated, config=config).model_dump_json().encode() + b"\n"
        )
        cap = limits.max_decompressed_bytes_per_document or 256 * 1024 * 1024
        try:
            with (
                TemporaryDirectory(prefix="logo-native-") as directory,
                TemporaryFile() as output,
            ):
                result = run_worker_subprocess(
                    worker_command("logo_vectorization.extraction._worker"),
                    input=request + payload,
                    stdout=output,
                    stderr=DEVNULL,
                    cwd=directory,
                    env={},
                    timeout=min(
                        limits.max_document_seconds, limits.max_instance_seconds
                    ),
                    fallback_run=run,
                )
                if result.returncode != 0:
                    raise NativeError(ErrorCode.EXTRACTION_FAILED)
                output.seek(0)
                response = Response.model_validate_json(output.readline(4096))
                if response.code is not None:
                    raise NativeError(response.code)
                data = output.read(cap + 1)
        except TimeoutExpired:
            raise NativeError(ErrorCode.TIMEOUT) from None
        except (OSError, ValidationError):
            raise NativeError(ErrorCode.EXTRACTION_FAILED) from None
        if len(data) > cap:
            raise NativeError(ErrorCode.LIMIT_EXCEEDED)
        if (
            not data.startswith(b"<svg")
            or not response.engine_version
            or response.width is None
            or response.width <= 0
            or response.height is None
            or response.height <= 0
        ):
            raise NativeError(ErrorCode.EXTRACTION_FAILED)
        return data, response
