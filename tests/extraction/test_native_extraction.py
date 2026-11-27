from io import BytesIO
from xml.etree import ElementTree as ET

import pymupdf
import pytest
import resvg_py
from PIL import Image

from logo_vectorization.core import (
    BBox,
    ContentType,
    ErrorCode,
    InstanceStatus,
    LogoInstance,
    Producer,
    Route,
    StageError,
    Strategy,
    digest_bytes,
    instance_id,
    resolve_config,
)
from logo_vectorization.core.interfaces import VectorExtractor
from logo_vectorization.extraction import NativePdfExtractor
from logo_vectorization.extraction._protocol import NativeError
from logo_vectorization.extraction._svg import SVG, finish_svg
from logo_vectorization.ingestion import IngestionParser, MemoryArtifactStore
from logo_vectorization.isolation import BaselineIsolator

NS = {"s": SVG}


def pdf_bytes(pdf):
    return pdf.tobytes(no_new_id=True)


def handoff(data, indices, config=None):
    config = config or resolve_config({"options.isolation.margin": 0.12})
    store = MemoryArtifactStore()
    source = store.add_source(data, config=config)
    (page,) = IngestionParser(store).parse_document(source, config).pages
    parts = tuple(page.components[index] for index in indices)
    assert parts
    bounds = [part.bbox.root for part in parts]
    logo = LogoInstance(
        id=instance_id(page.id, 0),
        page_id=page.id,
        bbox=BBox(
            (
                min(b[0] for b in bounds),
                min(b[1] for b in bounds),
                max(b[2] for b in bounds),
                max(b[3] for b in bounds),
            )
        ),
        component_ids=tuple(part.id for part in parts),
        method=Producer(name="fixture", version="1"),
        status=InstanceStatus.DETECTED,
    )
    isolated = BaselineIsolator(store).isolate_logo(page, logo, config)
    assert store.resolve(source.artifact) == data
    return store, isolated, config


def render_svg(svg, width, height):
    root = ET.fromstring(svg)
    root.set("width", str(width))
    root.set("height", str(height))
    root.set("preserveAspectRatio", "none")
    png = resvg_py.svg_to_bytes(
        svg_string=ET.tostring(root, encoding="unicode"), skip_system_fonts=True
    )
    return Image.open(BytesIO(png)).convert("RGBA")


def render_reference(data, bbox, width, height):
    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        page = pdf[0]
        x0, y0, x1, y1 = bbox.root
        clip = pymupdf.Rect(
            x0 * page.rect.width,
            y0 * page.rect.height,
            x1 * page.rect.width,
            y1 * page.rect.height,
        )
        sx, sy = width / clip.width, height / clip.height
        matrix = pymupdf.Matrix(sx, 0, 0, sy, -clip.x0 * sx, -clip.y0 * sy)
        pixmap = page.get_pixmap(matrix=matrix, clip=clip, alpha=True, annots=False)
        rendered = Image.open(BytesIO(pixmap.tobytes("png"))).convert("RGBA")
        return rendered.crop(
            (-pixmap.x, -pixmap.y, width - pixmap.x, height - pixmap.y)
        )


def alpha_iou(reference, candidate):
    pairs = tuple(
        zip(
            reference.getchannel("A").get_flattened_data(),
            candidate.getchannel("A").get_flattened_data(),
            strict=True,
        )
    )
    intersection = sum(r >= 128 and c >= 128 for r, c in pairs)
    union = sum(r >= 128 or c >= 128 for r, c in pairs)
    return intersection / union


def test_vec01_vec03_select_paths_preserve_opacity_dashes_and_exclude_neighbor():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=240, height=120)
        page.draw_rect((12, 16, 75, 55), color=None, fill=(1, 0.2, 0.1))
        page.draw_bezier(
            (24, 42),
            (34, 101),
            (64, 65),
            (81, 41),
            color=(0, 0.05, 1),
            width=4,
            dashes="[6 3] 1",
            lineCap=1,
            lineJoin=1,
            stroke_opacity=0.6,
        )
        page.draw_rect((149, 25, 220, 80), color=None, fill=(0, 1, 0))
        data = pdf_bytes(pdf)
    store, logo, config = handoff(data, (0, 1))
    assert logo.route == Route.NATIVE_EXTRACTION
    extractor: VectorExtractor = NativePdfExtractor(store)
    asset = extractor.extract_vector(logo, config)
    assert asset.strategy == Strategy.NATIVE_EXTRACTION
    assert len(asset.source_component_ids) == 2
    assert asset == extractor.extract_vector(logo, config)
    svg = store.resolve(asset.svg)
    root = ET.fromstring(svg)
    assert (
        root.get("viewBox") == f"0 0 {asset.view_box.root[2]} {asset.view_box.root[3]}"
    )
    paths = root.findall(".//s:path", NS)
    assert len(paths) == 2
    assert "C" in paths[1].get("d")
    assert paths[1].get("stroke-linecap") == "round"
    assert paths[1].get("stroke-linejoin") == "round"
    assert float(paths[1].get("stroke-opacity")) == pytest.approx(0.6)
    assert paths[1].get("stroke-dasharray")
    assert root.findall(".//s:image", NS) == []
    assert b"#00ff00" not in svg


