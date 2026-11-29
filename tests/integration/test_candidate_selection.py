from pathlib import Path
from unittest.mock import Mock

import pytest

from logo_vectorization.core import (
    ArtifactRef,
    BackgroundPolicy,
    Bounds,
    ContentType,
    ErrorCode,
    EvaluationReference,
    Frame,
    IsolatedLogo,
    Issue,
    Manifest,
    Metric,
    ProcessingStatus,
    QualityStatus,
    RasterRef,
    ReferenceKind,
    Route,
    Scope,
    SourceInput,
    Stage,
    StageError,
    Strategy,
    VectorAsset,
    asset_id,
    local_to_page,
    resolve_config,
)
from logo_vectorization.detection import RASTER_FRAME_METHOD
from logo_vectorization.pipeline import engine


def stages(*, raster_retry=None, frame_clipper=None, dark_tone_refiner=None):
    fixture = (
        Path(__file__).resolve().parents[1] / "fixtures/foundation/successful.json"
    )
    original = Manifest.model_validate_json(fixture.read_bytes())
    document, (detection,), (outcome,) = (
        original.document,
        original.detections,
        original.outcomes,
    )
    (logo,) = detection.instances
    if frame_clipper is not None:
        logo = logo.model_copy(update={"method": RASTER_FRAME_METHOD})
        detection = detection.model_copy(update={"instances": (logo,)})
    source_ref = document.pages[0].components[0].source_ref
    mask = None
    if raster_retry is not None:
        source_ref = source_ref.model_copy(
            update={
                "artifact": ArtifactRef(
                    key="source/control.jpg", content_type="image/jpeg", sha256="a" * 64
                )
            }
        )
        mask = RasterRef(
            artifact=ArtifactRef(
                key="mask/control.png", content_type="image/png", sha256="b" * 64
            ),
            width=20,
            height=10,
            to_page=local_to_page(Frame.CROP_PIXELS, Bounds((0, 0, 20, 10)), logo.bbox),
        )
    local = local_to_page(Frame.SVG_LOCAL, Bounds((0, 0, 20, 10)), logo.bbox)
    isolated = IsolatedLogo(
        logo_id=logo.id,
        source_ref=source_ref,
        bbox=logo.bbox,
        local_to_page=local,
        local_type=ContentType.RASTER,
        background=BackgroundPolicy.PRESERVE,
        route=Route.RASTER_TRACING,
        mask=mask,
    )
    reference = EvaluationReference(
        logo_id=logo.id,
        source_ref=source_ref,
        bbox=logo.bbox,
        local_to_page=local,
        background=isolated.background,
        kind=ReferenceKind.PROXY,
        settings=outcome.report.settings,
        mask=mask,
    )
    assets = []
    for index in ("1", "2"):
        sha = index * 64
        svg = ArtifactRef(
            key=f"svg/{index}.svg", content_type="image/svg+xml", sha256=sha
        )
        assets.append(
            VectorAsset(
                id=asset_id(logo.id, Strategy.RASTER_TRACING, sha),
                logo_id=logo.id,
                strategy=Strategy.RASTER_TRACING,
                svg=svg,
                view_box=outcome.asset.view_box,
                producer=outcome.asset.producer,
                source_component_ids=logo.component_ids,
            )
        )
    parser = Mock()
    parser.parse_document.return_value = document
    detector = Mock()
    detector.detect_logos.return_value = detection
    isolator = Mock()
    isolator.isolate_logo.return_value = isolated
    tracer = Mock()
    tracer.trace_raster.return_value = assets[0]
    refiner = Mock()
    refiner.refine.return_value = assets[1]
    evaluator = Mock()
    pipeline = engine.Pipeline(
        parser,
        detector,
        isolator,
        Mock(),
        tracer,
        Mock(return_value=reference),
        evaluator,
        refiner,
        raster_retry=raster_retry,
        frame_clipper=frame_clipper,
        dark_tone_refiner=dark_tone_refiner,
    )
    return (
        pipeline,
        evaluator,
        refiner,
        tuple(assets),
        outcome.report,
        SourceInput(artifact=document.source_ref),
    )


