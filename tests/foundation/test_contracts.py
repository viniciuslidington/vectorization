import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from logo_vectorization.core import (
    Config,
    DetectionResult,
    ErrorCode,
    Issue,
    Manifest,
    QualityReport,
    RunStatus,
    Scope,
    Score,
    Stage,
    StageError,
    canonical_json,
    instance_id,
)
from logo_vectorization.schemas import schema_path

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures/foundation"


def fixture(name):
    return (FIXTURES / f"{name}.json").read_bytes()


@pytest.mark.parametrize(
    ("name", "status", "approved"),
    [
        ("successful", RunStatus.COMPLETED, 1),
        ("empty", RunStatus.EMPTY, 0),
        ("review", RunStatus.NEEDS_REVIEW, 0),
        ("partial", RunStatus.PARTIAL, 1),
        ("unsupported", RunStatus.UNSUPPORTED, 0),
    ],
)
def test_v1_manifest_round_trip_and_outcomes(name, status, approved):
    encoded = fixture(name)
    schema = json.loads(schema_path("contracts").read_text())
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(json.loads(encoded))
    manifest = Manifest.model_validate_json(encoded)
    assert canonical_json(manifest) + b"\n" == encoded
    assert manifest.summary.status == status
    assert manifest.summary.approved_count == approved
    assert manifest.document.source_ref.verifies((FIXTURES / "source.dat").read_bytes())
    if approved:
        assert manifest.artifacts[0].verifies((FIXTURES / "logo.svg").read_bytes())


def test_config_schema_round_trip():
    encoded = fixture("config")
    schema = json.loads(schema_path("contracts").read_text())
    schema["$ref"] = "#/$defs/Config"
    Draft202012Validator(schema).validate(json.loads(encoded))
    assert canonical_json(Config.model_validate_json(encoded)) + b"\n" == encoded


@pytest.mark.parametrize("version", [2, "1", None, True])
def test_unknown_schema_version_is_rejected(version):
    payload = json.loads(fixture("empty"))
    payload["schema_version"] = version
    with pytest.raises(ValidationError):
        Manifest.model_validate_json(json.dumps(payload))


def test_version_is_required_and_extra_fields_are_rejected():
    payload = json.loads(fixture("empty"))
    payload.pop("schema_version")
    with pytest.raises(ValidationError, match="schema_version"):
        Manifest.model_validate_json(json.dumps(payload))
    payload["schema_version"] = 1
    payload["document"]["opaque_adapter"] = {"hidden_state": True}
    with pytest.raises(ValidationError, match="Extra inputs"):
        Manifest.model_validate_json(json.dumps(payload))


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (
            lambda data: data["document"]["pages"].append(data["document"]["pages"][0]),
            "zero-based order",
        ),
        (
            lambda data: data["document"]["pages"][0]["components"][0][
                "source_ref"
            ].update(page_index=1),
            "belongs to another page",
        ),
        (
            lambda data: data["document"]["pages"][0]["components"].append(
                data["document"]["pages"][0]["components"][0]
            ),
            "unique ascending paint orders",
        ),
        (
            lambda data: data["detections"][0]["instances"][0].update(
                component_ids=["unknown"]
            ),
            "unknown or cross-page components",
        ),
        (
            lambda data: data["outcomes"][0]["report"].update(asset_id="wrong"),
            "report belongs to another asset",
        ),
        (lambda data: data["artifacts"].clear(), "approved SVG must be present"),
        (
            lambda data: data["summary"].update(approved_count=0),
            "summary does not match",
        ),
    ],
)
def test_invalid_reference_graph(mutate, message):
    payload = json.loads(fixture("successful"))
    mutate(payload)
    with pytest.raises(ValidationError, match=message):
        Manifest.model_validate_json(json.dumps(payload))


def test_two_committed_instances_cannot_share_primary_membership():
    detection = json.loads(fixture("successful"))["detections"][0]
    first = detection["instances"][0]
    second = dict(first, id=instance_id(first["page_id"], 1), bbox=[0.5, 0, 0.75, 0.1])
    detection["instances"].append(second)
    with pytest.raises(ValidationError, match="two committed owners"):
        DetectionResult.model_validate_json(json.dumps(detection))


def test_order_is_validated_even_with_correct_ordinals():
    detection = json.loads(fixture("successful"))["detections"][0]
    first = detection["instances"][0]
    second = dict(
        first,
        id=instance_id(first["page_id"], 1),
        bbox=[0.25, 0, 0.5, 0.1],
        component_ids=[],
    )
    first["bbox"] = [0.5, 0, 0.75, 0.1]
    detection["instances"].append(second)
    with pytest.raises(ValidationError, match="canonical reading order"):
        DetectionResult.model_validate_json(json.dumps(detection))


def test_score_provenance_distinguishes_absence_and_zero():
    manifest = Manifest.model_validate_json(fixture("successful"))
    assert manifest.detections[0].instances[0].score is None
    score = {
        "value": 0,
        "kind": "heuristic",
        "method": {"name": "fixture", "version": "1"},
    }
    assert Score.model_validate_json(json.dumps(score)).value == 0
    score["kind"] = "calibrated"
    with pytest.raises(ValidationError, match="held-out"):
        Score.model_validate_json(json.dumps(score))
    score["held_out_calibration"] = manifest.document.source_ref.model_dump(mode="json")
    assert Score.model_validate_json(json.dumps(score)).held_out_calibration is not None
    del score["method"]["version"]
    with pytest.raises(ValidationError, match="version"):
        Score.model_validate_json(json.dumps(score))


def test_metric_availability_blocks_missing_and_failed_required_gates():
    report = json.loads(fixture("successful"))["outcomes"][0]["report"]
    metric = report["metrics"][0]
    metric["value"] = None
    with pytest.raises(ValidationError, match="unavailable reason"):
        QualityReport.model_validate_json(json.dumps(report))
    metric["unavailable_reason"] = "reference missing"
    with pytest.raises(ValidationError, match="passing gates"):
        QualityReport.model_validate_json(json.dumps(report))
    metric.update(
        value=0.2,
        unavailable_reason=None,
        limit={"comparison": "minimum", "bound": 0.9},
    )
    with pytest.raises(ValidationError, match="passing gates"):
        QualityReport.model_validate_json(json.dumps(report))
    report["status"] = "failed"
    assert (
        QualityReport.model_validate_json(json.dumps(report))
        .metrics[0]
        .blocks_approval()
    )


def test_typed_fatal_and_partial_results():
    issue = Issue.create(ErrorCode.INVALID_INPUT, Scope.DOCUMENT, Stage.INGESTION)
    assert StageError(issue).issue == issue
    payload = json.loads(fixture("partial"))
    payload["detections"][1]["issues"][0].update(
        code="TIMEOUT", message="Processing deadline expired."
    )
    result = Manifest.model_validate_json(json.dumps(payload))
    assert result.summary.status == RunStatus.PARTIAL
    assert result.summary.approved_count == 1
    assert result.detections[1].issues[0].code == ErrorCode.TIMEOUT
