from io import BytesIO

import pytest
from PIL import Image

from benchmarks.m09.experiment import SETTINGS, plane_foreground
from benchmarks.m09.fixtures import HEIGHT, WIDTH, fixtures, make_fixture
from benchmarks.m09.run import _case, _screen
from logo_vectorization.core import resolve_config


def test_ai01_corpus_is_reproducible_and_splits_identity_before_variants():
    dev = list(fixtures("dev", 97))
    held_out = list(fixtures("held-out", 97))
    assert len(dev) == len(held_out) == 36
    assert {case.family.name for case in dev}.isdisjoint(
        case.family.name for case in held_out
    )
    selected = next(case for case in dev if case.variant == "texture-jpeg")
    equal = make_fixture(selected.family, selected.variant, 97)
    distinct = make_fixture(selected.family, selected.variant, 98)
    assert selected.input == equal.input
    assert selected.input != distinct.input
    assert [item.box for item in selected.annotations] == [
        item.box for item in equal.annotations
    ]
    assert all(
        a.mask.tobytes() == b.mask.tobytes()
        for a, b in zip(selected.annotations, equal.annotations, strict=True)
    )


def test_ai01_annotations_keep_detached_or_partly_hidden_instance_geometry():
    selected = next(fixtures("dev", 97))
    overlap = make_fixture(selected.family, "overlap", 97)
    detached = make_fixture(selected.family, "detached", 97)
    assert len(overlap.annotations) == 3
    assert [item.occluded for item in overlap.annotations] == [True, False, False]
    assert all(item.detached for item in detached.annotations)
    for item in (*overlap.annotations, *detached.annotations):
        x0, y0, x1, y1 = item.mask.getbbox()
        assert item.box.root == (x0 / WIDTH, y0 / HEIGHT, x1 / WIDTH, y1 / HEIGHT)


@pytest.mark.parametrize(
    ("variant", "reason"),
    [
        ("simple-alpha", "existing_alpha"),
        ("simple-opaque", "low_border_span"),
        ("nonplanar", "nonplanar_border"),
    ],
)
def test_ai02_plane_abstains_without_evidence_of_a_planar_backdrop(variant, reason):
    base = next(fixtures("dev", 97))
    selected = make_fixture(base.family, variant, 97)
    with Image.open(BytesIO(selected.input)) as image:
        mask, status = plane_foreground(image.convert("RGBA"), SETTINGS)
    assert mask is None
    assert status == reason


def test_ai02_measure_both_detectors_on_identical_annotation(tmp_path):
    base = next(fixtures("dev", 97))
    selected = make_fixture(base.family, "texture", 97)
    output = tmp_path / "case"
    case = _case(selected, resolve_config(), output)
    assert len(case["annotation"]) == 3
    assert len(case["methods"]["baseline"]["scores"]["matches"]) == 0
    assert len(case["methods"]["plane"]["scores"]["matches"]) == 3
    assert case["methods"]["plane"]["reason"] == "applied"
    assert (output / "plane-preview.png").exists()


def test_ai02_f1_gain_does_not_hide_a_regression_on_blank_controls():
    result = _screen(0.16, 0.0, 2)
    assert result["f1_screen_passed"]
    assert result["negative_control_regression"]
    assert result["activation_recommendation"] == "do_not_activate"


def test_ai01_fresh_validation_identities_are_disjoint_from_both_original_splits():
    from benchmarks.m09.fixtures import FAMILIES, VALIDATION_VARIANTS

    new = {family.name for family in FAMILIES if family.split == "validation"}
    seen = {family.name for family in FAMILIES if family.split != "validation"}
    assert len(new) == 3
    assert new.isdisjoint(seen)
    assert {"shadow-marks", "shadow-jpeg", "weak-ink", "blank-cast-shadow"} <= set(
        VALIDATION_VARIANTS
    )


def test_ai02_boundary_evidence_abstains_on_a_smooth_shadow():
    base = next(fixtures("dev", 97))
    selected = make_fixture(base.family, "blank-interior", 97)
    with Image.open(BytesIO(selected.input)) as image:
        original = image.convert("RGBA")
    old_mask, old_reason = plane_foreground(original, SETTINGS)
    assert old_reason == "applied" and old_mask is not None and old_mask.getbbox()
    mask, reason = plane_foreground(original, SETTINGS, "plane-edges")
    assert mask is None and reason == "no_supported_foreground"


def test_ai02_core_preserves_separate_weak_marks_with_supported_boundaries():
    import numpy as np

    y, x = np.indices((120, 120), dtype=float)
    surface = np.rint(120 + x * 0.5 + y * 0.35).astype(np.uint8)
    surface[30:84, 17:49] -= 36
    surface[30:84, 74:106] -= 70
    rgb = Image.fromarray(np.stack((surface,) * 3, axis=-1)).convert("RGBA")
    supported, _ = plane_foreground(rgb, SETTINGS, "plane-edges")
    assert supported is not None
    assert supported.getpixel((32, 48)) == supported.getpixel((88, 48)) == 255
    mask, reason = plane_foreground(rgb, SETTINGS, "plane-edges-core")
    assert mask is not None and reason == "applied"
    assert mask.getpixel((32, 48)) == mask.getpixel((88, 48)) == 255


def test_ai02_textured_jpeg_regression_recovers_separate_confirmed_marks(tmp_path):
    from benchmarks.m09.fixtures import FAMILIES

    family = next(family for family in FAMILIES if family.name == "staircase")
    selected = make_fixture(family, "texture-jpeg", 97)
    case = _case(selected, resolve_config(), tmp_path / "jpeg")
    assert len(case["methods"]["plane"]["scores"]["merges"]) == 1
    for method in ("plane-edges", "plane-edges-core"):
        score = case["methods"][method]["scores"]
        assert len(score["matches"]) == 4
        assert not score["merges"]
        assert not score["false_positives"]


def test_ai02_additional_confirmed_merges_block_activation_when_f1_improves():
    result = _screen(0.1, 0.0, 0, 1)
    assert result["f1_screen_passed"]
    assert result["activation_recommendation"] == "do_not_activate"


def test_ai02_additional_confirmed_splits_block_activation_when_f1_improves():
    result = _screen(0.14, 0.0, 0, extra_splits=5)
    assert result["f1_screen_passed"]
    assert result["extra_confirmed_splits"] == 5
    assert result["activation_recommendation"] == "do_not_activate"
