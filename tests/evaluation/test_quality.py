from io import BytesIO

import numpy as np
import pytest
from PIL import Image, ImageDraw

from logo_vectorization.core import (
    ArtifactRef,
    BackgroundPolicy,
    BBox,
    Bounds,
    ErrorCode,
    EvaluationReference,
    EvaluationSettings,
    Frame,
    Issue,
    Producer,
    RasterRef,
    ReferenceKind,
    Scope,
    Severity,
    Stage,
    Strategy,
    VectorAsset,
    digest_bytes,
    resolve_config,
)
from logo_vectorization.core.coordinates import local_to_page
from logo_vectorization.core.identity import asset_id
from logo_vectorization.core.interfaces import QualityEvaluator
from logo_vectorization.core.outcomes import QualityStatus
from logo_vectorization.evaluation import (
    RENDERER,
    RasterQualityEvaluator,
    score_detection,
)
from logo_vectorization.evaluation._metrics import geometry, jpeg_topology_masks
from logo_vectorization.evaluation._svg import inspect_svg
from logo_vectorization.ingestion import MemoryArtifactStore


def test_qa03_jpeg_topology_keeps_source_supported_singletons_and_larger_holes():
    expected = np.zeros((16, 20), dtype=bool)
    expected[2:-2, 2:-2] = True
    expected[5, 5] = expected[5, 9] = False
    expected[10, 7:9] = False
    source = np.full((*expected.shape, 4), 255, dtype=np.uint8)
    source[expected, :3] = 30
    source[5, 5, :3] = 240
    source[10, 7:9, :3] = 240

    masks = jpeg_topology_masks(expected, expected, source)
    assert geometry(expected, expected, topology_masks=masks)["topology"] == 1
    observed = expected.copy()
    observed[5, 5] = True
    assert geometry(expected, observed)["topology"] == 0
    matched = geometry(
        expected,
        observed,
        topology_masks=jpeg_topology_masks(expected, observed, source),
    )
    assert matched["topology"] == 1
    assert matched["reference_holes"] == 2
    assert matched["foreground_iou"] < 1
    observed[7, 12] = False
    assert (
        geometry(
            expected,
            observed,
            topology_masks=jpeg_topology_masks(expected, observed, source),
        )["topology"]
        == 0
    )
    observed[7, 12] = True
    observed[5, 9] = True
    assert (
        geometry(
            expected,
            observed,
            topology_masks=jpeg_topology_masks(expected, observed, source),
        )["topology"]
        == 0
    )


CANVAS = BBox((0, 0, 1, 1))
BOUNDS = Bounds((0, 0, 48, 48))
RING = '<path fill="#2244aa" fill-rule="evenodd" d="M6 6H42V42H6Z M16 16H32V32H16Z"/>'


def svg(body):
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 48 48">{body}</svg>'.encode()


def publish(store, filename, content, mime):
    ref = ArtifactRef(
        key=filename,
        sha256=digest_bytes(content),
        content_type=mime,
        size_bytes=len(content),
    )
    store.publish({ref: content})
    return ref


def raster(store, filename, image, bbox=CANVAS):
    buffer = BytesIO()
    image.save(buffer, "PNG")
    return RasterRef(
        artifact=publish(store, filename, buffer.getvalue(), "image/png"),
        width=image.width,
        height=image.height,
        to_page=local_to_page(Frame.CROP_PIXELS, Bounds((0, 0, *image.size)), bbox),
    )


def asset(store, raw, strategy):
    ref = publish(store, "candidate.svg", raw, "image/svg+xml")
    return VectorAsset(
        id=asset_id("ring", strategy, ref.sha256),
        logo_id="ring",
        strategy=strategy,
        svg=ref,
        view_box=BOUNDS,
        producer=Producer(name="test", version="1"),
    )


