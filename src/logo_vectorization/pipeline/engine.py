"""Coordinate the v1 adapters with document and instance deadlines."""

from collections.abc import Callable
from time import monotonic
from typing import Protocol

from ..core import (
    BackgroundPolicy,
    BBox,
    Config,
    DetectionResult,
    DetectionStatus,
    Document,
    ErrorCode,
    EvaluationReference,
    InstanceOutcome,
    InstanceStatus,
    IsolatedLogo,
    Issue,
    LogoInstance,
    Page,
    ProcessingStatus,
    QualityReport,
    QualityStatus,
    Route,
    RunResult,
    RunSummary,
    Scope,
    Severity,
    SourceInput,
    Stage,
    StageError,
    VectorAsset,
)
from ..core.interfaces import (
    AssetRefiner,
    DocumentParser,
    LogoDetector,
    QualityEvaluator,
    RasterTracer,
    VectorExtractor,
)


class PeerAwareIsolator(Protocol):
    def isolate_logo(
        self,
        page: Page,
        logo: LogoInstance,
        config: Config,
        *,
        peers: tuple[BBox, ...] | None = None,
    ) -> IsolatedLogo: ...


type ReferenceBuilder = Callable[
    [Page, IsolatedLogo, VectorAsset, Config], EvaluationReference
]
type RasterRetry = Callable[[IsolatedLogo, Config], VectorAsset]
type FrameClipper = Callable[
    [LogoInstance, VectorAsset, EvaluationReference, Config],
    tuple[VectorAsset, EvaluationReference] | None,
]


def _budget(
    config: Config, deadline: float, instance_deadline: float | None = None
) -> Config:
    now = monotonic()
    document = deadline - now
    instance = min(config.limits.max_instance_seconds, document)
    if instance_deadline is not None:
        instance = min(instance, instance_deadline - now)
    if document <= 0 or instance <= 0:
        raise StageError(
            Issue.create(ErrorCode.TIMEOUT, Scope.DOCUMENT, Stage.PIPELINE)
        )
    return config.model_copy(
        update={
            "limits": config.limits.model_copy(
                update={
                    "max_document_seconds": document,
                    "max_instance_seconds": instance,
                }
            )
        }
    )


def _rank(report: QualityReport) -> tuple[float, float, float, float]:
    measures = {metric.name: metric.value for metric in report.metrics}
    ssim = measures.get("ssim")
    iou = measures.get("foreground_iou")
    color = measures.get("delta_e00_p50")
    segments = measures.get("normalized_segments")
    return (
        ssim if ssim is not None else -1,
        iou if iou is not None else -1,
        -color if color is not None else -float("inf"),
        -segments if segments is not None else -float("inf"),
    )


