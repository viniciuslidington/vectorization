import json
import os
import subprocess
import sys
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pymupdf
import pytest
from PIL import Image, ImageDraw

from logo_vectorization.core import (
    ArtifactRef,
    ErrorCode,
    Issue,
    Manifest,
    ProcessingStatus,
    RunResult,
    RunStatus,
    Scope,
    Stage,
    StageError,
    Strategy,
    VectorAsset,
    asset_id,
    resolve_config,
)
from logo_vectorization.exporters import LocalManifestExporter
from logo_vectorization.ingestion import MemoryArtifactStore
from logo_vectorization.pipeline import baseline_pipeline


@pytest.fixture
def vector_pdf(tmp_path):
    path = tmp_path / "synthetic.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=800, height=220)
        page.draw_rect(page.rect, color=None, fill=(0.15, 0.1, 0.2))
        for index, x in enumerate((45, 230, 415, 600)):
            fill = (0.9, 0.4, 0.35) if index % 2 else (0.25, 0.7, 0.45)
            page.draw_rect((x, 54, x + 110, 164), color=None, fill=fill)
        path.write_bytes(pdf.tobytes(no_new_id=True))
    return path


def cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "logo_vectorization.cli", *map(str, args)],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_int01_int03_four_pdf_assets_are_approved_and_reruns_are_stable(
    tmp_path, vector_pdf
):
    inspection = cli("inspect", vector_pdf)
    assert inspection.returncode == 0, inspection.stderr
    summary = json.loads(inspection.stdout)
    assert len(summary["detections"][0]["instances"]) == 4
    assert not (tmp_path / "first").exists()

    for name in ("first", "second"):
        output = tmp_path / name
        processed = cli("process", vector_pdf, "--output", output)
        assert processed.returncode == 0, processed.stderr
        assert json.loads(processed.stdout)["approved_count"] == 4
        manifest = Manifest.model_validate_json((output / "manifest.json").read_bytes())
        assert manifest.summary.status == RunStatus.COMPLETED
        assert [outcome.asset.svg.key for outcome in manifest.outcomes] == [
            "logo_001.svg",
            "logo_002.svg",
            "logo_003.svg",
            "logo_004.svg",
        ]
        assert all(
            outcome.asset.strategy == Strategy.NATIVE_EXTRACTION
            for outcome in manifest.outcomes
        )
        for ref in manifest.artifacts:
            assert ref.verifies((output / ref.key).read_bytes())
    assert (tmp_path / "first/manifest.json").read_bytes() == (
        tmp_path / "second/manifest.json"
    ).read_bytes()

    retry = cli("process", vector_pdf, "--output", tmp_path / "first")
    assert retry.returncode == 2
    assert (tmp_path / "first/manifest.json").read_bytes() == (
        tmp_path / "second/manifest.json"
    ).read_bytes()


def test_int01_raster_cli_approves_a_traced_ring(tmp_path):
    source = tmp_path / "ring.png"
    canvas = Image.new("RGBA", (120, 120))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((24, 24, 95, 95), "#435698")
    draw.rectangle((45, 45, 74, 74), (0, 0, 0, 0))
    canvas.save(source)
    out = tmp_path / "new-parent/trace"
    result = cli("process", source, "--output", out, "--refine")
    assert result.returncode == 0, result.stderr
    manifest = Manifest.model_validate_json((out / "manifest.json").read_bytes())
    (outcome,) = manifest.outcomes
    assert outcome.status == ProcessingStatus.APPROVED
    assert outcome.asset.strategy == Strategy.RASTER_TRACING
    assert (out / "logo_001.svg").is_file()
    assert not (out / "review").exists()


