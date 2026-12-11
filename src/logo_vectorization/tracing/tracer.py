"""M05 adapter implementing the existing raster tracer boundary."""

from collections.abc import Mapping
from subprocess import DEVNULL, TimeoutExpired, run
from tempfile import TemporaryDirectory, TemporaryFile
from typing import Literal, Protocol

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
    Severity,
    Stage,
    StageError,
    Strategy,
    VectorAsset,
    asset_id,
    digest_bytes,
)
from logo_vectorization.isolation import PaintRole, read_selection

from ._protocol import Request, Response, Settings, TraceError


class TracingArtifacts(Protocol):
    def read(self, reference: ArtifactRef, *, max_bytes: int) -> bytes: ...
    def publish(self, artifacts: Mapping[ArtifactRef, bytes]) -> None: ...


def _issue(
    isolated: IsolatedLogo, code: ErrorCode, severity: Severity = Severity.ERROR
) -> Issue:
    return Issue.create(
        code, Scope.INSTANCE, Stage.TRACING, isolated.logo_id, severity=severity
    )


class VTracerRasterTracer:
    """Trace original crop pixels and keep provenance for later quality evaluation."""

    def __init__(self, artifacts: TracingArtifacts) -> None:
        self._artifacts = artifacts

    def trace_raster(self, isolated: IsolatedLogo, config: Config) -> VectorAsset:
        return self._trace(isolated, config, variant="default")

    def trace_raster_with_mask(
        self, isolated: IsolatedLogo, config: Config
    ) -> VectorAsset:
        return self._trace(isolated, config, variant="mask")

    def trace_raster_compact(
        self, isolated: IsolatedLogo, config: Config
    ) -> VectorAsset:
        return self._trace(isolated, config, variant="compact")

    def trace_raster_layered(
        self, isolated: IsolatedLogo, config: Config
    ) -> VectorAsset:
        return self._trace(isolated, config, variant="layered")

    def _trace(
        self,
        isolated: IsolatedLogo,
        config: Config,
        *,
        variant: Literal["default", "mask", "compact", "layered"],
    ) -> VectorAsset:
        crop = isolated.crop
        if (
            isolated.route != Route.RASTER_TRACING
            or crop is None
            or crop.artifact.content_type != "image/png"
        ):
            raise StageError(_issue(isolated, ErrorCode.UNSUPPORTED_FEATURE))
        try:
            settings = Settings.from_config(config)
            mask = None
            if variant != "default":
                if (
                    isolated.mask is None
                    or isolated.mask.artifact.content_type != "image/png"
                ):
                    raise TraceError(ErrorCode.UNSUPPORTED_FEATURE)
                mask = isolated.mask.artifact
            if variant in {"mask", "compact"}:
                settings = settings.model_copy(
                    update={
                        "max_colors": 5 if variant == "compact" else 16,
                        "mode": "none",
                    }
                )
            selection = read_selection(isolated)
            if not selection.paints:
                raise TraceError(ErrorCode.INVALID_INPUT)
            svg, report = self._run(
                isolated,
                crop.artifact,
                config,
                settings,
                mask=mask,
                paint=variant if variant in ("compact", "layered") else "indexed",
            )
        except TraceError as error:
            raise StageError(_issue(isolated, error.code)) from None
        except StageError as error:
            raise StageError(_issue(isolated, error.issue.code)) from None
        except (OSError, KeyError, ValueError):
            raise StageError(_issue(isolated, ErrorCode.INVALID_INPUT)) from None
        _, _, width, height = (
            isolated.local_to_page.inverse().bounds(isolated.bbox).root
        )
        digest = digest_bytes(svg)
        reference = ArtifactRef(
            key=f"svg/{digest}.svg",
            content_type="image/svg+xml",
            sha256=digest,
            size_bytes=len(svg),
        )
        strategy = Strategy.RASTER_TRACING
        provenance = [
            Option(key="tracing.engine", value="vtracer"),
            Option(key="tracing.engine_version", value=report.engine_version),
            Option(key="tracing.source_crop_sha256", value=crop.artifact.sha256),
            Option(key="tracing.background", value=isolated.background.value),
            Option(key="tracing.color_source", value=report.color_source),
            Option(key="tracing.palette", value=",".join(report.colors)),
            Option(
                key="tracing.alpha_levels",
                value=",".join(map(str, report.alpha_levels)),
            ),
            Option(key="tracing.mode", value=settings.mode),
            Option(key="tracing.max_colors", value=settings.max_colors),
            Option(
                key="tracing.color_merge_distance", value=settings.color_merge_distance
            ),
            Option(key="tracing.path_count", value=report.paths),
            Option(key="tracing.path_commands", value=report.commands),
            Option(key="tracing.palette_review", value=report.palette_review),
            Option(key="tracing.pixel_fallback", value=report.used_pixel_fallback),
        ]
        if isolated.mask is not None:
            provenance.append(
                Option(
                    key="tracing.reference_mask_sha256",
                    value=isolated.mask.artifact.sha256,
                )
            )
        if variant in {"mask", "compact"}:
            provenance.append(Option(key="tracing.mask_preserving", value=True))
        if variant == "compact":
            provenance.append(Option(key="tracing.compact_grayscale", value=True))
        if variant == "layered":
            provenance.append(Option(key="tracing.opaque_layers", value=True))
        issues = isolated.issues
        if report.palette_review:
            issues += (
                _issue(isolated, ErrorCode.QUALITY_GATE_FAILED, Severity.WARNING),
            )
        asset = VectorAsset(
            id=asset_id(isolated.logo_id, strategy, digest),
            logo_id=isolated.logo_id,
            strategy=strategy,
            svg=reference,
            view_box=Bounds((0, 0, width, height)),
            producer=Producer(name="vtracer_regions", version="1"),
            source_component_ids=tuple(
                paint.component_id
                for paint in selection.paints
                if paint.role != PaintRole.REMOVED_BACKDROP
            ),
            provenance=tuple(provenance),
            issues=issues,
        )
        try:
            self._artifacts.publish({reference: svg})
        except StageError as error:
            raise StageError(_issue(isolated, error.issue.code)) from None
        except OSError:
            raise StageError(_issue(isolated, ErrorCode.INTERNAL_ERROR)) from None
        return asset

    def _run(
        self,
        isolated: IsolatedLogo,
        crop: ArtifactRef,
        config: Config,
        settings: Settings,
        *,
        mask: ArtifactRef | None = None,
        paint: Literal["indexed", "compact", "layered"] = "indexed",
    ) -> tuple[bytes, Response]:
        limits = config.limits
        cap = limits.max_decompressed_bytes_per_document or 256 * 1024 * 1024
        if crop.size_bytes is not None and crop.size_bytes > cap:
            raise TraceError(ErrorCode.LIMIT_EXCEEDED)
        payload = self._artifacts.read(crop, max_bytes=cap)
        if len(payload) > cap:
            raise TraceError(ErrorCode.LIMIT_EXCEEDED)
        if not crop.verifies(payload):
            raise TraceError(ErrorCode.INVALID_INPUT)
        mask_payload = b""
        if mask is not None:
            mask_cap = min(cap - len(payload), limits.max_raster_artifact_bytes)
            if mask_cap <= 0 or (
                mask.size_bytes is not None and mask.size_bytes > mask_cap
            ):
                raise TraceError(ErrorCode.LIMIT_EXCEEDED)
            mask_payload = self._artifacts.read(mask, max_bytes=mask_cap)
            if len(mask_payload) > mask_cap:
                raise TraceError(ErrorCode.LIMIT_EXCEEDED)
            if not mask_payload or not mask.verifies(mask_payload):
                raise TraceError(ErrorCode.INVALID_INPUT)
        header = (
            Request(
                isolated=isolated,
                config=config,
                settings=settings,
                mask_bytes=len(mask_payload),
                paint=paint,
            )
            .model_dump_json()
            .encode()
            + b"\n"
        )
        try:
            with (
                TemporaryDirectory(prefix="logo-trace-") as directory,
                TemporaryFile() as output,
            ):
                result = run_worker_subprocess(
                    worker_command("logo_vectorization.tracing._worker"),
                    input=header + payload + mask_payload,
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
                    raise TraceError(ErrorCode.EXTRACTION_FAILED)
                output.seek(0)
                report = Response.model_validate_json(output.readline(4096))
                if report.code is not None:
                    raise TraceError(report.code)
                svg = output.read(cap + 1)
        except TimeoutExpired:
            raise TraceError(ErrorCode.TIMEOUT) from None
        except (OSError, ValidationError):
            raise TraceError(ErrorCode.EXTRACTION_FAILED) from None
        if len(svg) > cap:
            raise TraceError(ErrorCode.LIMIT_EXCEEDED)
        if (
            not svg.startswith(b"<svg")
            or not report.engine_version
            or not report.color_source
            or not report.paths
        ):
            raise TraceError(ErrorCode.EXTRACTION_FAILED)
        return svg, report
