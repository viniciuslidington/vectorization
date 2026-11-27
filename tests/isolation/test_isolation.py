from io import BytesIO

import pymupdf
import pytest
from PIL import Image, ImageDraw, ImageOps

from logo_vectorization.core import (
    BackgroundPolicy,
    BBox,
    Bounds,
    ContentType,
    DetectionResult,
    DetectionStatus,
    ErrorCode,
    InstanceStatus,
    IsolatedLogo,
    LogoInstance,
    Producer,
    Route,
    StageError,
    canonical_json,
    instance_id,
    resolve_config,
)
from logo_vectorization.core.interfaces import LogoIsolator
from logo_vectorization.detection import BaselineDetector
from logo_vectorization.ingestion import IngestionParser, MemoryArtifactStore
from logo_vectorization.isolation import BaselineIsolator, PaintRole, read_selection


def png(image):
    target = BytesIO()
    image.save(target, format="PNG")
    return target.getvalue()


def parse(data, config=None):
    config = config or resolve_config()
    store = MemoryArtifactStore()
    source = store.add_source(data, config=config)
    (page,) = IngestionParser(store).parse_document(source, config).pages
    assert store.resolve(source.artifact) == data
    return store, page, config


def detected(page, *indices, bbox=None, ordinal=0):
    parts = [page.components[index] for index in indices]
    chosen = bbox or parts[0].bbox
    return LogoInstance(
        id=instance_id(page.id, ordinal),
        page_id=page.id,
        bbox=chosen,
        component_ids=tuple(part.id for part in parts),
        method=Producer(name="fixture", version="1"),
        status=InstanceStatus.DETECTED,
    )


def crop_image(store, result):
    assert result.crop is not None
    with Image.open(BytesIO(store.resolve(result.crop.artifact))) as image:
        return image.copy()


def test_iso01_iso02_preserves_stroke_and_detached_part_with_clamped_margin():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=200, height=100)
        page.draw_rect((5, 10, 34, 38), color=(0, 0, 0), width=8)
        page.draw_rect((1, 47, 17, 51), color=None, fill=(0, 0, 0))
        data = pdf.tobytes(no_new_id=True)
    store, page, _ = parse(data)
    config = resolve_config({"options.isolation.margin": 0.25})
    isolator: LogoIsolator = BaselineIsolator(store)
    result = isolator.isolate_logo(page, detected(page, 0, 1), config)
    assert result.route == Route.NATIVE_EXTRACTION
    assert result.bbox.root[0] == 0
    assert "margin_clipped_to_page" in result.composition_evidence
    assert result.crop is None
    assert result.bbox.root[3] >= 0.51
    assert [paint.component_id for paint in read_selection(result).paints] == [
        part.id for part in page.components
    ]
    x0, y0, x1, y1 = result.bbox.root
    transform = result.local_to_page
    assert transform.point((0, 0)) == pytest.approx((x0, y0))
    assert transform.inverse().point((x1, y1)) == pytest.approx(
        ((x1 - x0) * page.width, (y1 - y0) * page.height)
    )
    assert IsolatedLogo.model_validate_json(canonical_json(result)) == result


def test_iso01_reduces_margin_before_neighbor_and_reviews_core_overlap():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=100, height=100)
        for x in (10, 40):
            page.draw_rect((x, 10, x + 20, 30), color=None, fill=(0, 0, 0))
        data = pdf.tobytes(no_new_id=True)
    store, page, _ = parse(data)
    config = resolve_config({"options.isolation.margin": 0.8})
    isolator = BaselineIsolator(store)
    first = detected(page, 0)
    second = detected(page, 1, ordinal=1)
    results = isolator.isolate_page(
        page,
        DetectionResult(
            page_id=page.id, status=DetectionStatus.DETECTED, instances=(first, second)
        ),
        config,
    )
    assert results[0].route == Route.NATIVE_EXTRACTION
    assert results[0].bbox.root[2] <= 0.4 + 1e-12
    assert "margin_reduced_for_neighbor" in results[0].composition_evidence

    overlap = first.model_copy(update={"bbox": BBox((0.1, 0.1, 0.44, 0.3))})
    result = isolator.isolate_logo(page, overlap, config)
    assert result.route == Route.NEEDS_REVIEW
    assert result.issues[0].code == ErrorCode.DETECTION_AMBIGUOUS


