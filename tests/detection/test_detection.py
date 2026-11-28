from io import BytesIO

import pymupdf
import pytest
from PIL import Image, ImageDraw
from pydantic import TypeAdapter

from logo_vectorization.core import (
    ArtifactRef,
    Bounds,
    DetectionResult,
    DetectionStatus,
    ErrorCode,
    InstanceStatus,
    Page,
    VisualComponent,
    canonical_json,
    digest_bytes,
    resolve_config,
)
from logo_vectorization.core.interfaces import LogoDetector
from logo_vectorization.detection import BaselineDetector
from logo_vectorization.ingestion import IngestionParser, MemoryArtifactStore


def inspect(data, config=None):
    config = config or resolve_config()
    artifacts = MemoryArtifactStore()
    source = artifacts.add_source(data, config=config)
    document = IngestionParser(artifacts).parse_document(source, config)
    detector: LogoDetector = BaselineDetector(artifacts)
    results = tuple(detector.detect_logos(page, config) for page in document.pages)
    for result in results:
        assert DetectionResult.model_validate_json(canonical_json(result)) == result
    assert artifacts.resolve(source.artifact) == data
    return document, results, artifacts


def png(image):
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_det01_det02_four_vector_marks_with_shared_dark_backdrop_and_detached_lines():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=900, height=220)
        page.draw_rect(page.rect, color=None, fill=(0.15, 0.1, 0.2))
        for index in reversed(range(4)):
            center = 130 + 213 * index
            color = (0, 0, 0) if index == 3 else (1, 0.7, 0.2)
            page.draw_circle((center, 96), 30, color=color, width=9)
            page.draw_rect((center - 39, 153, center + 39, 160), color=None, fill=color)
        data = pdf.tobytes(no_new_id=True)
    document, (result,), artifacts = inspect(data)
    page = document.pages[0]
    assert result.status == DetectionStatus.DETECTED
    assert len(result.instances) == 4
    assert {len(logo.component_ids) for logo in result.instances} == {2}
    for index, logo in enumerate(result.instances):
        assert logo.id == f"{page.id}:logo:{index}"
        center = 130 + 213 * index
        assert logo.bbox.root == pytest.approx(
            ((center - 39) / 900, 61.5 / 220, (center + 39) / 900, 160 / 220)
        )
        assert logo.shared_dependency_ids == (page.components[0].id,)
        assert logo.score is None
    assert page.components[1].bbox.root[2] - page.components[1].bbox.root[
        0
    ] == pytest.approx(69 / 900)
    assert canonical_json(
        BaselineDetector(artifacts).detect_logos(page, resolve_config())
    ) == canonical_json(result)


def test_det02_page_sized_filled_and_stroked_rectangle_is_shared():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=450, height=150)
        page.draw_rect(page.rect, color=(0.1, 0.1, 0.1), fill=(0, 0, 0), width=0.5)
        for x in (40, 175, 310):
            page.draw_rect((x, 50, x + 55, 106), color=None, fill=(1, 1, 1))
        data = pdf.tobytes(no_new_id=True)
    document, (result,), _ = inspect(data)
    assert result.status == DetectionStatus.DETECTED
    assert len(result.instances) == 3
    assert result.instances[0].shared_dependency_ids == (
        document.pages[0].components[0].id,
    )


def test_det02_wide_gutters_bound_dense_aligned_vector_marks():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=760, height=170)
        for base_x in (40, 269, 510):
            for offset in range(9):
                x = base_x + 10 * offset
                y = 35 + 5 * (offset % 3)
                page.draw_rect((x, y, x + 24, y + 47), color=None, fill=(0, 0, 0))
            page.draw_rect(
                (base_x + 12, 91, base_x + 87, 96), color=None, fill=(0, 0, 0)
            )
        data = pdf.tobytes(no_new_id=True)
    _, (result,), _ = inspect(data)
    assert result.status == DetectionStatus.DETECTED
    assert [len(logo.component_ids) for logo in result.instances] == [10, 10, 10]


@pytest.mark.parametrize("scale", [1, 2])
def test_det03_grid_and_vertical_marks_use_display_order(scale):
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=320 * scale, height=300 * scale)
        centers = ((48, 45), (155, 45), (267, 45), (50, 155), (153, 155), (269, 155))
        for x, y in reversed(centers):
            page.draw_rect(
                tuple(value * scale for value in (x - 20, y - 16, x + 20, y + 16)),
                color=None,
                fill=(0, 0, 0),
            )
        page = pdf.new_page(width=100, height=200)
        for y in (160, 100, 40):
            page.draw_rect((30, y - 12, 70, y + 12), color=None, fill=(0.1, 0.2, 0.7))
        data = pdf.tobytes(no_new_id=True)
    _, (grid, column), _ = inspect(data)
    assert grid.status == column.status == DetectionStatus.DETECTED
    assert len(grid.instances) == len(centers)
    for logo, (x, y) in zip(grid.instances, centers, strict=True):
        assert logo.bbox.root == pytest.approx(
            ((x - 20) / 320, (y - 16) / 300, (x + 20) / 320, (y + 16) / 300)
        )
    assert [round(logo.bbox.root[1] * 200) for logo in column.instances] == [
        28,
        88,
        148,
    ]


