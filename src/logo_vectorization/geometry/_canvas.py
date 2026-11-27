"""Validate the M05 SVG dialect and render bounded comparison canvases."""

import re
from io import BytesIO
from math import isclose
from xml.etree import ElementTree as ET

import resvg_py
from PIL import Image, ImageChops, ImageStat

from logo_vectorization.core import Bounds
from logo_vectorization.detection._geometry import DetectionLimit
from logo_vectorization.detection._raster import Region, regions

from ._contours import parse_rings

_SVG = "http://www.w3.org/2000/svg"
_TAG = f"{{{_SVG}}}"
_NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
_MATRIX = re.compile(rf"matrix\(({_NUMBER})(?: ({_NUMBER})){{5}}\)")
_TRANSLATE = re.compile(rf"translate\({_NUMBER} {_NUMBER}\)")
_COLOR = re.compile(r"#[0-9a-f]{6}")


def _tag(node: ET.Element, name: str, attrs: set[str]) -> bool:
    return (
        node.tag == _TAG + name
        and not (node.attrib.keys() - attrs)
        and not (node.text or "").strip()
        and not (node.tail or "").strip()
    )


def parse_svg(
    svg: bytes, view_box: Bounds, expected_transform: tuple[float, ...]
) -> ET.Element:
    text = svg.decode("utf-8")
    if "<!" in text or "<?" in text or "\x00" in text:
        raise ValueError("SVG declarations are unsupported")
    root = ET.fromstring(text)
    if (
        not _tag(root, "svg", {"width", "height", "viewBox", "overflow"})
        or len(root) != 1
    ):
        raise ValueError("unsupported root")
    frame = tuple(map(float, root.attrib["viewBox"].split()))
    if len(frame) != 4 or not all(
        isclose(a, b, rel_tol=0, abs_tol=1e-8)
        for a, b in zip(frame, view_box.root, strict=True)
    ):
        raise ValueError("viewBox mismatch")
    if (
        root.get("overflow") != "hidden"
        or float(root.get("width", "0")) != frame[2]
        or float(root.get("height", "0")) != frame[3]
    ):
        raise ValueError("invalid viewport")
    group = root[0]
    if not _tag(group, "g", {"transform"}) or not _MATRIX.fullmatch(
        group.get("transform", "")
    ):
        raise ValueError("invalid crop mapping")
    transform = [
        float(number) for number in re.findall(_NUMBER, group.attrib["transform"])
    ]
    if (
        not all(
            isclose(actual, expected, rel_tol=0, abs_tol=1e-8)
            for actual, expected in zip(transform, expected_transform, strict=True)
        )
        or not 0 < transform[0] <= 1e5
        or not 0 < transform[3] <= 1e5
        or transform[1]
        or transform[2]
        or max(abs(transform[4]), abs(transform[5])) > 1e5
    ):
        raise ValueError("unsupported crop affine")
    for path in group:
        if (
            not _tag(
                path, "path", {"d", "fill", "fill-rule", "fill-opacity", "transform"}
            )
            or len(path)
            or not _TRANSLATE.fullmatch(path.get("transform", ""))
            or not _COLOR.fullmatch(path.get("fill", ""))
            or path.get("fill-rule") != "evenodd"
            or not 0 < float(path.get("fill-opacity", "1")) <= 1
        ):
            raise ValueError("unsupported paint")
        offset = [
            float(number) for number in re.findall(_NUMBER, path.attrib["transform"])
        ]
        if max(map(abs, offset)) > 1e5:
            raise ValueError("invalid contour offset")
        parse_rings(path.get("d", ""))
    return root


def render(
    root: ET.Element, size: tuple[int, int], only_path: ET.Element | None = None
) -> Image.Image:
    preview = ET.Element(root.tag, root.attrib)
    preview.set("width", str(size[0]))
    preview.set("height", str(size[1]))
    preview.set("preserveAspectRatio", "none")
    if only_path is None:
        preview.extend(root)
    else:
        group = ET.SubElement(preview, root[0].tag, root[0].attrib)
        child = ET.SubElement(group, only_path.tag, only_path.attrib)
        child.set("fill", "#000000")
        child.attrib.pop("fill-opacity", None)
    raw = resvg_py.svg_to_bytes(
        svg_string=ET.tostring(preview, encoding="unicode"), skip_system_fonts=True
    )
    with Image.open(BytesIO(raw)) as image:
        if image.size != size:
            raise ValueError("render geometry mismatch")
        return image.convert("RGBA")


def silhouette_iou(a: Image.Image, b: Image.Image) -> float:
    threshold = [0] * 128 + [255] * 128
    x, y = a.getchannel("A").point(threshold), b.getchannel("A").point(threshold)
    common = ImageChops.multiply(x, y).histogram()[255]
    union = ImageChops.lighter(x, y).histogram()[255]
    return common / union if union else 0.0


def coverage_mask(paint: Image.Image) -> Image.Image:
    """Return one for each covered pixel so several paint layers can be counted."""
    return paint.getchannel("A").point([0] * 128 + [1] * 128)


def _partitions(
    mask: Image.Image, deadline: float
) -> tuple[tuple[Region, ...], tuple[Region, ...]]:
    foreground = mask.point([0] + [255] * 255)
    positive = regions(foreground, 4096, deadline)
    negative = regions(ImageChops.invert(foreground), 4096, deadline, diagonal=False)
    holes = tuple(
        region
        for region in negative
        if 0 < region.bounds[0]
        and 0 < region.bounds[1]
        and region.bounds[2] < mask.width
        and region.bounds[3] < mask.height
    )
    return positive, holes


def _same_partition(before: tuple[Region, ...], after: tuple[Region, ...]) -> bool:
    if len(before) != len(after):
        return False
    first = sorted(
        (run.y, run.start, run.end, index)
        for index, region in enumerate(before)
        for run in region.runs
    )
    second = sorted(
        (run.y, run.start, run.end, index)
        for index, region in enumerate(after)
        for run in region.runs
    )
    forward: dict[int, int] = {}
    backward: dict[int, int] = {}
    i = j = 0
    while i < len(first) and j < len(second):
        y1, x1, end1, id1 = first[i]
        y2, x2, end2, id2 = second[j]
        if y1 == y2 and max(x1, x2) < min(end1, end2):
            if (
                forward.setdefault(id1, id2) != id2
                or backward.setdefault(id2, id1) != id1
            ):
                return False
        if (y1, end1) <= (y2, end2):
            i += 1
        else:
            j += 1
    return len(forward) == len(before) and len(backward) == len(after)


def same_raster_topology(
    before: Image.Image, after: Image.Image, deadline: float
) -> bool:
    if not ImageChops.difference(before, after).getbbox():
        return True
    try:
        return all(
            _same_partition(original, fitted)
            for original, fitted in zip(
                _partitions(before, deadline), _partitions(after, deadline), strict=True
            )
        )
    except DetectionLimit:
        return False


def appearance_error(a: Image.Image, b: Image.Image) -> float:
    errors = []
    for gray in (0, 255):
        background = Image.new("RGBA", a.size, (gray, gray, gray, 255))
        first = Image.alpha_composite(background, a).convert("RGB")
        second = Image.alpha_composite(background, b).convert("RGB")
        errors.append(
            sum(ImageStat.Stat(ImageChops.difference(first, second)).mean) / (3 * 255)
        )
    return max(errors)
