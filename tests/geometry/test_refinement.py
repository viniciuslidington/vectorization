import json
import subprocess
import sys
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from logo_vectorization.core import (
    BackgroundPolicy,
    EvaluationReference,
    EvaluationSettings,
    InstanceStatus,
    LogoInstance,
    Producer,
    ReferenceKind,
    canonical_json,
    instance_id,
    resolve_config,
)
from logo_vectorization.core.interfaces import AssetRefiner
from logo_vectorization.geometry import PolygonRefiner
from logo_vectorization.geometry import refiner as refiner_module
from logo_vectorization.geometry._canvas import parse_svg
from logo_vectorization.geometry._contours import fit_ring, parse_rings, same_topology
from logo_vectorization.ingestion import IngestionParser, MemoryArtifactStore
from logo_vectorization.isolation import BaselineIsolator
from logo_vectorization.tracing import VTracerRasterTracer


def fixture(name):
    image = Image.new("RGBA", (300, 200))
    draw = ImageDraw.Draw(image)
    if name == "ring":
        draw.ellipse((60, 17, 233, 183), fill="#2e83bf")
        draw.ellipse((86, 43, 207, 153), fill=(0, 0, 0, 0))
    elif name == "irregular":
        draw.polygon(
            [
                (32, 136),
                (101, 42),
                (145, 72),
                (193, 21),
                (239, 168),
                (162, 137),
                (109, 178),
            ],
            fill="#df446c",
        )
    elif name == "thin":
        draw.line((42, 110, 239, 110), width=1, fill="#173838")
        draw.point((241, 111), fill="#a10b50")
    else:
        draw.rounded_rectangle((45, 24, 250, 160), radius=34, fill="#174d87")
        draw.polygon([(96, 57), (131, 50), (172, 139), (147, 139)], fill=(0, 0, 0, 0))
    payload = BytesIO()
    image.save(payload, format="PNG")
    return payload.getvalue()


def handoff(data):
    store = MemoryArtifactStore()
    config = resolve_config()
    source = store.add_source(data, config=config)
    (page,) = IngestionParser(store).parse_document(source, config).pages
    (part,) = page.components
    logo = LogoInstance(
        id=instance_id(page.id, 0),
        page_id=page.id,
        component_ids=(part.id,),
        bbox=part.bbox,
        method=Producer(name="fixture", version="1"),
        status=InstanceStatus.DETECTED,
    )
    isolated = BaselineIsolator(store).isolate_logo(page, logo, config)
    crop = isolated.crop
    assert crop is not None
    vector = VTracerRasterTracer(store).trace_raster(isolated, config)
    reference = EvaluationReference(
        logo_id=logo.id,
        source_ref=isolated.source_ref,
        raster=crop,
        mask=isolated.mask,
        bbox=isolated.bbox,
        local_to_page=isolated.local_to_page,
        background=isolated.background,
        kind=ReferenceKind.PROXY,
        settings=EvaluationSettings(
            renderer=Producer(name="resvg", version="0.5"),
            width=crop.width,
            height=crop.height,
        ),
    )
    return store, vector, reference, config


def test_geo01_geo03_geometric_subset_keeps_quality_and_reduces_vertices(capsys):
    old_count = new_count = 0
    for name in ("ring", "irregular", "corners"):
        store, asset, reference, config = handoff(fixture(name))
        refiner = PolygonRefiner(store)
        receipt = refiner.refine_with_report(asset, reference, config)
        assert receipt.paths
        assert receipt.status == "refined"
        assert receipt.candidate_iou >= 0.995
        assert receipt.candidate_error < 0.003
        old = sum(item.original_vertices for item in receipt.paths)
        new = sum(item.candidate_vertices for item in receipt.paths)
        old_count += old
        new_count += new
        assert receipt.asset.svg.size_bytes < asset.svg.size_bytes
        print(name, old, new, receipt.candidate_iou)
        props = {item.key: item.value for item in receipt.asset.provenance}
        assert props["geometry.parent_svg_sha256"] == asset.svg.sha256
        assert props["geometry.parent_svg_key"] == asset.svg.key
        assert store.resolve(asset.svg) != store.resolve(receipt.asset.svg)
        normal: AssetRefiner = refiner
        assert canonical_json(
            normal.refine(asset, reference, config)
        ) == canonical_json(receipt.asset)
    print("aggregate", old_count, new_count, (old_count - new_count) / old_count)
    assert 1 - new_count / old_count >= 0.20, capsys.readouterr().out


def test_geo02_thin_stroke_and_detached_pixel_stay_unchanged():
    store, asset, reference, config = handoff(fixture("thin"))
    result = PolygonRefiner(store).refine_with_report(asset, reference, config)
    assert result.status == "no_accepted_paths"
    assert result.asset is asset
    assert all(decision.status == "already_compact" for decision in result.paths)


