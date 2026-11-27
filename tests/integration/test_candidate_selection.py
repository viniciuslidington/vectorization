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
    ReferenceKind,
    Route,
    Scope,
    SourceInput,
    Stage,
    Strategy,
    VectorAsset,
    asset_id,
    local_to_page,
    resolve_config,
)
from logo_vectorization.pipeline import engine


def stages():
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
    source_ref = document.pages[0].components[0].source_ref
    local = local_to_page(Frame.SVG_LOCAL, Bounds((0, 0, 20, 10)), logo.bbox)
    isolated = IsolatedLogo(
        logo_id=logo.id,
        source_ref=source_ref,
        bbox=logo.bbox,
        local_to_page=local,
        local_type=ContentType.RASTER,
        background=BackgroundPolicy.PRESERVE,
        route=Route.RASTER_TRACING,
    )
    reference = EvaluationReference(
        logo_id=logo.id,
        source_ref=source_ref,
        bbox=logo.bbox,
        local_to_page=local,
        background=isolated.background,
        kind=ReferenceKind.PROXY,
        settings=outcome.report.settings,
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
    )
    return (
        pipeline,
        evaluator,
        refiner,
        tuple(assets),
        outcome.report,
        SourceInput(artifact=document.source_ref),
    )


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