def fixture(*, opaque=False, empty=False):
    store = MemoryArtifactStore()
    image = Image.new("RGBA", (48, 48), "white" if opaque else (0, 0, 0, 0))
    mask = Image.new("L", image.size)
    if not empty:
        for surface, fill, hole in (
            (image, "#2244aa", "white" if opaque else (0, 0, 0, 0)),
            (mask, 255, 0),
        ):
            draw = ImageDraw.Draw(surface)
            draw.rectangle((6, 6, 41, 41), fill)
            draw.rectangle((16, 16, 31, 31), hole)
    reference = EvaluationReference(
        logo_id="ring",
        raster=raster(store, "reference.png", image),
        mask=raster(store, "mask.png", mask),
        bbox=CANVAS,
        local_to_page=local_to_page(Frame.SVG_LOCAL, BOUNDS, CANVAS),
        background=BackgroundPolicy.PRESERVE,
        kind=ReferenceKind.GROUND_TRUTH,
        settings=EvaluationSettings(renderer=RENDERER, width=48, height=48),
    )
    return store, reference


@pytest.mark.parametrize(
    "strategy,floor",
    [(Strategy.NATIVE_EXTRACTION, 0.99), (Strategy.RASTER_TRACING, 0.95)],
)
def test_qa02_qa03_identity_measures_masks_color_contour_and_required_gates(
    strategy, floor
):
    store, reference = fixture()
    evaluator: QualityEvaluator = RasterQualityEvaluator(store)
    result = evaluator.evaluate(
        asset(store, svg(RING), strategy), reference, resolve_config()
    )
    assert result.status == QualityStatus.PASSED
    assert result.reference_kind == ReferenceKind.GROUND_TRUTH
    assert result.settings.backgrounds_srgb == ((0, 0, 0), (1, 1, 1))
    metrics = {metric.name: metric for metric in result.metrics}
    for name in ("foreground_iou", "ssim", "topology"):
        assert metrics[name].value == 1
    assert metrics["foreground_iou"].limit.bound == floor
    assert metrics["reference_holes"].value == 1
    assert metrics["delta_e00_p50"].value == 0
    assert metrics["contour_p95_px"].value == 0
    assert metrics["visible_paths"].value == 1
    assert metrics["normalized_segments"].value == 8


@pytest.mark.parametrize(
    ("body", "opaque", "expected_critical"),
    [
        (RING.replace("#2244aa", "#af2244"), False, False),
        (RING.replace(" M16 16H32V32H16Z", ""), False, True),
        ("", False, True),
        ('<rect width="48" height="48" fill="white"/>', True, True),
        (
            '<defs><clipPath id="left"><rect width="24" height="48"/></clipPath></defs>'
            + f'<g clip-path="url(#left)">{RING}</g>',
            False,
            True,
        ),
    ],
)
def test_qa03_qa04_negative_controls(body, opaque, expected_critical):
    store, reference = fixture(opaque=opaque)
    report = RasterQualityEvaluator(store).evaluate(
        asset(store, svg(body), Strategy.RASTER_TRACING), reference, resolve_config()
    )
    assert report.status == QualityStatus.FAILED
    assert bool(report.critical_failures) == expected_critical


@pytest.mark.parametrize(
    "raw",
    [
        svg('<use href="https://example.invalid/a.svg#logo"/>'),
        svg("<g>"),
        svg("<script/>"),
        svg("<foreignObject/>"),
        svg('<g onclick="0"/>'),
        svg('<path style="fill:url(https://example.invalid/a.svg#ink)" d="M0 0L1 1"/>'),
        svg(
            '<rect clip-path="url(https://example.invalid/a.svg#clip)" width="1" height="1"/>'
        ),
        svg('<g id="loop"><use href="#loop"/></g>'),
        svg('<path d="M"/>'),
        ('<!DOCTYPE svg [<!ENTITY a "logo">]>' + svg(RING).decode()).encode("utf-16"),
    ],
)
def test_qa03_sec02_unsupported_svg_cannot_pass(raw):
    store, reference = fixture()
    result = RasterQualityEvaluator(store).evaluate(
        asset(store, raw, Strategy.NATIVE_EXTRACTION), reference, resolve_config()
    )
    assert result.status == QualityStatus.FAILED
    assert result.critical_failures[0].code == ErrorCode.UNSUPPORTED_FEATURE
    assert all(metric.value is None for metric in result.metrics if metric.required)


