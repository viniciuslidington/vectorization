"""Apply mandatory quality gates to an aligned SVG and independent reference."""

from importlib.metadata import version
from io import BytesIO
from math import isclose
from subprocess import DEVNULL, TimeoutExpired, run
from tempfile import TemporaryDirectory, TemporaryFile
from time import monotonic
from typing import Protocol
from xml.etree import ElementTree as ET

import numpy as np
from PIL import Image, ImageCms

from .._local_worker import run_worker_subprocess, worker_command
from ..core.config import Config
from ..core.coordinates import Bounds, Frame, Transform, local_to_page
from ..core.errors import ErrorCode, Issue, Scope, Severity, Stage, StageError
from ..core.models import (
    ArtifactRef,
    BackgroundPolicy,
    EvaluationReference,
    Producer,
    RasterRef,
    ReferenceKind,
    Strategy,
    VectorAsset,
)
from ..core.outcomes import (
    Comparison,
    Metric,
    MetricLimit,
    QualityReport,
    QualityStatus,
)
from ._metrics import colors, foreground, geometry, jpeg_topology_masks, similarity
from ._svg import SvgBudgetExceeded, inspect_svg

RENDERER = Producer(name="resvg", version=version("resvg-py"))
EVALUATOR = Producer(name="aligned-raster-quality", version="1")
_DEFAULT_BACKGROUND = ((1.0, 1.0, 1.0),)
_ALPHA_BACKGROUNDS = ((0.0, 0.0, 0.0), *_DEFAULT_BACKGROUND)
_UNITS = {
    "foreground_iou": "ratio",
    "ssim": "ratio",
    "topology": "boolean",
    "delta_e00_p50": "Delta E00",
    "delta_e00_p95": "Delta E00",
    "color_eligible_pixels": "px",
    "contour_p50_px": "px",
    "contour_p95_px": "px",
    "reference_components": "count",
    "candidate_components": "count",
    "reference_holes": "count",
    "candidate_holes": "count",
    "visible_paths": "count",
    "normalized_segments": "count",
    "control_points": "count",
    "svg_bytes": "bytes",
}


class EvaluationArtifacts(Protocol):
    def read(self, reference: ArtifactRef, *, max_bytes: int) -> bytes: ...


class _Blocked(ValueError):
    def __init__(self, reason: str, code: ErrorCode, *, critical: bool = False) -> None:
        super().__init__(reason)
        self.code = code
        self.critical = critical


def _required(strategy: Strategy) -> dict[str, MetricLimit]:
    floor = 0.99 if strategy == Strategy.NATIVE_EXTRACTION else 0.95
    gates = {
        "foreground_iou": MetricLimit(comparison=Comparison.MINIMUM, bound=floor),
        "ssim": MetricLimit(comparison=Comparison.MINIMUM, bound=floor),
        "topology": MetricLimit(comparison=Comparison.MINIMUM, bound=1),
    }
    if strategy != Strategy.NATIVE_EXTRACTION:
        gates["delta_e00_p50"] = MetricLimit(comparison=Comparison.MAXIMUM, bound=3)
    return gates


def _same(first: tuple[float, ...], second: tuple[float, ...]) -> bool:
    return all(
        isclose(a, b, rel_tol=1e-9, abs_tol=1e-10)
        for a, b in zip(first, second, strict=True)
    )


def _axis_aligned(transform: Transform) -> bool:
    a, b, c, d, _, _ = transform.coefficients
    return a > 0 and d > 0 and b == c == 0


def _require_time(deadline: float) -> None:
    if monotonic() >= deadline:
        raise _Blocked("evaluation deadline", ErrorCode.TIMEOUT)


