import numpy as np
import pytest

from benchmarks.m09.model_detection import (
    box_mask,
    mask_bbox,
    mask_iou,
    pixel_box,
    suppress,
)
from benchmarks.m09.ocr_grouping import attach_lines, tagline_fixtures
from benchmarks.m09.run_models import _recommendation
from logo_vectorization.core import BBox


def test_ai02_masks_round_trip_through_pixel_and_normalized_boxes():
    size = (79, 127)
    raw = (11, 31, 54, 82)
    normalized = pixel_box(raw, size)
    assert normalized is not None
    expected = np.zeros((127, 79), dtype=bool)
    expected[31:82, 11:54] = True
    assert np.array_equal(box_mask(normalized, size), expected)
    assert mask_bbox(expected, BBox((0, 0, 1, 1))) == normalized
    assert mask_iou(expected, box_mask(normalized, size)) == 1.0
    assert pixel_box((-48, 14, 0, 31), size) is None


def test_ai02_nms_keeps_earlier_baseline_and_distant_independent_proposals():
    first = BBox((0.10, 0.10, 0.40, 0.45))
    duplicate = BBox((0.12, 0.11, 0.41, 0.45))
    distant = BBox((0.45, 0.10, 0.78, 0.45))
    assert suppress((first, duplicate, distant)) == (first, distant)


def test_ai02_attaches_only_uniquely_aligned_lines_and_never_creates_a_candidate():
    first = BBox((0.15, 0.15, 0.45, 0.48))
    rival = BBox((0.18, 0.17, 0.50, 0.48))
    tagline = BBox((0.19, 0.52, 0.42, 0.58))
    offset = BBox((0.70, 0.52, 0.89, 0.58))
    assert attach_lines((), (tagline,)) == ((), ())
    assert attach_lines((first,), (tagline, offset)) == (
        (BBox((0.15, 0.15, 0.45, 0.58)),),
        ((0, 0),),
    )
    assert attach_lines((first, rival), (tagline,)) == ((first, rival), ())
    assert attach_lines((first,), (BBox((0.2, 0.4, 0.4, 0.44)),)) == ((first,), ())


def test_ai02_identical_caption_pixels_can_have_distinct_grouping_ground_truth():
    cases = {case.name: case for case in tagline_fixtures()}
    assert len(cases) == 12
    for index in range(1, 4):
        attached = cases[f"ocr-sheet-{index}/detached"]
        unrelated = cases[f"ocr-sheet-{index}/nearby-caption"]
        assert attached.input == unrelated.input
        assert attached.annotations[0].detached
        assert not unrelated.annotations[0].detached
        assert (
            attached.annotations[0].box.root[3] > unrelated.annotations[0].box.root[3]
        )


@pytest.mark.parametrize("regression", ["blank", "split", "merge", "simple"])
def test_ai02_rejects_hard_f1_gain_with_control_regressions(regression):
    summary = {
        "hard": {"methods": {"baseline": {"f1": 0.1}, "candidate": {"f1": 0.25}}},
        "simple": {
            "methods": {
                "baseline": {"f1": 0.9},
                "candidate": {"f1": 0.85 if regression == "simple" else 0.9},
            }
        },
    }

    def case(expected, baseline_regression, candidate_regression):
        return {
            "expected": expected,
            "methods": {
                method: {
                    "scores": {
                        "false_positives": [0] if error == "blank" else [],
                        "merges": [0] if error == "merge" else [],
                        "splits": [0] if error == "split" else [],
                    }
                }
                for method, error in (
                    ("baseline", baseline_regression),
                    ("candidate", candidate_regression),
                )
            },
        }

    # Equal aggregate counts do not erase a regression on another page.
    expected = [] if regression == "blank" else [(0.1, 0.1, 0.4, 0.45)]
    cases = [case(expected, regression, None), case(expected, None, regression)]
    gate = _recommendation(summary, cases)["candidate"]
    assert gate["activation_recommendation"] == "do_not_activate"


def test_ai02_conditional_ocr_compares_identical_inputs_under_both_grouping_labels():
    from benchmarks.m09.run_models import _conditional_ocr

    caption = {
        "case": "pair/nearby-caption",
        "source_sha256": "same",
        "expected": [(0.15, 0.15, 0.45, 0.42)],
        "ocr": {"lines": [(0.19, 0.505, 0.42, 0.58)]},
    }
    attached = {
        "case": "pair/detached",
        "source_sha256": "same",
        "expected": [(0.15, 0.15, 0.45, 0.58)],
    }
    [comparison] = _conditional_ocr([caption, attached])["pairs"]
    assert comparison["matches_expected_tagline"] == 1
    assert comparison["matches_expected_unrelated_caption"] == 0
    with pytest.raises(ValueError, match="identical image bytes"):
        _conditional_ocr([caption, {**attached, "source_sha256": "changed"}])


def test_ai02_classical_mask_is_mapped_from_its_own_translated_crop():
    from io import BytesIO

    from PIL import Image

    from benchmarks.m09.model_detection import aligned_mask
    from logo_vectorization.core import (
        ArtifactRef,
        Frame,
        RasterRef,
        Transform,
        digest_bytes,
    )

    crop = Image.new("L", (3, 2), 255)
    crop.putpixel((1, 0), 0)
    raw = BytesIO()
    crop.save(raw, "PNG")
    data = raw.getvalue()
    reference = RasterRef(
        artifact=ArtifactRef(
            key="m09/mask.png", content_type="image/png", sha256=digest_bytes(data)
        ),
        width=3,
        height=2,
        to_page=Transform(
            source=Frame.CROP_PIXELS,
            target=Frame.PAGE_NORMALIZED,
            coefficients=(0.1, 0, 0, 0.125, 0.3, 0.25),
        ),
    )
    expected = np.zeros((8, 10), dtype=bool)
    expected[2:4, 3:6] = True
    expected[2, 4] = False
    assert np.array_equal(aligned_mask(data, reference, (10, 8)), expected)


def test_ai04_rejects_modified_model_metadata_and_unpinned_processor_files(tmp_path):
    from benchmarks.m09.model_artifacts import verify_snapshot
    from logo_vectorization.core import digest_bytes

    config = tmp_path / "config.json"
    raw = b'{"model_type":"sam"}'
    config.write_bytes(raw)
    expected = {config.name: digest_bytes(raw)}
    verify_snapshot(tmp_path, expected)
    config.write_bytes(b"{}")
    with pytest.raises(ValueError, match="Unexpected digest"):
        verify_snapshot(tmp_path, expected)
    config.write_bytes(raw)
    (tmp_path / "processor_config.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="Unexpected files"):
        verify_snapshot(tmp_path, expected)