def test_vec01_vec05_evenodd_clip_and_rotation_match_independent_renderer():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=220, height=160)
        page.draw_rect((20, 20, 150, 115), fill=(0, 0, 0))
        reference = page.get_contents()[0]
        pdf.update_stream(
            reference,
            b"q 20 25 140 100 re W n 1 0 0 rg 10 15 145 125 re 65 60 35 37 re f* Q",
        )
        page.set_rotation(90)
        data = pdf_bytes(pdf)
    store, logo, config = handoff(data, (0,))
    asset = NativePdfExtractor(store).extract_vector(logo, config)
    svg = store.resolve(asset.svg)
    root = ET.fromstring(svg)
    assert any(e.get("fill-rule") == "evenodd" for e in root.findall(".//s:path", NS))
    assert len(root.findall(".//s:clipPath", NS)) >= 2
    width, height = 480, round(480 * asset.view_box.root[3] / asset.view_box.root[2])
    raw = render_reference(data, logo.bbox, width, height)
    actual = render_svg(svg, width, height)
    assert alpha_iou(raw, actual) >= 0.99
    for point in ((80, 110), (260, 120), (280, 350)):
        assert raw.getpixel(point) == actual.getpixel(point)


def test_vec02_rejects_font_substitution_and_allows_explicit_embedded_font():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=160, height=100)
        font = pymupdf.Font("helv")
        xref = page.insert_font(fontname="fixture_embedded", fontbuffer=font.buffer)
        page.insert_text((20, 55), "O", fontname="fixture_embedded", fontsize=42)
        digest = digest_bytes(pdf.extract_font(xref)[3])
        data = pdf_bytes(pdf)
    store, logo, _ = handoff(data, (0,))
    extractor = NativePdfExtractor(store)
    with pytest.raises(StageError) as raised:
        extractor.extract_vector(logo, resolve_config())
    assert raised.value.issue.code == ErrorCode.UNSUPPORTED_FEATURE
    asset = extractor.extract_vector(
        logo, resolve_config({"options.extraction.authorized_font_sha256": digest})
    )
    svg = store.resolve(asset.svg)
    root = ET.fromstring(svg)
    assert root.findall(".//s:defs/s:path", NS) or root.findall(
        ".//s:defs/s:symbol/s:path", NS
    )
    assert root.findall(".//s:use", NS)
    assert not root.findall(".//s:text", NS)
    width, height = 250, 300
    assert (
        alpha_iou(
            render_reference(data, logo.bbox, width, height),
            render_svg(svg, width, height),
        )
        >= 0.99
    )


def test_vec01_nested_form_and_anisotropic_stroke_preserve_transform():
    with pymupdf.open() as overlay, pymupdf.open() as pdf:
        original = overlay.new_page(width=70, height=60)
        center = pymupdf.Point(34, 29)
        original.draw_circle(
            center,
            14,
            color=(1, 0, 0),
            width=4.5,
            morph=(center, pymupdf.Matrix(1.6, 0.6)),
        )
        page = pdf.new_page(width=180, height=130)
        page.show_pdf_page(pymupdf.Rect(60, 30, 139, 98), overlay, 0)
        data = pdf_bytes(pdf)
    store, logo, config = handoff(data, (0,))
    assert logo.route == Route.NATIVE_EXTRACTION
    asset = NativePdfExtractor(store).extract_vector(logo, config)
    svg = store.resolve(asset.svg)
    assert b"stroke-width" in svg and b"matrix(" in svg
    width, height = 720, round(720 * asset.view_box.root[3] / asset.view_box.root[2])
    assert (
        alpha_iou(
            render_reference(data, logo.bbox, width, height),
            render_svg(svg, width, height),
        )
        >= 0.99
    )