def _render(
    root: ET.Element, size: tuple[int, int], deadline: float, max_address_space: int
) -> Image.Image:
    payload = ET.tostring(root, encoding="utf-8")
    output = 4 * size[0] * size[1]
    try:
        with (
            TemporaryDirectory(prefix="logo-eval-") as directory,
            TemporaryFile() as pixels,
        ):
            _require_time(deadline)
            child = run_worker_subprocess(
                (
                    *worker_command("logo_vectorization.evaluation._render_worker"),
                    *map(str, (*size, len(payload), max_address_space)),
                ),
                input=payload,
                stdout=pixels,
                stderr=DEVNULL,
                cwd=directory,
                env={"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"},
                timeout=max(0, deadline - monotonic()),
                fallback_run=run,
            )
            pixels.seek(0)
            raw = pixels.read(output + 1)
    except TimeoutExpired:
        raise _Blocked("SVG renderer timed out", ErrorCode.TIMEOUT) from None
    except OSError:
        raise _Blocked(
            "could not start the SVG renderer", ErrorCode.INTERNAL_ERROR
        ) from None
    if child.returncode != 0 or len(raw) != output:
        raise _Blocked(
            "renderer could not render the candidate", ErrorCode.UNSUPPORTED_FEATURE
        )
    return Image.frombytes("RGBA", size, raw)


