from io import BytesIO
from xml.etree import ElementTree as ET

import pytest
import resvg_py
from PIL import Image, ImageChops, ImageCms, ImageDraw

from logo_vectorization.core import (
    ErrorCode,
    InstanceStatus,
    LogoInstance,
    Producer,
    Route,
    Severity,
    StageError,
    Strategy,
    canonical_json,
    instance_id,
    resolve_config,
)
from logo_vectorization.core.interfaces import RasterTracer
from logo_vectorization.detection import BaselineDetector
from logo_vectorization.ingestion import IngestionParser, MemoryArtifactStore
from logo_vectorization.isolation import BaselineIsolator
from logo_vectorization.tracing import VTracerRasterTracer

SVG = {"s": "http://www.w3.org/2000/svg"}


def encode(image, format="PNG", **options):
    out = BytesIO()
    image.save(out, format=format, **options)
    return out.getvalue()


def handoff(data, config=None, use_detector=False):
    config = config or resolve_config()
    store = MemoryArtifactStore()
    source = store.add_source(data, config=config)
    (page,) = IngestionParser(store).parse_document(source, config).pages
    isolator = BaselineIsolator(store)
    if use_detector:
        (isolated,) = isolator.isolate_page(
            page, BaselineDetector(store).detect_logos(page, config), config
        )
    else:
        (component,) = page.components
        logo = LogoInstance(
            id=instance_id(page.id, 0),
            page_id=page.id,
            bbox=component.bbox,
            component_ids=(component.id,),
            method=Producer(name="fixture", version="1"),
            status=InstanceStatus.DETECTED,
        )
        isolated = isolator.isolate_logo(page, logo, config)
    assert isolated.route == Route.RASTER_TRACING
    assert isolated.crop is not None
    return store, isolated, config


def render(src, dimensions):
    root = ET.fromstring(src)
    root.set("width", str(dimensions[0]))
    root.set("height", str(dimensions[1]))
    root.set("preserveAspectRatio", "none")
    raw = resvg_py.svg_to_bytes(
        svg_string=ET.tostring(root, encoding="unicode"), skip_system_fonts=True
    )
    with Image.open(BytesIO(raw)) as image:
        return image.convert("RGBA")


def same_ink(reference, candidate):
    pairs = tuple(
        zip(
            reference.getchannel("A").get_flattened_data(),
            candidate.getchannel("A").get_flattened_data(),
            strict=True,
        )
    )
    return sum(a >= 128 and b >= 128 for a, b in pairs) / sum(
        a >= 128 or b >= 128 for a, b in pairs
    )


def original_crop(store, isolated):
    with Image.open(BytesIO(store.resolve(isolated.crop.artifact))) as image:
        return image.convert("RGBA")


@pytest.mark.parametrize("scale", [1, 3])
def test_ras01_ras02_two_colors_holes_thin_stroke_and_detached_accent(scale):
    image = Image.new("RGBA", (81 * scale, 69 * scale))
    draw = ImageDraw.Draw(image)
    draw.rectangle((10 * scale, 10 * scale, 64 * scale, 59 * scale), fill="#d13256")
    for x in (20, 42):
        draw.rectangle(
            (x * scale, 19 * scale, (x + 12) * scale, 41 * scale), fill=(0, 0, 0, 0)
        )
    draw.line((17 * scale, 50 * scale, 54 * scale, 50 * scale), fill="#1561c9")
    draw.point((72 * scale, 48 * scale), fill="#1561c9")
    data = encode(image)
    store, isolated, config = handoff(data)
    tracer: RasterTracer = VTracerRasterTracer(store)
    asset = tracer.trace_raster(isolated, config)
    assert asset.strategy == Strategy.RASTER_TRACING
    assert canonical_json(tracer.trace_raster(isolated, config)) == canonical_json(
        asset
    )
    svg = store.resolve(asset.svg)
    xml = ET.fromstring(svg)
    assert not xml.findall(".//s:image", SVG) and not xml.findall(".//s:text", SVG)
    assert len(xml.findall(".//s:path", SVG)) >= 3
    reference = original_crop(store, isolated)
    candidate = render(svg, reference.size)
    assert ImageChops.difference(reference, candidate).getbbox(alpha_only=False) is None
    assert same_ink(reference, candidate) == 1
    provenance = {item.key: item.value for item in asset.provenance}
    assert provenance["tracing.palette"] == "#1561c9,#d13256"
    assert provenance["tracing.source_crop_sha256"] == isolated.crop.artifact.sha256
    assert provenance["tracing.color_source"] == "srgb_assumed"
    assert not asset.issues