def test_iso02_raster_crop_has_original_pixels_and_carries_the_preview_mask():
    image = Image.new("RGBA", (400, 200))
    ImageDraw.Draw(image).rectangle((65, 40, 151, 107), fill=(50, 71, 193, 255))
    image.putpixel((90, 70), (19, 211, 119, 255))
    config = resolve_config(
        {
            "limits.max_preview_edge_px": 80,
            "options.isolation.background": "transparent",
        }
    )
    store, page, _ = parse(png(image), config)
    found = BaselineDetector(store).detect_logos(page, config)
    assert found.status == DetectionStatus.DETECTED
    (result,) = BaselineIsolator(store).isolate_page(page, found, config)
    assert result.route == Route.RASTER_TRACING
    assert result.background == BackgroundPolicy.TRANSPARENT
    assert result.mask == found.instances[0].mask
    assert result.crop.width > page.preview.width
    expected = tuple(
        round(value)
        for value in (
            result.bbox.root[0] * 400,
            result.bbox.root[1] * 200,
            result.bbox.root[2] * 400,
            result.bbox.root[3] * 200,
        )
    )
    assert crop_image(store, result).tobytes() == image.crop(expected).tobytes()
    assert result.crop.to_page.bounds(
        Bounds((0, 0, result.crop.width, result.crop.height))
    ).root == pytest.approx(result.bbox.root)


def test_iso04_opaque_raster_background_preserved_and_removal_requires_review():
    image = Image.new("RGB", (200, 120), (245, 231, 201))
    ImageDraw.Draw(image).ellipse((55, 24, 110, 87), fill=(0, 0, 0))
    store, page, config = parse(png(image))
    (logo,) = BaselineDetector(store).detect_logos(page, config).instances
    isolator = BaselineIsolator(store)
    preserve = isolator.isolate_logo(page, logo, config)
    transparent = isolator.isolate_logo(
        page, logo, resolve_config({"options.isolation.background": "transparent"})
    )
    assert preserve.route == Route.RASTER_TRACING
    assert transparent.route == Route.NEEDS_REVIEW
    assert transparent.background == BackgroundPolicy.NEEDS_REVIEW
    assert "baked_background_requires_review" in transparent.composition_evidence
    assert transparent.crop == preserve.crop
    assert crop_image(store, preserve).getpixel((0, 0)) == (245, 231, 201)


def test_iso01_shared_raster_does_not_crop_neighbor_and_respects_exif():
    image = Image.new("RGBA", (130, 180))
    drawn = ImageDraw.Draw(image)
    drawn.rectangle((30, 18, 79, 57), fill=(0, 0, 210, 255))
    drawn.rectangle((30, 112, 79, 153), fill=(210, 0, 0, 255))
    exif = Image.Exif()
    exif[274] = 6
    target = BytesIO()
    image.save(target, format="PNG", exif=exif)
    oriented = ImageOps.exif_transpose(Image.open(BytesIO(target.getvalue())))
    config = resolve_config({"options.isolation.margin": 0.9})
    store, page, _ = parse(target.getvalue(), config)
    found = BaselineDetector(store).detect_logos(page, config)
    assert found.status == DetectionStatus.DETECTED
    first, second = BaselineIsolator(store).isolate_page(page, found, config)
    assert first.route == second.route == Route.RASTER_TRACING
    assert first.bbox.root[2] <= found.instances[1].bbox.root[0] + 1e-12
    for result, color in ((first, (210, 0, 0, 255)), (second, (0, 0, 210, 255))):
        actual = crop_image(store, result)
        assert set(actual.get_flattened_data()) <= {color, (0, 0, 0, 0)}
        x0, y0, x1, y1 = result.bbox.root
        expected = oriented.crop(
            (round(x0 * 180), round(y0 * 130), round(x1 * 180), round(y1 * 130))
        )
        assert actual.tobytes() == expected.tobytes()
    alone = BaselineIsolator(store).isolate_logo(page, found.instances[0], config)
    assert "margin_disabled_without_raster_peers" in alone.composition_evidence