class Pipeline:
    def __init__(
        self,
        parser: DocumentParser,
        detector: LogoDetector,
        isolator: PeerAwareIsolator,
        extractor: VectorExtractor,
        tracer: RasterTracer,
        reference: ReferenceBuilder,
        evaluator: QualityEvaluator,
        refiner: AssetRefiner | None = None,
        *,
        raster_retry: RasterRetry | None = None,
        compact_raster: RasterRetry | None = None,
        layered_raster: RasterRetry | None = None,
        frame_clipper: FrameClipper | None = None,
    ) -> None:
        self._parser = parser
        self._detector = detector
        self._isolator = isolator
        self._extractor = extractor
        self._tracer = tracer
        self._reference = reference
        self._evaluator = evaluator
        self._refiner = refiner
        self._raster_retry = raster_retry
        self._compact_raster = compact_raster
        self._layered_raster = layered_raster
        self._frame_clipper = frame_clipper

    def inspect(
        self, source: SourceInput, config: Config
    ) -> tuple[Document, tuple[DetectionResult, ...]]:
        return self._inspect(
            source, config, monotonic() + config.limits.max_document_seconds
        )

    def _inspect(
        self,
        source: SourceInput,
        config: Config,
        deadline: float,
    ) -> tuple[Document, tuple[DetectionResult, ...]]:
        document = self._parser.parse_document(source, _budget(config, deadline))
        results = []
        for page in document.pages:
            try:
                result = self._detector.detect_logos(page, _budget(config, deadline))
                _budget(config, deadline)
            except StageError as error:
                issue = Issue.create(
                    error.issue.code, Scope.PAGE, Stage.DETECTION, page.id
                )
                status = (
                    DetectionStatus.UNSUPPORTED
                    if issue.code == ErrorCode.UNSUPPORTED_FEATURE
                    else DetectionStatus.FAILED
                )
                result = DetectionResult(
                    page_id=page.id, status=status, issues=(issue,)
                )
            except Exception:
                issue = Issue.create(
                    ErrorCode.INTERNAL_ERROR, Scope.PAGE, Stage.DETECTION, page.id
                )
                result = DetectionResult(
                    page_id=page.id, status=DetectionStatus.FAILED, issues=(issue,)
                )
            results.append(result)
        return document, tuple(results)

    def process(
        self, source: SourceInput, config: Config, *, refine: bool = False
    ) -> RunResult:
        deadline = monotonic() + config.limits.max_document_seconds
        document, detections = self._inspect(source, config, deadline)
        outcomes = tuple(
            self._process_logo(page, logo, detection, config, deadline, refine)
            for page, detection in zip(document.pages, detections, strict=True)
            for logo in detection.instances
        )
        return RunResult(
            document=document,
            detections=detections,
            outcomes=outcomes,
            summary=RunSummary.from_outcomes(detections, outcomes),
        )

    def _process_logo(
        self,
        page: Page,
        logo: LogoInstance,
        detection: DetectionResult,
        config: Config,
        deadline: float,
        refine: bool,
    ) -> InstanceOutcome:
        return self.process_candidate(
            page,
            logo,
            config,
            deadline=deadline,
            refine=refine,
            peers=tuple(
                other.bbox for other in detection.instances if other.id != logo.id
            ),
        )

    def process_candidate(
        self,
        page: Page,
        logo: LogoInstance,
        config: Config,
        *,
        deadline: float,
        refine: bool = False,
        peers: tuple[BBox, ...] = (),
    ) -> InstanceOutcome:
        """Run the same isolation and quality stages on an already identified candidate."""
        if logo.status == InstanceStatus.NEEDS_REVIEW:
            return InstanceOutcome(
                logo_id=logo.id,
                status=ProcessingStatus.NEEDS_REVIEW,
                issues=logo.issues,
            )
        instance_deadline = monotonic() + config.limits.max_instance_seconds
        stage = Stage.ISOLATION
        asset = None

        def remaining() -> Config:
            return _budget(config, deadline, instance_deadline)

        try:
            isolated = self._isolator.isolate_logo(
                page,
                logo,
                remaining(),
                peers=peers,
            )
            if isolated.route in {Route.NEEDS_REVIEW, Route.HYBRID}:
                issues = isolated.issues or (
                    Issue.create(
                        ErrorCode.UNSUPPORTED_FEATURE,
                        Scope.INSTANCE,
                        stage,
                        logo.id,
                        severity=Severity.WARNING,
                    ),
                )
                return InstanceOutcome(
                    logo_id=logo.id, status=ProcessingStatus.NEEDS_REVIEW, issues=issues
                )
            custom_trace = any(
                option.key.startswith("tracing.")
                and option.key
                not in {"tracing.max_pixels", "tracing.max_working_bytes"}
                for option in config.options
            )
            used_compact = False
            if isolated.route == Route.NATIVE_EXTRACTION:
                stage = Stage.EXTRACTION
                asset = self._extractor.extract_vector(isolated, remaining())
            else:
                stage = Stage.TRACING
                try:
                    asset = self._tracer.trace_raster(isolated, remaining())
                except StageError as original:
                    if (
                        original.issue.code != ErrorCode.LIMIT_EXCEEDED
                        or self._compact_raster is None
                        or custom_trace
                        or isolated.mask is None
                        or isolated.background != BackgroundPolicy.PRESERVE
                    ):
                        raise
                    try:
                        asset = self._compact_raster(isolated, remaining())
                    except StageError as compact_error:
                        if compact_error.issue.code == ErrorCode.TIMEOUT:
                            raise
                        raise original from None
                    used_compact = True
            stage = Stage.EVALUATION
            reference = self._reference(page, isolated, asset, remaining())
            report = self._evaluator.evaluate(asset, reference, remaining())
            remaining()
            frame_required = (
                "closed_frame_requires_contour" in isolated.composition_evidence
            )
            if (
                not used_compact
                and report.status == QualityStatus.FAILED
                and isolated.route == Route.RASTER_TRACING
                and isolated.source_ref.artifact.content_type
                in {"image/jpeg", "image/png"}
                and (isolated.background == BackgroundPolicy.PRESERVE or frame_required)
                and isolated.mask is not None
                and reference.mask == isolated.mask
                and not custom_trace
            ):
                layered = (
                    self._layered_raster
                    if isolated.source_ref.artifact.content_type == "image/jpeg"
                    and isolated.background == BackgroundPolicy.PRESERVE
                    else None
                )
                for attempt in (self._raster_retry, layered):
                    if attempt is None:
                        continue
                    try:
                        retry = attempt(isolated, remaining())
                        retry_report = self._evaluator.evaluate(
                            retry, reference, remaining()
                        )
                        remaining()
                        if retry_report.status == QualityStatus.PASSED:
                            asset, report = retry, retry_report
                            break
                    except StageError as error:
                        if error.issue.code == ErrorCode.TIMEOUT:
                            break
            if (
                refine
                and isolated.route == Route.RASTER_TRACING
                and self._refiner is not None
            ):
                try:
                    candidate = self._refiner.refine(asset, reference, remaining())
                    if candidate != asset:
                        candidate_report = self._evaluator.evaluate(
                            candidate, reference, remaining()
                        )
                        remaining()
                        if candidate_report.status == QualityStatus.PASSED and (
                            report.status != QualityStatus.PASSED
                            or _rank(candidate_report) > _rank(report)
                        ):
                            asset, report = candidate, candidate_report
                except Exception:
                    pass
            if (
                self._frame_clipper is not None
                and report.status == QualityStatus.PASSED
            ):
                try:
                    clipped = self._frame_clipper(logo, asset, reference, remaining())
                    if clipped is not None:
                        clipped_asset, clipped_reference = clipped
                        clipped_report = self._evaluator.evaluate(
                            clipped_asset, clipped_reference, remaining()
                        )
                        remaining()
                        if clipped_report.status == QualityStatus.PASSED:
                            asset, report = clipped_asset, clipped_report
                            frame_required = False
                except StageError:
                    pass
            if frame_required and report.status == QualityStatus.PASSED:
                return InstanceOutcome(
                    logo_id=logo.id,
                    status=ProcessingStatus.NEEDS_REVIEW,
                    issues=(
                        Issue.create(
                            ErrorCode.DETECTION_AMBIGUOUS,
                            Scope.INSTANCE,
                            Stage.ISOLATION,
                            logo.id,
                            severity=Severity.WARNING,
                        ),
                    ),
                )
            status = {
                QualityStatus.PASSED: ProcessingStatus.APPROVED,
                QualityStatus.NEEDS_REVIEW: ProcessingStatus.NEEDS_REVIEW,
                QualityStatus.FAILED: ProcessingStatus.FAILED,
            }[report.status]
            return InstanceOutcome(
                logo_id=logo.id, status=status, asset=asset, report=report
            )
        except StageError as error:
            code = error.issue.code
        except Exception:
            code = ErrorCode.INTERNAL_ERROR
        status = (
            ProcessingStatus.NEEDS_REVIEW
            if code == ErrorCode.UNSUPPORTED_FEATURE
            else ProcessingStatus.NOT_PROCESSED
            if code == ErrorCode.TIMEOUT and asset is None and stage == Stage.ISOLATION
            else ProcessingStatus.FAILED
        )
        return InstanceOutcome(
            logo_id=logo.id,
            status=status,
            asset=asset,
            issues=(Issue.create(code, Scope.INSTANCE, stage, logo.id),),
        )