def test_ras03_polygon_retains_single_pixel_using_lossless_fallback():
    image = Image.new("RGBA", (20, 20))
    image.putpixel((9, 2), (0, 255, 200, 255))
    image.putpixel((12, 15), (0, 255, 200, 255))
    config = resolve_config({"options.tracing.mode": "polygon"})
    store, isolated, _ = handoff(encode(image), config)
    asset = VTracerRasterTracer(store).trace_raster(isolated, config)
    assert dict((item.key, item.value) for item in asset.provenance)[
        "tracing.pixel_fallback"
    ]
    original = original_crop(store, isolated)
    candidate = render(store.resolve(asset.svg), original.size)
    assert candidate.getchannel("A").histogram()[255] == 2


def test_ras01_semitransparent_fill_and_authorized_profile_transform():
    image = Image.new("RGBA", (96, 80))
    draws = ImageDraw.Draw(image)
    draws.rounded_rectangle((12, 15, 70, 61), radius=8, fill=(20, 102, 210, 160))
    draws.rectangle((33, 22, 45, 30), fill="#f3ac15")
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    store, isolated, config = handoff(encode(image, icc_profile=profile))
    asset = VTracerRasterTracer(store).trace_raster(isolated, config)
    props = {item.key: item.value for item in asset.provenance}
    assert props["tracing.color_source"] == "icc_to_srgb"
    assert props["tracing.alpha_levels"] == "0,160,255"
    raw = original_crop(store, isolated)
    actual = render(store.resolve(asset.svg), raw.size)
    assert actual.getchannel("A").tobytes() == raw.getchannel("A").tobytes()
    assert same_ink(raw, actual) == 1


def test_ras01_invalid_profile_does_not_guess_colors():
    image = Image.new("RGBA", (48, 36))
    ImageDraw.Draw(image).rectangle((8, 8, 36, 26), fill="#037eb5")
    store, isolated, config = handoff(encode(image, icc_profile=b"invalid profile"))
    with pytest.raises(StageError) as error:
        VTracerRasterTracer(store).trace_raster(isolated, config)
    assert error.value.issue.code == ErrorCode.UNSUPPORTED_FEATURE


def test_ras02_opaque_jpeg_retains_background_and_uses_bounded_palette():
    image = Image.new("RGB", (150, 110), "#f3ebdb")
    ImageDraw.Draw(image).ellipse((40, 25, 108, 82), fill="#282890")
    store, isolated, config = handoff(
        encode(image, "JPEG", quality=48), use_detector=True
    )
    asset = VTracerRasterTracer(store).trace_raster(isolated, config)
    raw = original_crop(store, isolated)
    actual = render(store.resolve(asset.svg), raw.size)
    assert actual.getchannel("A").getextrema() == (255, 255)
    assert all(
        abs(a - b) < 20
        for a, b in zip(raw.getpixel((0, 0)), actual.getpixel((0, 0)), strict=True)
    )
    props = {item.key: item.value for item in asset.provenance}
    assert len(props["tracing.palette"].split(",")) <= 8
    assert props["tracing.reference_mask_sha256"] == isolated.mask.artifact.sha256


def test_ras02_gradient_approximation_surfaces_quality_review():
    image = Image.linear_gradient("L").resize((100, 100)).convert("RGBA")
    config = resolve_config({"options.tracing.max_colors": 3})
    store, isolated, _ = handoff(encode(image), config)
    asset = VTracerRasterTracer(store).trace_raster(isolated, config)
    assert any(
        issue.code == ErrorCode.QUALITY_GATE_FAILED
        and issue.severity == Severity.WARNING
        for issue in asset.issues
    )


