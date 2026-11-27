from io import BytesIO

import pymupdf
import pytest
from PIL import Image

from logo_vectorization.core import (
    ComponentKind,
    ContentType,
    Document,
    ErrorCode,
    SourceFormat,
    SourceInput,
    StageError,
    Support,
    canonical_json,
    resolve_config,
)
from logo_vectorization.core.interfaces import DocumentParser
from logo_vectorization.ingestion import IngestionParser, MemoryArtifactStore


def encode_image(image, format_="PNG", **kwargs):
    buffer = BytesIO()
    image.save(buffer, format=format_, **kwargs)
    return buffer.getvalue()


def inspect(data, **overrides):
    config = resolve_config(overrides)
    store = MemoryArtifactStore()
    source = store.add_source(data, config=config)
    parser: DocumentParser = IngestionParser(store)
    document = parser.parse_document(source, config)
    assert store.resolve(document.source_ref) == data
    assert Document.model_validate_json(canonical_json(document)) == document
    return document, store


def preview(page, store):
    assert page.preview is not None
    assert page.preview.to_page.point((0, 0)) == (0, 0)
    assert page.preview.to_page.point(
        (page.preview.width, page.preview.height)
    ) == pytest.approx((1, 1))
    image = Image.open(BytesIO(store.resolve(page.preview.artifact)))
    assert image.size == (page.preview.width, page.preview.height)
    return image


def test_ing02_pdf_visible_inventory_and_ing04_background():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=240, height=120)
        page.draw_rect(page.rect, color=None, fill=(0, 0, 0))
        page.draw_rect((30, 20, 80, 50), fill=(1, 1, 1), color=(1, 0, 0), width=2)
        page.insert_text((100, 50), "PUBLIC FIXTURE", fontname="helv")
        page.insert_text((100, 80), "INVISIBLE", render_mode=3)
        page.draw_rect((180, 60, 220, 80), color=None, fill=(1, 0, 0), fill_opacity=0)
        raster = encode_image(Image.new("RGB", (8, 8), "blue"))
        page.insert_image((190, 15, 220, 45), stream=raster)
        data = pdf.tobytes()
    document, store = inspect(data, **{"limits.max_preview_edge_px": 128})
    page = document.pages[0]
    assert document.source_format == SourceFormat.PDF
    assert page.content_type == ContentType.HYBRID
    assert [component.kind for component in page.components] == [
        ComponentKind.PATH,
        ComponentKind.PATH,
        ComponentKind.TEXT,
        ComponentKind.IMAGE,
    ]
    assert [component.paint_order for component in page.components] == sorted(
        component.paint_order for component in page.components
    )
    for component in page.components:
        assert component.source_ref.artifact == document.source_ref
        assert component.source_ref.object_key == f"paint:{component.paint_order}"
    stroke = {item.key: item.value for item in page.components[1].metadata}
    assert stroke["pdf.stroke_order"] == page.components[1].paint_order + 1
    assert stroke["pdf.width"] == 2
    assert page.components[1].native_bbox.root == pytest.approx((29, 69, 81, 101))
    assert page.components[2].support == Support.UNKNOWN
    assert "PUBLIC FIXTURE" not in canonical_json(document).decode()
    assert page.backgrounds[0].coverage == 1
    assert page.backgrounds[0].srgb == (0, 0, 0)
    assert page.backgrounds[0].paint_order == 0
    image = preview(page, store)
    assert image.size == (128, 64)
    assert image.getpixel((0, 0)) == (0, 0, 0, 255)


def test_ing02_pdf_ignores_unused_image_resources_and_keeps_page_order():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=100, height=100)
        page.insert_image(
            (10, 10, 40, 40), stream=encode_image(Image.new("RGB", (4, 4)))
        )
        pdf.update_stream(page.get_contents()[0], b"")
        assert page.get_images()
        page.draw_rect((20, 20, 30, 30), color=None, fill=(1, 0, 0))
        pdf.new_page(width=100, height=100)
        image_only = pdf.new_page(width=100, height=100)
        image_only.insert_image(
            (10, 10, 40, 40), stream=encode_image(Image.new("RGB", (4, 4)))
        )
        data = pdf.tobytes()
    document, store = inspect(data)
    assert [page.content_type for page in document.pages] == [
        ContentType.VECTOR,
        ContentType.EMPTY,
        ContentType.RASTER,
    ]
    assert [page.index for page in document.pages] == [0, 1, 2]
    assert not document.pages[1].components
    assert preview(document.pages[1], store).getbbox() is None


@pytest.mark.parametrize(
    ("rotation", "expected"),
    [
        (0, (0.125, 20 / 110, 0.4375, 50 / 110)),
        (90, (60 / 110, 0.125, 90 / 110, 0.4375)),
        (180, (0.5625, 60 / 110, 0.875, 90 / 110)),
        (270, (20 / 110, 0.5625, 50 / 110, 0.875)),
    ],
)
def test_ing03_pdf_crop_rotation_and_native_coordinates(rotation, expected):
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=220, height=160)
        page.draw_rect((40, 50, 90, 80), color=None, fill=(0, 0, 0))
        page.set_cropbox(pymupdf.Rect(20, 30, 180, 140))
        page.set_rotation(rotation)
        data = pdf.tobytes()
    document, store = inspect(data, **{"limits.max_preview_edge_px": 100})
    page = document.pages[0]
    assert page.native_bounds.root == (20, 20, 180, 130)
    assert page.rotation == rotation
    component = page.components[0]
    assert component.native_bbox.root == pytest.approx((40, 80, 90, 110))
    assert component.bbox.root == pytest.approx(expected)
    assert page.native_to_page.bounds(component.native_bbox).root == pytest.approx(
        expected
    )
    assert max(preview(page, store).size) == 100