def test_qa02_maps_mask_from_its_own_crop_pixel_frame():
    store, reference = fixture(opaque=True)
    mask = Image.new("L", (36, 36), 255)
    ImageDraw.Draw(mask).rectangle((10, 10, 25, 25), 0)
    reference = reference.model_copy(
        update={
            "mask": raster(
                store, "cropped.png", mask, BBox((6 / 48, 6 / 48, 42 / 48, 42 / 48))
            ),
        }
    )
    body = '<rect width="48" height="48" fill="white"/>' + RING
    report = RasterQualityEvaluator(store).evaluate(
        asset(store, svg(body), Strategy.RASTER_TRACING), reference, resolve_config()
    )
    assert report.status == QualityStatus.PASSED


def test_qa02_missing_opaque_mask_requires_review_despite_pixel_identity():
    store, reference = fixture(opaque=True)
    body = '<rect width="48" height="48" fill="white"/>' + RING
    reference = reference.model_copy(update={"mask": None, "kind": ReferenceKind.PROXY})
    report = RasterQualityEvaluator(store).evaluate(
        asset(store, svg(body), Strategy.NATIVE_EXTRACTION), reference, resolve_config()
    )
    assert report.status == QualityStatus.NEEDS_REVIEW
    assert report.reference_kind == ReferenceKind.PROXY
    metrics = {metric.name: metric for metric in report.metrics}
    assert metrics["ssim"].value == 1
    assert metrics["topology"].value is None


def test_qa03_both_empty_cannot_pass_and_asset_warning_is_preserved():
    store, reference = fixture(empty=True)
    evaluator = RasterQualityEvaluator(store)
    blank = asset(store, svg(""), Strategy.NATIVE_EXTRACTION)
    result = evaluator.evaluate(blank, reference, resolve_config())
    assert result.status == QualityStatus.NEEDS_REVIEW
    assert (
        next(
            metric for metric in result.metrics if metric.name == "foreground_iou"
        ).value
        is None
    )

    store, reference = fixture()
    candidate = asset(store, svg(RING), Strategy.RASTER_TRACING)
    warning = Issue.create(
        ErrorCode.QUALITY_GATE_FAILED,
        Scope.ASSET,
        Stage.TRACING,
        candidate.id,
        severity=Severity.WARNING,
    )
    result = RasterQualityEvaluator(store).evaluate(
        candidate.model_copy(update={"issues": (warning,)}), reference, resolve_config()
    )
    assert result.status == QualityStatus.NEEDS_REVIEW
    assert result.issues == (warning,)


def test_qa02_does_not_optimize_alignment_or_use_unverified_reference(monkeypatch):
    store, reference = fixture()
    candidate = asset(store, svg(RING), Strategy.NATIVE_EXTRACTION)
    evaluator = RasterQualityEvaluator(store)
    shifted = local_to_page(Frame.SVG_LOCAL, BOUNDS, BBox((0.01, 0, 1, 1)))
    result = evaluator.evaluate(
        candidate,
        reference.model_copy(update={"local_to_page": shifted}),
        resolve_config(),
    )
    assert result.status == QualityStatus.NEEDS_REVIEW
    assert all(metric.value is None for metric in result.metrics if metric.required)

    read = store.read

    def tampered_read(ref, *, max_bytes):
        raw = read(ref, max_bytes=max_bytes)
        return raw + b"\n" if ref == reference.raster.artifact else raw

    monkeypatch.setattr(store, "read", tampered_read)
    result = evaluator.evaluate(candidate, reference, resolve_config())
    assert result.status == QualityStatus.NEEDS_REVIEW
    assert result.issues[0].code == ErrorCode.INVALID_INPUT


def test_qa03_complexity_excludes_definitions_and_inherited_invisible_paths():
    _, count = inspect_svg(
        svg(
            '<defs><path id="source" d="M1 1C2 2 3 3 4 4L6 1Z"/></defs>'
            '<g fill="none"><path d="M1 1H6V8Z"/><line x2="6" y2="8"/></g>'
            '<use href="#source"/>'
        )
    )
    assert (count.paths, count.segments, count.points) == (1, 3, 5)


def test_qa04_matching_prioritizes_cardinality_before_iou():
    expected = (BBox((0, 0, 0.5, 1)), BBox((0.06, 0, 0.56, 1)))
    predictions = (BBox((0, 0, 0.5, 1)), BBox((0, 0, 0.4, 1)))
    scores = score_detection(expected, predictions)
    assert [pair[:2] for pair in scores.matches] == [(0, 1), (1, 0)]
    assert scores.precision == scores.recall == scores.f1 == 1