@pytest.mark.parametrize("source_format", ["JPEG", "PNG"])
def test_opaque_raster_retry_preserves_the_mask_and_passes_the_original_reference(
    source_format,
):
    image = Image.new("RGB", (210, 250), "white")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((7, 8, 202, 241), radius=14, width=5, outline="black")
    draw.ellipse((40, 25, 168, 148), outline=(234, 29, 44), width=12)
    for x in range(24, 185):
        fraction = (x - 24) / 160
        red = (
            int(115 + 122 * fraction),
            int(20 + 23 * fraction),
            int(26 + 35 * fraction),
        )
        gray = (int(2 + 80 * fraction),) * 3
        draw.line((x, 155, x, 179), fill=red)
        draw.line((x, 188, x, 224), fill=gray)
    draw.rectangle((88, 194, 121, 218), fill="white")
    encoded = BytesIO()
    image.save(encoded, "JPEG", quality=80, subsampling=2)
    if source_format == "PNG":
        # A lossless re-encoding retains the JPEG's tracing challenges.
        with Image.open(encoded) as decoded:
            png = BytesIO()
            decoded.save(png, "PNG")
        encoded = png

    def process(config):
        store = MemoryArtifactStore()
        source = store.add_source(encoded.getvalue(), config=config)
        (outcome,) = baseline_pipeline(store).process(source, config).outcomes
        return outcome

    baseline = process(resolve_config({"options.tracing.max_colors": 8}))
    improved = process(resolve_config())
    assert baseline.status == ProcessingStatus.FAILED
    assert improved.status == ProcessingStatus.APPROVED
    assert baseline.asset is not None and improved.asset is not None
    assert baseline.report is not None and improved.report is not None
    original_provenance = {item.key: item.value for item in baseline.asset.provenance}
    provenance = {item.key: item.value for item in improved.asset.provenance}
    assert provenance["tracing.mask_preserving"] is True
    assert (
        provenance["tracing.source_crop_sha256"]
        == original_provenance["tracing.source_crop_sha256"]
    )
    assert (
        provenance["tracing.reference_mask_sha256"]
        == original_provenance["tracing.reference_mask_sha256"]
    )
    metrics = {metric.name: metric.value for metric in improved.report.metrics}
    assert metrics["ssim"] >= 0.95
    assert metrics["foreground_iou"] == 1
    assert metrics["topology"] == 1


def test_input_byte_limit_does_not_reject_larger_derived_artifacts(tmp_path):
    source = tmp_path / "diamond.png"
    image = Image.new("RGBA", (120, 120))
    draw = ImageDraw.Draw(image)
    draw.polygon(((60, 18), (102, 60), (60, 102), (18, 60)), fill="#435698")
    draw.polygon(((60, 39), (81, 60), (60, 81), (39, 60)), fill=(0, 0, 0, 0))
    image.save(source)
    limit = source.stat().st_size
    config_path = tmp_path / "config.json"

    def write_limit(input_limit):
        config_path.write_text(
            resolve_config({"limits.max_input_bytes": input_limit}).model_dump_json()
        )

    write_limit(limit)
    out = tmp_path / "accepted"
    result = cli("process", source, "--output", out, "--config", config_path)
    assert result.returncode == 0, result.stderr or result.stdout
    assert (out / "logo_001.svg").stat().st_size > limit

    write_limit(limit - 1)
    rejected = tmp_path / "rejected"
    result = cli("process", source, "--output", rejected, "--config", config_path)
    assert result.returncode == 2
    assert json.loads(result.stderr)["code"] == "LIMIT_EXCEEDED"
    assert not rejected.exists()