def test_vec03_preserve_and_omit_separate_backdrop_without_raster_fallback():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=240, height=130)
        page.draw_rect(page.rect, fill=(0, 0, 0), color=None)
        page.draw_rect((60, 32, 122, 90), fill=(1, 1, 0), color=None)
        data = pdf_bytes(pdf)
    for background, corner in (
        ("preserve", (0, 0, 0, 255)),
        ("transparent", (0, 0, 0, 0)),
    ):
        config = resolve_config({"options.isolation.background": background})
        store, logo, _ = handoff(data, (1,), config)
        asset = NativePdfExtractor(store).extract_vector(logo, config)
        image = render_svg(store.resolve(asset.svg), 260, 245)
        assert image.getpixel((0, 0)) == corner
        assert image.getpixel((120, 110)) == (255, 255, 0, 255)
        assert len(asset.source_component_ids) == (2 if background == "preserve" else 1)


def test_vec04_selected_shading_is_refused_even_when_routed_as_native():
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=100, height=100)
        page.draw_rect(page.rect, fill=(0, 0, 0))
        pdf.xref_set_key(
            page.xref,
            "Resources",
            """<< /Shading << /Sh0 <<
            /ShadingType 2 /ColorSpace /DeviceRGB /Coords [0 0 100 100] /BBox [0 0 100 100]
            /Function << /FunctionType 2 /Domain [0 1] /C0 [0 0 0] /C1 [1 0 0] /N 1 >>
            /Extend [true true] >> >> >>""",
        )
        pdf.update_stream(page.get_contents()[0], b"/Sh0 sh")
        data = pdf_bytes(pdf)
    store, logo, config = handoff(data, (0,))
    assert logo.route == Route.NEEDS_REVIEW
    forged_native = logo.model_copy(
        update={"route": Route.NATIVE_EXTRACTION, "local_type": ContentType.VECTOR}
    )
    with pytest.raises(StageError) as raised:
        NativePdfExtractor(store).extract_vector(forged_native, config)
    assert raised.value.issue.code == ErrorCode.UNSUPPORTED_FEATURE


@pytest.mark.parametrize(
    "unsafe",
    [
        b"<script>alert(1)</script>",
        b'<image href="https://example.invalid/a"/>',
        b'<g clip-path="url(https://example.invalid/a)"><path d="M0 0L1 1"/></g>',
        b'<use href="https://example.invalid/a"/>',
        b'<path d="M0 0L1 1" style="fill: url(https://example.invalid/a)"/>',
    ],
)
def test_sec02_output_subset_rejects_active_content_raster_and_external_resources(
    unsafe,
):
    with pytest.raises(NativeError) as error:
        finish_svg(
            b'<svg xmlns="http://www.w3.org/2000/svg">' + unsafe + b"</svg>",
            10,
            10,
            1024,
        )
    assert error.value.code == ErrorCode.UNSUPPORTED_FEATURE


def test_qa02_qa03_native_asset_passes_m07_against_independent_pdf_raster():
    from logo_vectorization.core import (
        ArtifactRef,
        Bounds,
        EvaluationReference,
        EvaluationSettings,
        Frame,
        RasterRef,
        ReferenceKind,
    )
    from logo_vectorization.core.coordinates import local_to_page
    from logo_vectorization.core.outcomes import QualityStatus
    from logo_vectorization.evaluation import RENDERER, RasterQualityEvaluator

    with pymupdf.open() as pdf:
        page = pdf.new_page(width=100, height=100)
        page.draw_rect((20, 20, 80, 80), color=None, fill=(0.1, 0.25, 0.6))
        data = pdf_bytes(pdf)
    config = resolve_config({"options.isolation.margin": 0.125})
    store, logo, config = handoff(data, (0,), config)
    asset = NativePdfExtractor(store).extract_vector(logo, config)
    width = height = 150
    png = BytesIO()
    render_reference(data, logo.bbox, width, height).save(png, format="PNG")
    raw = png.getvalue()
    artifact = ArtifactRef(
        key="reference.png",
        content_type="image/png",
        sha256=digest_bytes(raw),
        size_bytes=len(raw),
    )
    store.publish({artifact: raw})
    reference = EvaluationReference(
        logo_id=logo.logo_id,
        bbox=logo.bbox,
        background=logo.background,
        local_to_page=logo.local_to_page,
        kind=ReferenceKind.PROXY,
        raster=RasterRef(
            artifact=artifact,
            width=width,
            height=height,
            to_page=local_to_page(
                Frame.CROP_PIXELS, Bounds((0, 0, width, height)), logo.bbox
            ),
        ),
        settings=EvaluationSettings(renderer=RENDERER, width=width, height=height),
    )
    report = RasterQualityEvaluator(store).evaluate(asset, reference, config)
    assert report.status == QualityStatus.PASSED, [
        (m.name, m.value) for m in report.metrics
    ]