def test_qa04_detection_reports_merged_split_and_empty_cases():
    boxes = (BBox((0, 0, 0.5, 1)), BBox((0.5, 0, 1, 1)))
    merged = score_detection(boxes, (CANVAS,))
    assert merged.merges == (0,)
    assert merged.false_positives == (0,)
    assert merged.false_negatives == (0, 1)
    assert not merged.exact_count
    assert score_detection((CANVAS,), boxes).splits == (0,)
    empty = score_detection((), ())
    assert empty.precision is empty.recall is empty.f1 is None
    assert empty.exact_count
    assert score_detection(boxes, ()).recall == 0


def test_qa02_antialiased_or_translucent_marks_cannot_escape_roi():
    store, reference = fixture()
    # The additional mark is below the geometry alpha cutoff and outside the
    # annotated silhouette, but its appearance must still count.
    body = RING + '<rect x="0" width="2" height="48" fill="#2244aa" opacity=".49"/>'
    candidate = asset(store, svg(body), Strategy.NATIVE_EXTRACTION)
    report = RasterQualityEvaluator(store).evaluate(
        candidate, reference, resolve_config()
    )
    metrics = {metric.name: metric.value for metric in report.metrics}
    assert metrics["foreground_iou"] == 1
    assert metrics["ssim"] < 0.99
    assert report.status == QualityStatus.FAILED


def test_qa02_declared_viewport_must_not_be_silently_corrected():
    store, reference = fixture()
    malformed = svg(RING).replace(b"viewBox=", b'width="480" height="48" viewBox=')
    candidate = asset(store, malformed, Strategy.NATIVE_EXTRACTION)
    report = RasterQualityEvaluator(store).evaluate(
        candidate, reference, resolve_config()
    )
    assert report.status == QualityStatus.FAILED
    assert next(m for m in report.metrics if m.name == "ssim").value is None


def test_qa03_nearly_deleted_essential_hole_fails_even_with_high_iou_and_ssim():
    store = MemoryArtifactStore()
    size = (480, 480)
    bounds = Bounds((0, 0, *size))
    original = Image.new("RGBA", size, "#2244aa")
    ImageDraw.Draw(original).rectangle((235, 235, 244, 244), (0, 0, 0, 0))
    reference = EvaluationReference(
        logo_id="ring",
        raster=raster(store, "reference.png", original),
        mask=raster(store, "reference-mask.png", original.getchannel("A")),
        bbox=CANVAS,
        local_to_page=local_to_page(Frame.SVG_LOCAL, bounds, CANVAS),
        kind=ReferenceKind.GROUND_TRUTH,
        background=BackgroundPolicy.PRESERVE,
        settings=EvaluationSettings(renderer=RENDERER, width=480, height=480),
    )
    raw = svg(
        '<path fill="#2244aa" fill-rule="evenodd" d="M0 0H480V480H0Z M240 240H241V241H240Z"/>'
    )
    raw = raw.replace(b"0 0 48 48", b"0 0 480 480")
    candidate = asset(store, raw, Strategy.NATIVE_EXTRACTION).model_copy(
        update={"view_box": bounds}
    )
    report = RasterQualityEvaluator(store).evaluate(
        candidate, reference, resolve_config()
    )
    values = {metric.name: metric.value for metric in report.metrics}
    assert values["foreground_iou"] >= 0.99
    assert values["ssim"] >= 0.99
    assert values["topology"] == 0
    assert report.critical_failures
    assert report.status == QualityStatus.FAILED