def test_iso03_iso04_native_on_hybrid_page_retains_black_foreground_and_optionally_omits_backdrop():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=200, height=100)
        page.draw_rect(page.rect, color=None, fill=(0.2, 0.2, 0.2))
        page.draw_rect((25, 30, 70, 63), color=None, fill=(0, 0, 0))
        page.insert_image(
            (135, 30, 175, 70), stream=png(Image.new("RGB", (15, 15), "red"))
        )
        data = pdf.tobytes(no_new_id=True)
    store, page, config = parse(data)
    assert page.content_type == ContentType.HYBRID
    logo = detected(page, 1)
    isolator = BaselineIsolator(store)
    original = isolator.isolate_logo(page, logo, config)
    transparent = isolator.isolate_logo(
        page, logo, resolve_config({"options.isolation.background": "transparent"})
    )
    assert original.route == transparent.route == Route.NATIVE_EXTRACTION
    assert [paint.role for paint in read_selection(original).paints] == [
        PaintRole.BACKDROP,
        PaintRole.PRIMARY,
    ]
    assert [paint.role for paint in read_selection(transparent).paints] == [
        PaintRole.REMOVED_BACKDROP,
        PaintRole.PRIMARY,
    ]
    assert "shared_backdrop_omitted" in transparent.composition_evidence


def test_iso03_simple_embedded_image_routes_hybrid_or_raster_by_backdrop_policy():
    image = Image.new("RGBA", (64, 48))
    ImageDraw.Draw(image).rectangle((10, 10, 51, 37), fill=(210, 24, 70, 133))
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=200, height=120)
        page.draw_rect(page.rect, color=None, fill=(0, 0, 0))
        page.insert_image((30, 25, 126, 97), stream=png(image))
        data = pdf.tobytes(no_new_id=True)
    store, page, config = parse(data)
    logo = detected(page, 1)
    isolator = BaselineIsolator(store)
    preserve = isolator.isolate_logo(page, logo, config)
    transparent = isolator.isolate_logo(
        page, logo, resolve_config({"options.isolation.background": "transparent"})
    )
    assert preserve.route == Route.HYBRID
    assert transparent.route == Route.RASTER_TRACING
    assert crop_image(store, preserve).size == image.size
    assert crop_image(store, transparent).getpixel((22, 22)) == (210, 24, 70, 133)
    assert crop_image(store, transparent).getpixel((0, 0))[3] == 0
    assert preserve.crop == transparent.crop


def test_iso05_unsupported_composition_and_invalid_membership_are_distinct():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=120, height=100)
        page.draw_rect((30, 20, 70, 55), color=None, fill=(0, 0, 0))
        data = pdf.tobytes(no_new_id=True)
    store, page, config = parse(data)
    logo = detected(page, 0)
    isolator = BaselineIsolator(store)
    flagged = page.model_copy(
        update={"unsupported_features": ("pdf.transparency_group",)}
    )
    result = isolator.isolate_logo(flagged, logo, config)
    assert result.route == Route.NEEDS_REVIEW
    assert result.issues[0].code == ErrorCode.UNSUPPORTED_FEATURE
    invalid = logo.model_copy(update={"component_ids": ("missing",)})
    with pytest.raises(StageError) as error:
        isolator.isolate_logo(page, invalid, config)
    assert error.value.issue.code == ErrorCode.INVALID_INPUT
