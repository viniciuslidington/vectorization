from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from benchmarks.m09.diffvg_fit import foreground, read_scene, source_loss
from benchmarks.m09.run_diffvg import choose_candidate
from logo_vectorization.core import Manifest, Metric, QualityReport, QualityStatus


def _report(status, ssim, iou):
    fixture = (
        Path(__file__).resolve().parents[1] / "fixtures/foundation/successful.json"
    )
    template = Manifest.model_validate_json(fixture.read_bytes()).outcomes[0].report
    assert template is not None
    return QualityReport(
        asset_id=template.asset_id,
        evaluator=template.evaluator,
        reference_kind=template.reference_kind,
        settings=template.settings,
        status=status,
        metrics=(
            Metric(name="ssim", required=True, unit="ratio", value=ssim),
            Metric(name="foreground_iou", required=True, unit="ratio", value=iou),
        ),
    )


def test_ai03_optimizer_cannot_promote_an_unapproved_or_worse_candidate():
    baseline = _report(QualityStatus.FAILED, 0.91, 0.98)
    acceptable = _report(QualityStatus.PASSED, 0.96, 0.979)
    assert choose_candidate("fit", baseline, acceptable) == "selected"
    assert (
        choose_candidate(
            "fit", baseline, _report(QualityStatus.NEEDS_REVIEW, 0.99, 0.99)
        )
        == "independent_quality_gate"
    )
    assert (
        choose_candidate("fit", baseline, _report(QualityStatus.PASSED, 0.99, 0.96))
        == "no_quality_gain"
    )
    assert choose_candidate("fit", baseline, None) == "candidate_missing"
    assert (
        choose_candidate("vector_topology_guard", baseline, acceptable)
        == "vector_topology_guard"
    )
    assert (
        choose_candidate("no_independent_source_gain", baseline, acceptable)
        == "no_independent_source_gain"
    )


def test_ai03_opaque_topology_excludes_paper_and_transparent_loss_ignores_hidden_rgb():
    opaque = Image.new("RGBA", (4, 3), "#ffffff")
    opaque.putpixel((1, 1), (28, 50, 150, 255))
    assert np.count_nonzero(np.asarray(foreground(opaque, opaque=True))) == 1
    hidden = Image.new("RGBA", (4, 3), (255, 0, 0, 0))
    transparent = Image.new("RGBA", (4, 3))
    assert source_loss(hidden, transparent) == 0
    assert source_loss(opaque, transparent) > 0


def test_ai03_fit_accepts_the_vtracer_polygon_subset_and_checks_its_source_canvas():
    svg = b"""<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8" viewBox="0 0 8 8" overflow="hidden">
    <g transform="matrix(1 0 0 1 0 0)">
      <path d="M1 1 L7 1 L7 7 L1 7Z M2 2 L2 6 L6 6 L6 2Z" fill="#123456" fill-rule="evenodd" transform="translate(0 0)"/>
    </g></svg>"""
    _, [(node, rings)] = read_scene(svg, (8, 8))
    assert len(rings) == 2
    assert node.attrib["fill-rule"] == "evenodd"
    with pytest.raises(ValueError, match="viewBox"):
        read_scene(svg, (7, 8))
    with pytest.raises(ValueError):
        read_scene(svg.replace(b"</g>", b"<script/></g>"), (8, 8))