def test_tracing_diagnostic_requires_fresh_output_and_preserves_source(tmp_path):
    source = tmp_path / "page-01-logo-01-raw.png"
    image = Image.new("RGBA", (120, 120))
    draw = ImageDraw.Draw(image)
    draw.rectangle((24, 24, 95, 95), "#435698")
    draw.rectangle((45, 45, 74, 74), (0, 0, 0, 0))
    image.save(source)
    original = source.read_bytes()
    script = Path(__file__).resolve().parents[2] / "scripts" / "inspect_tracing.py"

    def inspect(output):
        return subprocess.run(
            [sys.executable, script, source, output, "--verify"],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )

    collision = inspect(tmp_path)
    assert collision.returncode == 2, collision.stderr
    assert source.read_bytes() == original
    assert not (tmp_path / "tracing.json").exists()

    fresh = tmp_path / "diagnostic"
    result = inspect(fresh)
    assert result.returncode == 0, result.stderr
    artifacts = {path.name: path.read_bytes() for path in fresh.iterdir()}
    assert "tracing.json" in artifacts
    assert "page-01-logo-01.svg" in artifacts
    assert inspect(fresh).returncode == 2
    assert {path.name: path.read_bytes() for path in fresh.iterdir()} == artifacts
    assert source.read_bytes() == original


def test_tracing_diagnostic_rejects_fifo_without_waiting_for_a_writer(tmp_path):
    source = tmp_path / "source.png"
    os.mkfifo(source)
    output = tmp_path / "diagnostic"
    script = Path(__file__).resolve().parents[2] / "scripts" / "inspect_tracing.py"
    result = subprocess.run(
        [sys.executable, script, source, output],
        check=False,
        capture_output=True,
        timeout=5,
    )
    assert result.returncode == 2
    assert not output.exists()


def test_int02_one_failed_logo_keeps_other_assets(tmp_path, vector_pdf, monkeypatch):
    config = resolve_config()
    store = MemoryArtifactStore()
    pipeline = baseline_pipeline(store)
    original = pipeline._extractor.extract_vector
    calls = []

    def fail_second(logo, bounded):
        calls.append(logo.logo_id)
        if len(calls) == 2:
            raise StageError(
                Issue.create(
                    ErrorCode.EXTRACTION_FAILED,
                    Scope.INSTANCE,
                    Stage.EXTRACTION,
                    logo.logo_id,
                )
            )
        return original(logo, bounded)

    monkeypatch.setattr(pipeline._extractor, "extract_vector", fail_second)

    def never(*args, **kwargs):
        pytest.fail("native extraction failure cannot fall back to raster")

    monkeypatch.setattr(pipeline._tracer, "trace_raster", never)
    result = pipeline.process(store.add_file(vector_pdf, config=config), config)
    assert len(calls) == 4
    assert result.summary.status == RunStatus.PARTIAL
    assert result.summary.approved_count == 3
    assert result.outcomes[1].status == ProcessingStatus.FAILED
    assert result.outcomes[1].issues[0].code == ErrorCode.EXTRACTION_FAILED
    out = tmp_path / "partial"
    LocalManifestExporter(store).export(result, out, config)
    assert sorted(path.name for path in out.glob("*.svg")) == [
        "logo_001.svg",
        "logo_003.svg",
        "logo_004.svg",
    ]

    unreadable = result.outcomes[0].asset.svg
    read = store.read

    def fail_read(ref, *, max_bytes):
        if ref == unreadable:
            raise OSError("simulation of one missing SVG")
        return read(ref, max_bytes=max_bytes)

    monkeypatch.setattr(store, "read", fail_read)
    degraded = tmp_path / "degraded"
    manifest = LocalManifestExporter(store).export(result, degraded, config)
    assert manifest.summary.approved_count == 2
    assert manifest.outcomes[0].issues[0].stage == Stage.EXPORT
    assert sorted(path.name for path in degraded.glob("*.svg")) == [
        "logo_003.svg",
        "logo_004.svg",
    ]