@pytest.mark.parametrize("keeps_mark", [True, False])
def test_qa03_isolated_alpha_pixel_does_not_supply_a_proxy_foreground(keeps_mark):
    store = MemoryArtifactStore()
    size = (480, 480)
    bounds = Bounds((0, 0, *size))
    original = Image.new("RGBA", size, "white")
    original.putpixel((0, 0), (0, 0, 0, 0))
    ImageDraw.Draw(original).rectangle((235, 235, 244, 244), "#2244aa")
    reference = EvaluationReference(
        logo_id="ring",
        raster=raster(store, "reference.png", original),
        bbox=CANVAS,
        local_to_page=local_to_page(Frame.SVG_LOCAL, bounds, CANVAS),
        kind=ReferenceKind.PROXY,
        background=BackgroundPolicy.PRESERVE,
        settings=EvaluationSettings(renderer=RENDERER, width=480, height=480),
    )
    body = '<path fill="white" fill-rule="evenodd" d="M0 0H480V480H0Z M0 0H1V1H0Z"/>'
    if keeps_mark:
        body += '<rect x="235" y="235" width="10" height="10" fill="#2244aa"/>'
    raw = svg(body)
    candidate = asset(
        store,
        raw.replace(b"0 0 48 48", b"0 0 480 480"),
        Strategy.NATIVE_EXTRACTION,
    ).model_copy(update={"view_box": bounds})
    report = RasterQualityEvaluator(store).evaluate(
        candidate, reference, resolve_config()
    )
    values = {metric.name: metric.value for metric in report.metrics}
    assert values["foreground_iou"] is None
    assert values["topology"] is None
    if keeps_mark:
        assert values["ssim"] == 1
        assert report.status == QualityStatus.NEEDS_REVIEW
    else:
        assert values["ssim"] < 0.99
        assert report.status == QualityStatus.FAILED


def test_qa04_iou_cutoff_includes_exactly_three_quarters_after_normalization():
    expected = (BBox((1 / 6, 0, 5 / 6, 1)),)
    predicted = (BBox((2 / 6, 0, 5 / 6, 1)),)
    scores = score_detection(expected, predicted)
    assert scores.matches[0][2] == pytest.approx(0.75)


def test_qa02_opaque_backdrop_with_transparent_edge_is_still_measurable():
    store, reference = fixture(opaque=True)
    with Image.open(BytesIO(store.resolve(reference.raster.artifact))) as original:
        original = original.copy()
    original.putpixel((0, 0), (0, 0, 0, 0))
    modified = raster(store, "edge.png", original)
    body = (
        '<path fill="white" fill-rule="evenodd" d="M0 0H48V48H0Z M0 0H1V1H0Z"/>' + RING
    )
    candidate = asset(store, svg(body), Strategy.NATIVE_EXTRACTION)
    report = RasterQualityEvaluator(store).evaluate(
        candidate, reference.model_copy(update={"raster": modified}), resolve_config()
    )
    assert report.status == QualityStatus.PASSED
    assert (
        next(
            metric for metric in report.metrics if metric.name == "foreground_iou"
        ).value
        == 1
    )


def test_sec01_svg_budget_and_renderer_deadline_block_approval(monkeypatch):
    from subprocess import TimeoutExpired

    from logo_vectorization.evaluation import evaluator as implementation

    store, reference = fixture()
    candidate = asset(store, svg(RING), Strategy.NATIVE_EXTRACTION)
    evaluator = RasterQualityEvaluator(store)
    exhausted = resolve_config({"limits.max_components_per_page": 1})
    report = evaluator.evaluate(candidate, reference, exhausted)
    assert report.status == QualityStatus.NEEDS_REVIEW
    assert report.issues[0].code == ErrorCode.LIMIT_EXCEEDED
    extra_backgrounds = reference.settings.model_copy(
        update={
            "backgrounds_srgb": ((0.2, 0.5, 0.1),) * 17,
        }
    )
    report = evaluator.evaluate(
        candidate,
        reference.model_copy(update={"settings": extra_backgrounds}),
        resolve_config(),
    )
    assert report.status == QualityStatus.NEEDS_REVIEW
    assert report.issues[0].code == ErrorCode.LIMIT_EXCEEDED

    def expired(command, *, timeout, **kwargs):
        assert 0 < timeout <= 120
        raise TimeoutExpired(command, timeout)

    monkeypatch.setattr(implementation, "run", expired)
    report = evaluator.evaluate(candidate, reference, resolve_config())
    assert report.status == QualityStatus.NEEDS_REVIEW
    assert report.issues[0].code == ErrorCode.TIMEOUT
    assert next(m for m in report.metrics if m.name == "ssim").value is None
