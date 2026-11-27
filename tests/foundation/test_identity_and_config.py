from itertools import permutations

import pytest
from pydantic import ValidationError

from logo_vectorization.core import (
    ArtifactRef,
    BBox,
    ErrorCode,
    Issue,
    Scope,
    Stage,
    StageError,
    canonical_json,
    digest_bytes,
    document_id,
    reading_order,
    resolve_config,
)


def test_content_and_config_identity():
    assert document_id(digest_bytes(b"same")) == document_id(digest_bytes(b"same"))
    assert document_id(digest_bytes(b"same")) != document_id(digest_bytes(b"same\n"))
    first = resolve_config(
        {"limits.max_pages": 10, "options.detection.margin": 0.1},
        {"limits.max_pages": 8, "options.evaluation.renderer": "fixture"},
    )
    second = resolve_config(
        {
            "options.evaluation.renderer": "fixture",
            "limits.max_pages": 8,
            "options.detection.margin": 0.1,
        }
    )
    assert first.limits.max_pages == 8
    assert canonical_json(first) == canonical_json(second)
    assert first.digest == second.digest != resolve_config().digest
    assert resolve_config().limits.max_input_bytes == 25 * 1024 * 1024
    assert resolve_config().limits.max_decompressed_bytes_per_document is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"limits.max_pages": -1},
        {"limits.max_pages": True},
        {"limits.max_pages": "2"},
        {"limits.max_page": 8},
        {"options.unknown": 7},
        {"options.detection.threshold": float("inf")},
        {"secret": "/private/example.pdf"},
    ],
)
def test_config_limits_reject_invalid_overrides_with_public_error(overrides):
    with pytest.raises(StageError) as error:
        resolve_config(overrides)
    assert error.value.issue.code == ErrorCode.INVALID_INPUT
    assert error.value.issue.scope == Scope.DOCUMENT
    assert str(error.value) == "Invalid input."


def test_reading_order_permutations_and_exact_overlap():
    items = [
        ("first-anchor", BBox((0.5, 0, 0.75, 0.375))),
        ("left-at-half", BBox((0.125, 0.25, 0.25, 0.5))),
        ("second-anchor", BBox((0, 0.375, 0.125, 0.625))),
        ("tall-repeated-mark", BBox((0.5, 0.5, 0.75, 1))),
    ]
    expected = ["left-at-half", "first-anchor", "second-anchor", "tall-repeated-mark"]
    for ordering in permutations(items):
        assert [
            item[0]
            for item in reading_order(
                ordering, lambda item: item[1], lambda item: item[0]
            )
        ] == expected


def test_reading_order_uses_stable_key_for_equal_geometry():
    box = BBox((0, 0, 1, 1))
    assert reading_order(("b", "a"), lambda _: box, str) == ("a", "b")
    with pytest.raises(ValueError, match="duplicate"):
        reading_order(("a", "a"), lambda _: box, str)


@pytest.mark.parametrize(
    "key",
    [
        "/private/file",
        "../file",
        "fixture/../file",
        "fixture//file",
        "C:\\private\\file",
        "https://example.test/a",
    ],
)
def test_artifact_ref_policy_rejects_unsafe_addressing(key):
    with pytest.raises(ValidationError):
        ArtifactRef(
            key=key, content_type="application/pdf", sha256=digest_bytes(b"fixture")
        )


def test_artifact_digest_and_public_issue_text():
    ref = ArtifactRef(
        key="fixture/file.pdf",
        content_type="application/pdf",
        sha256=digest_bytes(b"x"),
        size_bytes=1,
    )
    assert ref.verifies(b"x")
    assert not ref.verifies(b"y")
    assert not ref.verifies(b"xy")
    with pytest.raises(ValidationError):
        ArtifactRef(key=ref.key, content_type=ref.content_type, sha256="not-a-hash")
    issue = Issue.create(ErrorCode.INTERNAL_ERROR, Scope.PAGE, Stage.DETECTION)
    leaked = issue.model_dump()
    leaked["message"] = "/private/input.pdf"
    with pytest.raises(ValidationError, match="public text"):
        Issue.model_validate(leaked)