def test_int02_ambiguous_detection_exits_review_and_invalid_input_aborts(tmp_path):
    ambiguous = tmp_path / "ambiguous.pdf"
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=300, height=150)
        for x in (20, 62):
            page.draw_rect((x, 40, x + 52, 100), color=None, fill=(0, 0, 0))
        ambiguous.write_bytes(pdf.tobytes(no_new_id=True))
    review = tmp_path / "reviewed"
    process = cli("process", ambiguous, "--output", review)
    assert process.returncode == 3, process.stderr
    manifest = Manifest.model_validate_json((review / "manifest.json").read_bytes())
    assert manifest.summary.status == RunStatus.NEEDS_REVIEW
    assert not list(review.glob("*.svg"))

    invalid = tmp_path / "private-name.pdf"
    invalid.write_bytes(b"invalid bytes")
    target = tmp_path / "invalid"
    process = cli("process", invalid, "--output", target)
    assert process.returncode == 2
    assert json.loads(process.stderr)["code"] == "UNSUPPORTED_FEATURE"
    assert str(invalid) not in process.stderr
    assert not target.exists()


@pytest.mark.parametrize("unsafe", [False, True])
def test_int03_review_artifacts_require_opt_in_and_remain_isolated(tmp_path, unsafe):
    fixture = (
        Path(__file__).resolve().parents[1] / "fixtures/foundation/successful.json"
    )
    original = Manifest.model_validate_json(fixture.read_bytes())
    (instance,) = original.outcomes
    raw = (
        b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 10">'
        + (b"<script/>" if unsafe else b'<rect width="20" height="10"/>')
        + b"</svg>"
    )
    ref = ArtifactRef(
        key="internal/candidate.svg",
        content_type="image/svg+xml",
        sha256=sha256(raw).hexdigest(),
    )
    store = MemoryArtifactStore()
    store.publish({ref: raw})
    asset = VectorAsset.model_validate(
        {
            **instance.asset.model_dump(),
            "svg": ref,
            "id": asset_id(instance.logo_id, instance.asset.strategy, ref.sha256),
        }
    )
    outcome = instance.model_copy(
        update={
            "asset": asset,
            "report": None,
            "status": ProcessingStatus.NEEDS_REVIEW,
            "issues": (
                Issue.create(
                    ErrorCode.QUALITY_GATE_FAILED,
                    Scope.ASSET,
                    Stage.EVALUATION,
                    asset.id,
                ),
            ),
        }
    )
    from logo_vectorization.core import RunSummary

    results = RunResult(
        document=original.document,
        detections=original.detections,
        outcomes=(outcome,),
        summary=RunSummary.from_outcomes(original.detections, (outcome,)),
    )
    config = resolve_config()
    LocalManifestExporter(store).export(results, tmp_path / "default", config)
    assert not list((tmp_path / "default").rglob("*.svg"))
    exporter = LocalManifestExporter(store, include_review=True)
    exported = exporter.export(results, tmp_path / "opt-in", config)
    assert not list((tmp_path / "opt-in").glob("*.svg"))
    assert (tmp_path / "opt-in/review/logo_001.svg").exists() == (not unsafe)
    if not unsafe:
        assert exported.outcomes[0].asset.svg.key == "review/logo_001.svg"

    link = tmp_path / "export-link"
    link.symlink_to(tmp_path / "default", target_is_directory=True)
    with pytest.raises(StageError) as error:
        exporter.export(results, link, config)
    assert error.value.issue.code == ErrorCode.INVALID_INPUT


@pytest.mark.parametrize(
    ("option", "value"),
    [
        ("options.detection.max_atoms", -1),
        ("options.isolation.background", "unknown"),
        ("options.tracing.mode", "unknown"),
        ("options.geometry.tolerance_px", 2.0),
        ("options.extraction.authorized_font_sha256", "invalid-digest"),
    ],
)
def test_bad_module_config_aborts_before_publication(
    tmp_path, vector_pdf, option, value
):
    config = tmp_path / "invalid-config.json"
    config.write_text(
        resolve_config({option: value}).model_dump_json(), encoding="utf-8"
    )
    output = tmp_path / "never-created"
    result = cli("process", vector_pdf, "--config", config, "--output", output)
    assert result.returncode == 2
    issue = json.loads(result.stderr)
    assert issue["code"] == "INVALID_INPUT" and issue["stage"] == "pipeline"
    assert not output.exists()