def test_det02_wordmark_parts_and_tagline_are_grouped():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=400, height=220)
        for x in (80, 94, 108, 122):
            page.draw_rect((x, 60, x + 9, 91), color=None, fill=(0, 0, 0))
        page.draw_rect((79, 101, 132, 107), color=None, fill=(0, 0, 0))
        page.draw_rect((241, 59, 280, 89), color=None, fill=(0, 0, 0))
        data = pdf.tobytes(no_new_id=True)
    _, (result,), _ = inspect(data)
    assert result.status == DetectionStatus.DETECTED
    assert [len(logo.component_ids) for logo in result.instances] == [5, 1]


@pytest.mark.parametrize("second_x", [73, 102])
def test_det04_overlap_or_competing_spacing_retains_candidates(second_x):
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=210, height=150)
        for start in (40, second_x):
            page.draw_rect((start, 40, start + 52, 100), color=None, fill=(0, 0, 0))
        data = pdf.tobytes(no_new_id=True)
    document, (result,), _ = inspect(data)
    assert result.status == DetectionStatus.NEEDS_REVIEW
    assert result.issues[0].code == ErrorCode.DETECTION_AMBIGUOUS
    assert all(logo.status == InstanceStatus.NEEDS_REVIEW for logo in result.instances)
    assert [key for logo in result.instances for key in logo.component_ids] == [
        component.id for component in document.pages[0].components
    ]


@pytest.mark.parametrize("background", [(0, 0, 0, 0), (20, 25, 31, 255)])
def test_det01_det02_raster_uses_masks_and_retains_holes(background):
    image = Image.new("RGBA", (400, 160), background)
    draw = ImageDraw.Draw(image)
    for x in (35, 166, 297):
        draw.ellipse((x, 27, x + 57, 85), outline=(240, 180, 25, 255), width=7)
        draw.rectangle((x, 103, x + 57, 107), fill=(240, 180, 25, 255))
    document, (result,), artifacts = inspect(png(image))
    shared_source = document.pages[0].components[0].id
    assert result.status == DetectionStatus.DETECTED
    assert len(result.instances) == 3
    for x, logo in zip((35, 166, 297), result.instances, strict=True):
        assert logo.bbox.root == pytest.approx(
            (x / 400, 27 / 160, (x + 58) / 400, 108 / 160)
        )
        assert logo.component_ids == ()
        assert logo.shared_dependency_ids == (shared_source,)
        assert logo.mask
        assert logo.mask.to_page.bounds(
            Bounds((0, 0, logo.mask.width, logo.mask.height))
        ).root == pytest.approx(logo.bbox.root)
        with Image.open(BytesIO(artifacts.resolve(logo.mask.artifact))) as mask:
            assert mask.getpixel((29, 29)) == 0
            assert mask.getpixel((29, 0)) != 0
            assert mask.getpixel((29, 67)) == 0
            assert mask.getpixel((29, 78)) != 0
    assert result.instances[0].mask.artifact == result.instances[1].mask.artifact


def test_det02_single_raster_retains_original_primary_component():
    image = Image.new("RGBA", (160, 100), (0, 0, 0, 0))
    ImageDraw.Draw(image).rectangle((40, 20, 80, 60), fill=(0, 0, 0, 255))
    document, (result,), _ = inspect(png(image))
    assert result.status == DetectionStatus.DETECTED
    assert result.instances[0].component_ids == (document.pages[0].components[0].id,)


@pytest.mark.parametrize("variation", ["closed", "gap", "outside", "short_edge_line"])
def test_det02_raster_frame_groups_inner_art_and_excludes_image_edge(variation):
    image = Image.new("RGB", (300, 400), "white")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((10, 12, 289, 387), radius=22, outline="black", width=7)
    draw.ellipse((50, 55, 245, 250), outline="red", width=14)
    draw.rectangle((50, 283, 112, 312), fill="black")
    draw.rectangle((157, 325, 247, 348), fill="black")
    if variation == "short_edge_line":
        draw.line((5, 0, 294, 0), fill="black")
    else:
        draw.line((0, 0, 299, 0), fill="black")
    if variation == "gap":
        draw.rectangle((24, 12, 40, 23), fill="white")
    elif variation == "outside":
        draw.rectangle((35, 391, 97, 397), fill="black")

    _, (result,), store = inspect(png(image))
    if variation != "closed":
        assert all(
            logo.method.name != "preview_raster_frame" for logo in result.instances
        )
        return

    assert result.status == DetectionStatus.DETECTED
    (logo,) = result.instances
    assert logo.method.name == "preview_raster_frame"
    assert logo.bbox.root == pytest.approx((10 / 300, 12 / 400, 290 / 300, 388 / 400))
    assert logo.mask is not None
    with Image.open(BytesIO(store.resolve(logo.mask.artifact))) as mask:
        assert mask.size == (280, 376)
        assert mask.getpixel((60, 1)) != 0
        assert mask.getpixel((50, 275)) != 0
        assert mask.getpixel((140, 140)) == 0