@pytest.mark.parametrize("accent", ["#010101", "#c31540"])
def test_compact_grayscale_preserves_foreground_and_declines_colored_accents(accent):
    image = Image.new("RGB", (120, 100), "#fdfdfd")
    draw = ImageDraw.Draw(image)
    draw.ellipse((13, 13, 106, 86), fill="#d2d2d2")
    draw.ellipse((14, 14, 105, 85), fill="#3e3e3e")
    draw.ellipse((15, 15, 104, 84), fill="#010101")
    draw.ellipse((35, 28, 85, 72), fill="#fdfdfd")
    draw.point((59, 50), fill=accent)
    store, isolated, config = handoff(encode(image), use_detector=True)
    tracer = VTracerRasterTracer(store)
    if accent == "#c31540":
        with pytest.raises(StageError) as error:
            tracer.trace_raster_compact(isolated, config)
        assert error.value.issue.code == ErrorCode.UNSUPPORTED_FEATURE
        return
    asset = tracer.trace_raster_compact(isolated, config)
    original = original_crop(store, isolated).convert("L")
    output = render(store.resolve(asset.svg), original.size).convert("L")
    original_ink = original.point([255] * 227 + [0] * 29)
    output_ink = output.point([255] * 227 + [0] * 29)
    assert ImageChops.difference(output_ink, original_ink).getbbox() is None
    assert any(
        option.key == "tracing.compact_grayscale" and option.value is True
        for option in asset.provenance
    )


def test_tracing_working_memory_is_budgeted_independently_of_decoded_bytes():
    image = Image.new("RGB", (100, 80), "white")
    ImageDraw.Draw(image).ellipse((10, 10, 89, 69), fill="black")
    config = resolve_config({"limits.max_decompressed_bytes_per_document": 128 * 1024})
    store, isolated, config = handoff(encode(image), config)
    tracer = VTracerRasterTracer(store)
    assert tracer.trace_raster(isolated, config).svg.size_bytes
    reduced = resolve_config({"options.tracing.max_working_bytes": 64 * 1024})
    with pytest.raises(StageError) as error:
        tracer.trace_raster(isolated, reduced)
    assert error.value.issue.code == ErrorCode.LIMIT_EXCEEDED


def test_opaque_layers_keep_full_coverage_when_viewport_is_resampled():
    image = Image.new("RGB", (160, 120), "#035c30")
    draw = ImageDraw.Draw(image)
    draw.ellipse((24, 20, 135, 99), fill="#83ac95")
    draw.ellipse((44, 36, 115, 83), fill="#b8cebe")
    draw.ellipse((59, 46, 100, 73), fill="#fdfdfd")
    store, isolated, config = handoff(
        encode(image, "JPEG", quality=100, subsampling=0), use_detector=True
    )
    asset = VTracerRasterTracer(store).trace_raster_layered(isolated, config)
    output = render(store.resolve(asset.svg), (113, 93))
    assert output.getchannel("A").getextrema() == (255, 255)
    assert output.getpixel((56, 46))[0] >= 240
    assert any(
        o.key == "tracing.opaque_layers" and o.value is True for o in asset.provenance
    )


def test_ras03_resource_limits_and_review_route_are_typed():
    image = Image.new("RGBA", (60, 50))
    ImageDraw.Draw(image).rectangle((8, 5, 51, 35), fill="#08f")
    store, isolated, config = handoff(encode(image))
    for logo, config_, code in (
        (
            isolated,
            resolve_config({"options.tracing.max_pixels": 7}),
            ErrorCode.LIMIT_EXCEEDED,
        ),
        (
            isolated,
            resolve_config({"options.tracing.max_colors": 300}),
            ErrorCode.INVALID_INPUT,
        ),
        (
            isolated.model_copy(update={"route": Route.NEEDS_REVIEW}),
            config,
            ErrorCode.UNSUPPORTED_FEATURE,
        ),
    ):
        with pytest.raises(StageError) as error:
            VTracerRasterTracer(store).trace_raster(logo, config_)
        assert error.value.issue.code == code