def test_dark_merge_timeout_keeps_the_previously_approved_frame_clip():
    clipper = Mock()
    refine = Mock()
    pipeline, evaluator, _, (baseline, clipped), report, source = stages(
        frame_clipper=clipper, dark_tone_refiner=refine
    )
    evaluator.evaluate.return_value = report.model_copy(
        update={"asset_id": baseline.id}
    )
    clipper.return_value = (clipped, report.model_copy(update={"asset_id": clipped.id}))
    refine.side_effect = StageError(
        Issue.create(ErrorCode.TIMEOUT, Scope.INSTANCE, Stage.TRACING, baseline.logo_id)
    )
    (outcome,) = pipeline.process(source, resolve_config()).outcomes
    assert outcome.status == ProcessingStatus.APPROVED
    assert outcome.asset == clipped
    assert refine.call_args.args[2:4] == (baseline, clipped)


@pytest.mark.parametrize(
    "scenario", ["passed", "rejected", "timeout", "baseline_passed", "explicit"]
)
def test_mask_preserving_retry_only_replaces_a_failed_baseline_with_a_pass(scenario):
    retry = Mock()
    pipeline, evaluator, _, (baseline, alternative), fixture, source = stages(
        raster_retry=retry
    )
    retry.return_value = alternative
    if scenario == "timeout":
        retry.side_effect = StageError(
            Issue.create(
                ErrorCode.TIMEOUT, Scope.INSTANCE, Stage.TRACING, baseline.logo_id
            )
        )
    baseline_status = (
        QualityStatus.PASSED if scenario == "baseline_passed" else QualityStatus.FAILED
    )
    fallback_status = (
        QualityStatus.PASSED if scenario == "passed" else QualityStatus.FAILED
    )
    evaluator.evaluate.side_effect = (
        fixture.model_copy(update={"asset_id": baseline.id, "status": baseline_status}),
        fixture.model_copy(
            update={"asset_id": alternative.id, "status": fallback_status}
        ),
    )
    config = resolve_config(
        {"options.tracing.max_colors": 8} if scenario == "explicit" else {}
    )
    (outcome,) = pipeline.process(source, config).outcomes
    if scenario == "passed":
        assert outcome.asset == alternative
        assert outcome.status == ProcessingStatus.APPROVED
    else:
        assert outcome.asset == baseline
        assert outcome.status.value == (
            "approved" if scenario == "baseline_passed" else "failed"
        )
    assert retry.call_count == (0 if scenario in {"baseline_passed", "explicit"} else 1)
    if scenario in {"passed", "rejected"}:
        first, second = evaluator.evaluate.call_args_list
        assert first.args[1] is second.args[1]


@pytest.mark.parametrize("critical", [True, False])
def test_int04_only_a_passing_refinement_can_outrank_baseline(critical):
    pipeline, evaluator, refiner, (baseline, candidate), fixture, source = stages()

    def score(asset, value, status):
        return fixture.model_copy(
            update={
                "asset_id": asset.id,
                "status": status,
                "metrics": (
                    Metric(name="ssim", value=value, unit="ratio", required=True),
                ),
                "critical_failures": (
                    Issue.create(
                        ErrorCode.QUALITY_GATE_FAILED,
                        Scope.ASSET,
                        Stage.EVALUATION,
                        asset.id,
                    ),
                )
                if critical and asset == candidate
                else (),
            }
        )

    evaluator.evaluate.side_effect = (
        score(baseline, 0.97, QualityStatus.PASSED),
        score(
            candidate, 1.0, QualityStatus.FAILED if critical else QualityStatus.PASSED
        ),
    )
    result = pipeline.process(source, resolve_config(), refine=True)
    assert result.outcomes[0].asset == (baseline if critical else candidate)
    assert result.outcomes[0].status == ProcessingStatus.APPROVED
    assert evaluator.evaluate.call_count == 2
    assert refiner.refine.call_count == 1


def test_sec01_overdue_evaluation_cannot_approve(monkeypatch):
    pipeline, evaluator, _, (baseline, _), report, source = stages()
    time = 0.0

    def completed_too_late(*args):
        nonlocal time
        time = 11.0
        return report.model_copy(update={"asset_id": baseline.id})

    evaluator.evaluate.side_effect = completed_too_late
    monkeypatch.setattr(engine, "monotonic", lambda: time)
    config = resolve_config({"limits.max_instance_seconds": 10.0})
    (outcome,) = pipeline.process(source, config).outcomes
    assert outcome.status == ProcessingStatus.FAILED
    assert outcome.issues[0].code == ErrorCode.TIMEOUT