def test_det01_blank_pdf_and_uniform_raster_are_empty():
    with pymupdf.open() as pdf:
        pdf.new_page()
        data = pdf.tobytes(no_new_id=True)
    for input_ in (data, png(Image.new("RGBA", (50, 30), (240, 230, 220, 255)))):
        _, (result,), _ = inspect(input_)
        assert result.status == DetectionStatus.EMPTY
        assert result.instances == ()


def test_det04_textured_border_and_unsupported_page_are_distinct_from_empty():
    image = Image.new("RGB", (80, 50))
    ImageDraw.Draw(image).rectangle((40, 0, 79, 49), fill=(255, 255, 255))
    document, (result,), _ = inspect(png(image))
    assert result.status == DetectionStatus.NEEDS_REVIEW
    assert result.instances[0].mask is None
    page = document.pages[0]
    unavailable = BaselineDetector().detect_logos(page, resolve_config())
    assert unavailable.status == DetectionStatus.UNSUPPORTED
    assert unavailable.issues[0].code == ErrorCode.UNSUPPORTED_FEATURE


def test_det04_resource_exhaustion_is_reported_as_failed():
    image = Image.new("RGBA", (100, 80), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rectangle((5, 10, 25, 35), fill=(255, 0, 5, 255))
    draw.rectangle((65, 10, 85, 35), fill=(255, 0, 5, 255))
    _, (result,), _ = inspect(
        png(image), resolve_config({"options.detection.max_atoms": 1})
    )
    assert result.status == DetectionStatus.FAILED
    assert result.issues[0].code == ErrorCode.LIMIT_EXCEEDED


def test_det03_external_component_inventory_has_same_result():
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.draw_rect((10, 10, 40, 50), color=None, fill=(0, 0, 0))
        data = pdf.tobytes(no_new_id=True)
    document, (expected,), artifacts = inspect(data)
    page = document.pages[0]
    content = TypeAdapter(tuple[VisualComponent, ...]).dump_json(page.components)
    ref = ArtifactRef(
        key="fixture/inventory.json",
        content_type="application/json",
        sha256=digest_bytes(content),
        size_bytes=len(content),
    )
    artifacts.publish({ref: content})
    reference_page = Page.model_validate(
        page.model_dump(exclude={"components", "inventory_ref"})
        | {"inventory_ref": ref}
    )
    detector = BaselineDetector(artifacts)
    assert (
        detector.detect_logos(
            reference_page, resolve_config({"limits.max_input_bytes": 1})
        )
        == expected
    )
    limited = detector.detect_logos(
        reference_page,
        resolve_config(
            {"limits.max_decompressed_bytes_per_document": len(content) - 1}
        ),
    )
    assert limited.status == DetectionStatus.FAILED
    assert limited.issues[0].code == ErrorCode.LIMIT_EXCEEDED


def test_det04_large_image_with_native_marks_is_reviewed_as_composition():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=200, height=100)
        page.insert_image(page.rect, stream=png(Image.new("RGB", (20, 10), "white")))
        for x in (30, 120):
            page.draw_rect((x, 30, x + 30, 55), color=None, fill=(0, 0, 0))
        data = pdf.tobytes(no_new_id=True)
    document, (result,), _ = inspect(data)
    assert result.status == DetectionStatus.NEEDS_REVIEW
    assert sum(len(logo.component_ids) for logo in result.instances) == len(
        document.pages[0].components
    )


def test_ing03_smooth_stroke_bounds_preserve_anisotropic_width_and_rotation():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=300, height=200)
        center = pymupdf.Point(100, 95)
        page.draw_circle(
            center, 25, color=(0, 0, 0), width=8, morph=(center, pymupdf.Matrix(2, 0.5))
        )
        page.set_rotation(90)
        data = pdf.tobytes(no_new_id=True)
    document, (result,), _ = inspect(data)
    (component,) = document.pages[0].components
    assert component.native_bbox.root == pytest.approx((42, 90.5, 158, 119.5))
    assert component.bbox.root == pytest.approx(
        (90.5 / 200, 42 / 300, 119.5 / 200, 158 / 300)
    )
    assert result.instances[0].bbox == component.bbox
