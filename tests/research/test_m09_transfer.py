from collections import defaultdict
from io import BytesIO
from itertools import combinations

import pytest
from PIL import Image, ImageChops

from benchmarks.m09.fixtures import FAMILIES
from benchmarks.m09.run import TRANSFER_METHODS, _case, _encoding_pairs
from benchmarks.m09.transfer import transfer_fixtures
from logo_vectorization.core import digest_bytes, resolve_config


def test_ai01_second_generator_uses_fresh_layout_ids_and_scaled_annotations():
    cases = list(transfer_fixtures(97))
    assert len(cases) == 36
    assert {case.family.name for case in cases}.isdisjoint(
        {family.name for family in FAMILIES}
    )
    assert {case.size for case in cases} == {(270, 170), (540, 340), (810, 510)}
    for case in cases:
        with Image.open(BytesIO(case.input)) as source:
            assert source.size == case.size
            assert source.format == ("JPEG" if case.suffix == "jpg" else "PNG")
        assert len(case.annotations) == (0 if case.variant.startswith("blank-") else 3)
        for label in case.annotations:
            assert label.mask.size == case.size
            x0, y0, x1, y1 = label.mask.getbbox()
            w, h = case.size
            assert label.box.root == (x0 / w, y0 / h, x1 / w, y1 / h)
        assert all(
            ImageChops.multiply(a.mask, b.mask).getbbox() is None
            for a, b in combinations(case.annotations, 2)
        )


def test_ai01_png_and_jpeg_pairs_share_exact_pre_encoding_canvas_and_truth():
    boards = defaultdict(dict)
    repeated = {case.name: case for case in transfer_fixtures(97)}
    for case in transfer_fixtures(97):
        boards[case.family.name][case.variant] = case
        assert digest_bytes(case.input) == digest_bytes(repeated[case.name].input)
    for variants in boards.values():
        for prefix in ("ramp-", "ramp-small-"):
            png, jpeg = (variants[f"{prefix}{suffix}"] for suffix in ("png", "jpeg"))
            assert png.render_sha256 == jpeg.render_sha256
            assert png.render_sha256 is not None
            with Image.open(BytesIO(png.input)) as source:
                assert png.render_sha256 == digest_bytes(
                    source.convert("RGBA").tobytes()
                )
            assert [label.box for label in png.annotations] == [
                label.box for label in jpeg.annotations
            ]
            assert all(
                a.mask.tobytes() == b.mask.tobytes()
                for a, b in zip(png.annotations, jpeg.annotations, strict=True)
            )


def test_ai02_transfer_records_renderer_provenance_and_only_selected_methods(tmp_path):
    example = next(transfer_fixtures(97))
    result = _case(example, resolve_config(), tmp_path / "board", TRANSFER_METHODS)
    assert tuple(result["methods"]) == TRANSFER_METHODS
    assert result["input_sha256"] == digest_bytes(example.input)
    assert result["render_sha256_before_encoding"] == example.render_sha256
    assert result["image_size"] == example.size


def test_ai02_paired_analysis_rejects_a_different_pre_encoding_raster():
    cases = [
        {
            "family": "one",
            "variant": variant,
            "annotation": [],
            "render_sha256_before_encoding": variant,
        }
        for variant in ("ramp-png", "ramp-jpeg")
    ]
    with pytest.raises(ValueError, match="same source"):
        _encoding_pairs(cases, ())


def test_ai02_paired_analysis_rejects_a_missing_png_or_jpeg_counterpart():
    with pytest.raises(ValueError, match="complete PNG/JPEG pairs"):
        _encoding_pairs([{"family": "one", "variant": "ramp-png"}], TRANSFER_METHODS)