class RasterQualityEvaluator:
    def __init__(self, artifacts: EvaluationArtifacts) -> None:
        self._artifacts = artifacts

    def _read(self, reference: ArtifactRef, limit: int) -> bytes:
        if reference.size_bytes is not None and reference.size_bytes > limit:
            raise _Blocked("artifact exceeds byte budget", ErrorCode.LIMIT_EXCEEDED)
        data = self._artifacts.read(reference, max_bytes=limit)
        if len(data) > limit:
            raise _Blocked("artifact exceeds byte budget", ErrorCode.LIMIT_EXCEEDED)
        if not reference.verifies(data):
            raise _Blocked("artifact integrity check failed", ErrorCode.INVALID_INPUT)
        return data

    def _raster(
        self, raster: RasterRef, config: Config, *, mask: bool = False
    ) -> Image.Image:
        if raster.width * raster.height > config.limits.max_decoded_pixels_per_page:
            raise _Blocked("reference exceeds pixel budget", ErrorCode.LIMIT_EXCEEDED)
        if raster.artifact.content_type != "image/png":
            raise _Blocked(
                "reference must be a normalized PNG", ErrorCode.UNSUPPORTED_FEATURE
            )
        data = self._read(raster.artifact, config.limits.max_raster_artifact_bytes)
        with Image.open(BytesIO(data), formats=["PNG"]) as image:
            if (
                image.format != "PNG"
                or image.size != (raster.width, raster.height)
                or getattr(image, "n_frames", 1) != 1
            ):
                raise _Blocked(
                    "reference PNG contradicts its contract", ErrorCode.INVALID_INPUT
                )
            if mask:
                if image.mode not in {"1", "L"} or "transparency" in image.info:
                    raise _Blocked(
                        "mask must be grayscale", ErrorCode.UNSUPPORTED_FEATURE
                    )
                return image.convert("L")
            rgba = image.convert("RGBA")
            if profile := image.info.get("icc_profile"):
                rgb = ImageCms.profileToProfile(
                    image.convert("L" if image.mode in {"1", "L", "LA"} else "RGB"),
                    BytesIO(profile),
                    ImageCms.createProfile("sRGB"),
                    outputMode="RGB",
                    renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC,
                )
                assert rgb is not None
                rgb.putalpha(rgba.getchannel("A"))
                return rgb
            return rgba

    def evaluate(
        self, asset: VectorAsset, reference: EvaluationReference, config: Config
    ) -> QualityReport:
        settings = reference.settings
        size = (settings.width, settings.height)
        required = _required(asset.strategy)
        values: dict[str, float] = {}
        critical: list[Issue] = []
        issues: list[Issue] = list(asset.issues)
        reasons: dict[str, str] = {
            "foreground_iou": "foreground masks unavailable or both empty",
            "topology": "nonempty reference and comparable masks required",
            "ssim": "canvas too small for SSIM",
            "delta_e00_p50": "no matched opaque color interiors",
        }
        deadline = monotonic() + min(
            config.limits.max_instance_seconds, config.limits.max_document_seconds
        )

        def issue(code: ErrorCode, severity: Severity = Severity.ERROR) -> Issue:
            return Issue.create(
                code, Scope.ASSET, Stage.EVALUATION, asset.id, severity=severity
            )

        root = None
        blocked_reason = None
        try:
            _require_time(deadline)
            raw = self._read(asset.svg, config.limits.max_svg_artifact_bytes)
            values["svg_bytes"] = len(raw)
            _require_time(deadline)
            try:
                root, complexity = inspect_svg(
                    raw,
                    min(config.limits.max_components_per_page or 50_000, 50_000),
                    min(config.limits.max_path_segments_per_page or 250_000, 250_000),
                )
            except SvgBudgetExceeded:
                raise _Blocked(
                    "SVG exceeds validation budget", ErrorCode.LIMIT_EXCEEDED
                ) from None
            except (
                ValueError,
                ET.ParseError,
                KeyError,
                IndexError,
                AssertionError,
                ZeroDivisionError,
                Warning,
            ):
                raise _Blocked(
                    "unsafe, unsupported or malformed SVG",
                    ErrorCode.UNSUPPORTED_FEATURE,
                    critical=True,
                ) from None
            values.update(
                visible_paths=complexity.paths,
                normalized_segments=complexity.segments,
                control_points=complexity.points,
            )
            _require_time(deadline)
            self._check_alignment(asset, reference, root, config)
            raster = reference.raster
            assert raster is not None
            original = self._raster(raster, config).resize(
                size, Image.Resampling.LANCZOS
            )
            _require_time(deadline)
            annotated = None
            if reference.mask is not None:
                mask = self._raster(reference.mask, config, mask=True)
                output_to_page = local_to_page(
                    Frame.CROP_PIXELS, Bounds((0, 0, *size)), reference.bbox
                )
                a, b, c, d, e, f = output_to_page.then(
                    reference.mask.to_page.inverse()
                ).coefficients
                aligned = mask.transform(
                    size,
                    Image.Transform.AFFINE,
                    (a, c, e, b, d, f),
                    Image.Resampling.NEAREST,
                )
                annotated = np.asarray(aligned) >= 128
            _require_time(deadline)
            candidate = _render(
                root,
                size,
                deadline,
                config.limits.max_worker_rss_bytes or 1024**3,
            )
            _require_time(deadline)
            ref_array, candidate_array = np.asarray(original), np.asarray(candidate)
            expected = (
                annotated
                if annotated is not None
                else foreground(ref_array, ref_array, None)
            )
            observed = foreground(candidate_array, ref_array, annotated)
            backgrounds = settings.backgrounds_srgb or _DEFAULT_BACKGROUND
            if np.any(ref_array[..., 3] < 255) or np.any(candidate_array[..., 3] < 255):
                backgrounds = tuple(
                    dict.fromkeys((*_ALPHA_BACKGROUNDS, *settings.backgrounds_srgb))
                )
            settings = settings.model_copy(update={"backgrounds_srgb": backgrounds})
            # Include painted alpha below the segmentation cutoff and visible
            # changes in opaque regions outside the annotated foreground.
            has_alpha = (ref_array[..., 3] < 255) | (candidate_array[..., 3] < 255)
            painted = has_alpha & (
                (ref_array[..., 3] > 0) | (candidate_array[..., 3] > 0)
            )
            opaque_change = ~has_alpha & np.any(
                np.abs(ref_array[..., :3].astype(np.int16) - candidate_array[..., :3])
                >= 8,
                axis=2,
            )
            roi = painted | opaque_change
            if expected is not None:
                roi |= expected
            if observed is not None:
                roi |= observed
            if expected is not None and observed is not None:
                calibrated_topology = None
                if (
                    annotated is not None
                    and reference.kind == ReferenceKind.PROXY
                    and reference.source_ref is not None
                    and reference.source_ref.artifact.content_type == "image/jpeg"
                    and reference.background == BackgroundPolicy.PRESERVE
                    and asset.strategy == Strategy.RASTER_TRACING
                ):
                    calibrated_topology = jpeg_topology_masks(
                        expected, observed, ref_array
                    )
                values.update(
                    geometry(expected, observed, topology_masks=calibrated_topology)
                )
                if expected.any() and not observed.any() or values.get("topology") == 0:
                    critical.append(issue(ErrorCode.QUALITY_GATE_FAILED))
                _require_time(deadline)
                values.update(colors(ref_array, candidate_array, expected, observed))
            elif (
                expected is not None
                and expected.any()
                and not np.any(candidate_array[..., 3] >= 128)
            ):
                critical.append(issue(ErrorCode.QUALITY_GATE_FAILED))
            _require_time(deadline)
            if (ssim := similarity(original, candidate, roi, backgrounds)) is not None:
                values["ssim"] = ssim
            _require_time(deadline)
        except _Blocked as error:
            blocked_reason = str(error)
            (critical if error.critical else issues).append(issue(error.code))
        except StageError as error:
            blocked_reason = "could not read verified evaluation artifact"
            issues.append(issue(error.issue.code))
        except (
            ValueError,
            OSError,
            KeyError,
            Image.DecompressionBombError,
            ImageCms.PyCMSError,
        ):
            blocked_reason = "could not decode or align reference artifacts"
            issues.append(issue(ErrorCode.INVALID_INPUT))

        metrics = tuple(
            Metric(
                name=name,
                unit=unit,
                value=values.get(name),
                required=name in required,
                limit=required.get(name),
                unavailable_reason=None
                if name in values
                else blocked_reason or reasons.get(name, "metric unavailable"),
            )
            for name, unit in _UNITS.items()
        )
        failed = any(
            metric.required
            and metric.value is not None
            and metric.limit is not None
            and not metric.limit.accepts(metric.value)
            for metric in metrics
        )
        if failed and not critical:
            issues.append(issue(ErrorCode.QUALITY_GATE_FAILED))
        if critical or failed:
            status = QualityStatus.FAILED
        elif issues or any(metric.blocks_approval() for metric in metrics):
            status = QualityStatus.NEEDS_REVIEW
            if not issues:
                issues.append(issue(ErrorCode.QUALITY_GATE_FAILED, Severity.WARNING))
        else:
            status = QualityStatus.PASSED
        return QualityReport(
            asset_id=asset.id,
            evaluator=EVALUATOR,
            reference_kind=reference.kind,
            settings=settings,
            metrics=metrics,
            status=status,
            critical_failures=tuple(critical),
            issues=tuple(issues),
        )

    @staticmethod
    def _check_alignment(
        asset: VectorAsset,
        reference: EvaluationReference,
        root: ET.Element,
        config: Config,
    ) -> None:
        settings, raster = reference.settings, reference.raster
        if reference.logo_id != asset.logo_id:
            raise _Blocked("reference belongs to another logo", ErrorCode.INVALID_INPUT)
        if (
            settings.renderer != RENDERER
            or raster is None
            or asset.strategy == Strategy.HYBRID
        ):
            raise _Blocked(
                "renderer, reconstruction route or independent raster unavailable",
                ErrorCode.UNSUPPORTED_FEATURE,
            )
        limit = config.limits
        if max(settings.width, settings.height) > min(
            2048, limit.max_preview_edge_px
        ) or (
            settings.width * settings.height
            > min(2_000_000, limit.max_decoded_pixels_per_page)
        ):
            raise _Blocked(
                "evaluation canvas exceeds pixel budget", ErrorCode.LIMIT_EXCEEDED
            )
        if len(settings.backgrounds_srgb) > 16:
            raise _Blocked("too many evaluation backgrounds", ErrorCode.LIMIT_EXCEEDED)
        provenance = {option.key: option.value for option in asset.provenance}
        background = provenance.get(
            "extraction.background",
            provenance.get("tracing.background", reference.background.value),
        )
        if (
            reference.background == BackgroundPolicy.NEEDS_REVIEW
            or background != reference.background.value
        ):
            raise _Blocked(
                "background policy unresolved or inconsistent",
                ErrorCode.UNSUPPORTED_FEATURE,
            )
        x, y, width, height = [
            float(value) for value in root.attrib["viewBox"].replace(",", " ").split()
        ]
        if not _same((x, y, x + width, y + height), asset.view_box.root):
            raise _Blocked(
                "SVG viewBox contradicts asset bounds", ErrorCode.INVALID_INPUT
            )
        matrices: tuple[Transform, ...] = (reference.local_to_page, raster.to_page)
        if reference.mask is not None:
            matrices += (reference.mask.to_page,)
        if not all(map(_axis_aligned, matrices)) or not (
            _same(
                reference.local_to_page.bounds(asset.view_box).root, reference.bbox.root
            )
            and _same(
                raster.to_page.bounds(Bounds((0, 0, raster.width, raster.height))).root,
                reference.bbox.root,
            )
        ):
            raise _Blocked(
                "reference is not aligned to the SVG canvas",
                ErrorCode.UNSUPPORTED_FEATURE,
            )