def test_ing03_large_physical_pdf_uses_bounded_preview():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=17_007.873, height=4_251.968)
        page.draw_rect((100, 200, 300, 400), fill=(0, 0, 0))
        data = pdf.tobytes()
    document, store = inspect(
        data,
        **{
            "limits.max_preview_edge_px": 300,
            "limits.max_decoded_pixels_per_page": 5000,
        },
    )
    page = document.pages[0]
    assert page.width == pytest.approx(17_007.873)
    assert page.height == pytest.approx(4_251.968)
    assert preview(page, store).width * page.preview.height <= 5000
    assert page.content_type == ContentType.VECTOR


def test_ing02_shading_is_flagged_as_unsupported():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=100, height=100)
        page.draw_rect(page.rect, fill=(0, 0, 0))
        pdf.xref_set_key(
            page.xref,
            "Resources",
            """<< /Shading << /Sh0 <<
            /ShadingType 2 /ColorSpace /DeviceRGB /Coords [0 0 100 100]
            /Function << /FunctionType 2 /Domain [0 1] /C0 [0 0 0] /C1 [1 0 0] /N 1 >>
            /Extend [true true] >> >> >>""",
        )
        pdf.update_stream(page.get_contents()[0], b"/Sh0 sh")
        data = pdf.tobytes()
    document, store = inspect(data)
    page = document.pages[0]
    assert "pdf.shading" in page.unsupported_features
    assert page.content_type == ContentType.UNSUPPORTED
    assert preview(page, store).getbbox() is not None


def test_ing02_unresolved_nonpath_clip_does_not_confirm_an_image_page():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=100, height=100)
        image = encode_image(Image.new("RGB", (4, 4), "red"))
        page.insert_image((40, 40, 70, 70), stream=image)
        xref = page.get_contents()[0]
        pdf.update_stream(xref, b"q 0 0 5 5 re W n\n" + pdf.xref_stream(xref) + b"\nQ")
        data = pdf.tobytes()
    document, store = inspect(data)
    page = document.pages[0]
    assert page.content_type == ContentType.UNSUPPORTED
    assert "pdf.nonpath_clip_unresolved" in page.unsupported_features
    assert page.components[0].support == Support.UNKNOWN
    assert preview(page, store).getbbox() is None


@pytest.mark.parametrize(
    ("kind", "format_"),
    [
        (SourceFormat.PNG, "PNG"),
        (SourceFormat.JPEG, "JPEG"),
        (SourceFormat.WEBP, "WEBP"),
    ],
)
def test_ing01_raster_formats_ignore_extension(tmp_path, kind, format_):
    body = encode_image(Image.new("RGB", (30, 20), "#abcdef"), format_)
    path = tmp_path / "different.pdf"
    path.write_bytes(body)
    config = resolve_config()
    store = MemoryArtifactStore()
    document = IngestionParser(store).parse_document(
        store.add_file(path, config=config), config
    )
    page = document.pages[0]
    assert document.source_format == kind
    assert page.content_type == ContentType.RASTER
    assert [component.kind for component in page.components] == [ComponentKind.IMAGE]
    assert page.backgrounds[0].coverage == 1
    assert preview(page, store).size == (30, 20)
    assert str(path) not in canonical_json(document).decode()


def test_ing01_exif_alpha_color_metadata_and_source_immutability():
    original = Image.new("RGBA", (6, 4), (0, 0, 0, 0))
    original.putpixel((0, 0), (240, 10, 40, 128))
    exif = Image.Exif()
    exif[274] = 6
    data = encode_image(original, exif=exif, icc_profile=b"fixture ICC bytes")
    document, store = inspect(data)
    page = document.pages[0]
    assert page.native_bounds.root == (0, 0, 6, 4)
    assert (page.width, page.height) == (4, 6)
    assert page.native_to_page.point((0, 0)) == (1, 0)
    assert page.components[0].bbox.root == pytest.approx((0.75, 0, 1, 1 / 6))
    metadata = {item.key: item.value for item in page.metadata}
    assert metadata["raster.has_alpha"] is True
    assert metadata["raster.exif_orientation"] == 6
    assert len(metadata["raster.icc_sha256"]) == 64
    image = preview(page, store)
    assert image.getpixel((3, 0)) == (240, 10, 40, 128)
    assert image.getpixel((0, 0)) == (0, 0, 0, 0)
    assert not image.getexif()
    assert "icc_profile" not in image.info


def test_ing04_uniform_raster_border_is_evidence_without_mutating_preview():
    original = Image.new("RGBA", (20, 20), (0, 0, 0, 255))
    original.paste((255, 0, 0, 255), (5, 5, 15, 15))
    document, store = inspect(encode_image(original))
    page = document.pages[0]
    assert page.backgrounds[0].coverage == 0.75
    assert preview(page, store).getpixel((0, 0)) == (0, 0, 0, 255)


def test_ing02_fully_transparent_raster_is_visually_empty():
    document, store = inspect(
        encode_image(Image.new("RGBA", (20, 10), (100, 50, 5, 0)))
    )
    page = document.pages[0]
    assert page.content_type == ContentType.EMPTY
    assert not page.components and not page.backgrounds
    assert preview(page, store).getbbox() is None


def test_ing01_declared_format_mismatch_has_typed_error():
    data = encode_image(Image.new("RGB", (10, 10)))
    config = resolve_config()
    store = MemoryArtifactStore()
    source = store.add_source(data, config=config)
    mismatched = SourceInput(artifact=source.artifact, declared_format=SourceFormat.PDF)
    with pytest.raises(StageError) as error:
        IngestionParser(store).parse_document(mismatched, config)
    assert error.value.issue.code == ErrorCode.INVALID_INPUT