def test_geo02_pixel_hole_cannot_split_even_with_a_high_iou():
    image = Image.new("RGBA", (80, 80), "#336699")
    for point in ((31, 30), (32, 30), (30, 31), (31, 31)):
        image.putpixel(point, (0, 0, 0, 0))
    payload = BytesIO()
    image.save(payload, format="PNG")
    store, asset, reference, config = handoff(payload.getvalue())
    result = PolygonRefiner(store).refine_with_report(asset, reference, config)
    assert result.asset is asset
    assert result.paths[0].status == "raster_topology_rejected"


def test_geometry_rejects_declarations_before_xml_parsing():
    store, asset, reference, _ = handoff(fixture("ring"))
    assert reference.raster is not None
    expected = reference.raster.to_page.then(reference.local_to_page.inverse())
    data = store.resolve(asset.svg)
    assert parse_svg(data, asset.view_box, expected.coefficients) is not None
    for encoding in ("utf-8", "utf-16"):
        payload = ("<!DOCTYPE svg>\n" + data.decode()).encode(encoding)
        with pytest.raises(ValueError):
            parse_svg(payload, asset.view_box, expected.coefficients)


def test_geometry_checks_deadline_before_reading_the_next_artifact(monkeypatch):
    store, asset, reference, _ = handoff(fixture("ring"))
    reads = []

    def slow_read(ref, *, max_bytes):
        reads.append(ref)
        return store.read(ref, max_bytes=max_bytes)

    monkeypatch.setattr(refiner_module, "monotonic", lambda: 1.0 if reads else 0.0)
    proxy = type(
        "Store",
        (),
        {"read": staticmethod(slow_read), "publish": staticmethod(store.publish)},
    )()
    result = PolygonRefiner(proxy).refine_with_report(
        asset,
        reference,
        resolve_config({"limits.max_instance_seconds": 0.01}),
    )
    assert result.status == "fit_budget"
    assert result.asset is asset
    assert len(reads) == 1


def test_refinement_report_never_points_to_an_old_svg(tmp_path):
    first = tmp_path / "ring.png"
    first.write_bytes(fixture("ring"))
    second = tmp_path / "square.png"
    image = Image.new("RGBA", (70, 50))
    ImageDraw.Draw(image).rectangle((13, 12, 50, 30), fill="#acf")
    image.save(second)
    project = Path(__file__).resolve().parents[2]
    for source in (first, second):
        output = tmp_path / f"{source.stem}-diagnostic"
        subprocess.run(
            [
                sys.executable,
                "scripts/inspect_tracing.py",
                str(source),
                str(output),
                "--refine",
            ],
            cwd=project,
            check=True,
            capture_output=True,
            timeout=30,
        )
        (entry,) = json.loads((output / "tracing.json").read_text())["entries"]
        if source == first:
            assert entry["refinement"]["status"] == "refined"
            assert (output / entry["refinement"]["svg_file"]).is_file()
        else:
            assert entry["refinement"]["status"] == "no_accepted_paths"
            assert "svg_file" not in entry["refinement"]
            assert not list(output.glob("*-refined.svg"))


def test_geo02_crossing_or_reparented_hole_rejects_fit():
    original = parse_rings("M0 0L10 0L10 10L0 10Z M2 2L2 4L4 4L4 2Z")
    crossed = parse_rings("M0 0L10 0L1 9L5 1L7 10L0 10Z M2 2L2 4L4 4L4 2Z")
    relocated = parse_rings("M0 0L10 0L10 10L0 10Z M12 2L12 4L14 4L14 2Z")
    assert same_topology(original, original)
    assert not same_topology(original, crossed)
    assert not same_topology(original, relocated)
    assert len(fit_ring(original[0], 0.65)) == 4


def test_geo04_and_unaligned_background_keep_baseline_unchanged():
    store, asset, reference, config = handoff(fixture("ring"))
    refiner = PolygonRefiner(store)
    unsupported = asset.model_copy(
        update={"producer": Producer(name="native_pdf_svg", version="1")}
    )
    assert (
        refiner.refine_with_report(unsupported, reference, config).status
        == "unsupported_baseline"
    )
    mismatched = reference.model_copy(
        update={"background": BackgroundPolicy.TRANSPARENT}
    )
    result = refiner.refine_with_report(asset, mismatched, config)
    assert result.status == "unaligned_or_unsupported_reference"
    assert result.asset is asset


@pytest.mark.parametrize("text", ["M0 0C1 1 2 2 3 3Z", "M0 0L1 2", "M0 0LNaN 1L0 1Z"])
def test_geo01_unsupported_path_is_never_reinterpreted(text):
    with pytest.raises(ValueError):
        parse_rings(text)
