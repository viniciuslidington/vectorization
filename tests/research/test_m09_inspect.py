import json
import subprocess
import sys
from io import BytesIO
from math import floor

import pytest
from PIL import Image, ImageDraw

from benchmarks.m09.inspect import inspect_file
from benchmarks.m09.transfer import transfer_fixtures
from logo_vectorization.core import (
    DetectionResult,
    RasterRef,
    digest_bytes,
    resolve_config,
)


def _cli(source, output):
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "benchmarks.m09.inspect",
            str(source),
            "--output",
            str(output),
        ],
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )


def test_inspect_cli_compares_the_known_merge_and_exports_review_geometry(tmp_path):
    fixture = next(
        case
        for case in transfer_fixtures(97)
        if case.name == "svg-sheet-1/logos-and-distractor"
    )
    source = tmp_path / "my-composition.png"
    source.write_bytes(fixture.input)
    output = tmp_path / "comparison"
    completed = _cli(source, output)
    assert completed.returncode == 0, completed.stderr
    assert (
        "plane-edges-guarded: needs_review (0 detected, 1 review)" in completed.stdout
    )

    report = json.loads((output / "comparison.json").read_text())
    assert source.name not in (output / "comparison.json").read_text()
    assert report["source"] == {"format": "png", "sha256": digest_bytes(fixture.input)}
    before, after = (
        report["methods"][key] for key in ("plane-edges", "plane-edges-guarded")
    )
    unguarded = DetectionResult.model_validate_json(json.dumps(before["detection"]))
    guarded = DetectionResult.model_validate_json(json.dumps(after["detection"]))
    assert unguarded.status.value == "detected"
    assert guarded.status.value == "needs_review"
    assert guarded.instances[0].id == unguarded.instances[0].id
    assert guarded.instances[0].bbox == unguarded.instances[0].bbox
    (mask,) = after["attachment_review_masks"]
    raster = RasterRef.model_validate_json(json.dumps(mask["raster"]))
    raw = (output / mask["mask"]).read_bytes()
    assert raster.artifact.verifies(raw)
    assert guarded.instances[0].mask == raster
    with Image.open(BytesIO(raw)) as png:
        assert png.size == (raster.width, raster.height)
    for evidence in (report["preview"], report["edge_preview"]):
        asset = RasterRef.model_validate_json(json.dumps(evidence["raster"]))
        assert asset.artifact.verifies((output / evidence["file"]).read_bytes())
    with Image.open(output / report["comparison"]) as overlay:
        assert overlay.size == (3 * 540 + 16, 340 + 48)
        second = overlay.crop((548, 48, 1088, 388))
        third = overlay.crop((1096, 48, 1636, 388))
        assert (20, 175, 133) in second.get_flattened_data()
        assert (255, 173, 40) in third.get_flattened_data()


@pytest.mark.parametrize("format_", ["JPEG", "WEBP"])
def test_inspect_falls_back_on_a_flat_opaque_image_without_creating_edge_artifact(
    tmp_path, format_
):
    source = tmp_path / "single-logo.raster"
    image = Image.new("RGB", (120, 100), "white")
    ImageDraw.Draw(image).rectangle((30, 30, 89, 69), fill="#164179")
    image.save(source, format=format_)
    output = tmp_path / "comparison"
    report = inspect_file(source, output, resolve_config())
    assert report["source"]["format"] == format_.lower()
    assert report["edge_preview"] is None
    baseline, boundary = (
        report["methods"][name] for name in ("baseline", "plane-edges")
    )
    assert baseline["detection"] == boundary["detection"]
    assert boundary["reason"] == "low_border_span"
    assert report["methods"]["plane-edges-guarded"]["attachment_review_masks"] == []
    assert not (output / "edge-preview.png").exists()


@pytest.mark.parametrize("payload", [b"not a supported raster", b"%PDF-1.7\n"])
def test_inspect_rejects_non_raster_sources_without_publishing(tmp_path, payload):
    source = tmp_path / "private-origin.bin"
    source.write_bytes(payload)
    output = tmp_path / "comparison"
    result = _cli(source, output)
    assert result.returncode == 2
    assert json.loads(result.stderr)["code"] == "UNSUPPORTED_FEATURE"
    assert str(source) not in result.stderr
    assert not output.exists()


def test_inspect_preserves_an_existing_output_directory(tmp_path):
    source = tmp_path / "image.png"
    Image.new("RGB", (24, 24), "white").save(source)
    output = tmp_path / "comparison"
    output.mkdir()
    existing = output / "comparison.json"
    existing.write_bytes(b"keep this run")
    result = _cli(source, output)
    assert result.returncode == 2
    assert json.loads(result.stderr)["stage"] == "export"
    assert existing.read_bytes() == b"keep this run"
    assert sorted(item.name for item in output.iterdir()) == ["comparison.json"]


def test_comparison_preserves_box_alignment_when_oriented_preview_is_resized(tmp_path):
    source = tmp_path / "oriented.jpg"
    canvas = Image.new("RGB", (1500, 1000), "white")
    ImageDraw.Draw(canvas).rectangle((220, 350, 460, 620), fill="#164179")
    exif = Image.Exif()
    exif[274] = 6
    canvas.save(source, exif=exif, quality=95)
    output = tmp_path / "comparison"
    report = inspect_file(source, output, resolve_config())

    preview = RasterRef.model_validate_json(json.dumps(report["preview"]["raster"]))
    assert (preview.width, preview.height) == (1000, 1500)
    result = DetectionResult.model_validate_json(
        json.dumps(report["methods"]["baseline"]["detection"])
    )
    (instance,) = result.instances
    x0, y0, x1, y1 = preview.to_page.inverse().bounds(instance.bbox).root
    assert (x0, y0, x1, y1) == pytest.approx((379, 220, 650, 461), abs=3)
    with Image.open(output / report["comparison"]) as compare:
        assert compare.size == (3 * 640 + 16, 960 + 48)
        edge = (floor(x0 * 0.64), 48 + floor((y0 + y1) * 0.32))
        assert compare.getpixel(edge) == (20, 175, 133)
