"""Validate and count the supported self-contained SVG subset before rendering."""

import re
import warnings
from dataclasses import dataclass
from io import BytesIO, StringIO
from math import isclose, isfinite
from xml.etree import ElementTree as ET

import resvg_py
from PIL import Image
from svgpathtools import Arc, CubicBezier, Line, QuadraticBezier, parse_path  # type: ignore[import-untyped]

_SVG = "{http://www.w3.org/2000/svg}"
_HREF = "{http://www.w3.org/1999/xlink}href"
_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*")
_URL = re.compile(r"url\(#([A-Za-z_][A-Za-z0-9_.-]*)\)")
_COLOR = re.compile(r"(?:none|black|white|#[0-9a-fA-F]{3}|#[0-9a-fA-F]{6})")
_D = re.compile(r"[MmLlHhVvCcSsQqTtAaZzEe0-9+.,\s-]+")
_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?")
_TRANSFORM = re.compile(
    r"(?:\s*(?:matrix|translate|scale|rotate|skewX|skewY)\([0-9Ee+.,\s-]+\)\s*)+"
)
_CALLED = {"clip-path": "clipPath", "mask": "mask"}
_PAINT = {
    "clip-path",
    "clip-rule",
    "fill",
    "fill-opacity",
    "fill-rule",
    "mask",
    "opacity",
    "stroke",
    "stroke-dasharray",
    "stroke-dashoffset",
    "stroke-linecap",
    "stroke-linejoin",
    "stroke-miterlimit",
    "stroke-opacity",
    "stroke-width",
    "transform",
}
_SHAPES = {
    "path": {"d"},
    "rect": {"x", "y", "width", "height", "rx", "ry"},
    "circle": {"cx", "cy", "r"},
    "ellipse": {"cx", "cy", "rx", "ry"},
    "line": {"x1", "y1", "x2", "y2"},
    "polygon": {"points"},
    "polyline": {"points"},
}
_GROUPS = {
    "svg": {"overflow", "preserveAspectRatio", "width", "height", "viewBox", "version"},
    "g": set(),
    "defs": set(),
    "clipPath": {"clipPathUnits"},
    "mask": {"x", "y", "width", "height", "maskUnits", "maskContentUnits", "mask-type"},
    "symbol": {"overflow", "preserveAspectRatio", "viewBox"},
    "use": {"href", _HREF, "x", "y", "width", "height"},
}
_ENUM = {
    "fill-rule": {"nonzero", "evenodd"},
    "clip-rule": {"nonzero", "evenodd"},
    "stroke-linecap": {"butt", "round", "square"},
    "stroke-linejoin": {"miter", "round", "bevel"},
    "clipPathUnits": {"userSpaceOnUse", "objectBoundingBox"},
    "maskUnits": {"userSpaceOnUse", "objectBoundingBox"},
    "maskContentUnits": {"userSpaceOnUse", "objectBoundingBox"},
    "mask-type": {"alpha", "luminance"},
    "overflow": {"hidden", "visible"},
    "version": {"1.0", "1.1", "2.0"},
    "preserveAspectRatio": {"none", "xMidYMid", "xMidYMid meet", "xMidYMid slice"},
}


@dataclass(frozen=True)
class Complexity:
    paths: int = 0
    segments: int = 0
    points: int = 0

    def __add__(self, other: "Complexity") -> "Complexity":
        return Complexity(
            self.paths + other.paths,
            self.segments + other.segments,
            self.points + other.points,
        )


class SvgBudgetExceeded(ValueError):
    """The SVG exceeds validation or render-graph limits."""


class SvgGeometryBudgetExceeded(ValueError):
    """The SVG exceeds coordinate or nesting limits."""


def _numbers(value: str) -> tuple[float, ...]:
    values = []
    end = 0
    for match in _NUMBER.finditer(value):
        if any(item not in " ,\n\r\t" for item in value[end : match.start()]):
            raise ValueError("invalid numeric attributes")
        number = float(match[0])
        if not isfinite(number):
            raise ValueError("nonfinite coordinates")
        if abs(number) > 1e7:
            raise SvgGeometryBudgetExceeded("SVG coordinate budget")
        values.append(number)
        end = match.end()
    if not values or any(item not in " ,\n\r\t" for item in value[end:]):
        raise ValueError("invalid numeric attributes")
    return tuple(values)


def _links(node: ET.Element) -> tuple[tuple[str, str], ...]:
    links = []
    for attr, value in node.attrib.items():
        if attr in {"href", _HREF}:
            if not value.startswith("#") or not _ID.fullmatch(value[1:]):
                raise ValueError("external SVG reference")
            links.append((attr, value[1:]))
        elif attr in _CALLED:
            match = _URL.fullmatch(value)
            if not match:
                raise ValueError("nonlocal paint resource")
            links.append((attr, match[1]))
        elif attr == "id":
            if not _ID.fullmatch(value):
                raise ValueError("invalid id")
        elif attr in {"fill", "stroke"}:
            if not _COLOR.fullmatch(value):
                raise ValueError("unsupported paint")
        elif attr == "d":
            if not _D.fullmatch(value):
                raise ValueError("unsupported SVG path data")
            for number in _NUMBER.finditer(value):
                numeric = float(number[0])
                if not isfinite(numeric):
                    raise ValueError("nonfinite path")
                if abs(numeric) > 1e7:
                    raise SvgGeometryBudgetExceeded("SVG path coordinate budget")
        elif attr == "transform":
            if not _TRANSFORM.fullmatch(value):
                raise ValueError("unsupported transform")
            for group in re.findall(r"\(([^()]*)\)", value):
                _numbers(group)
        elif attr in _ENUM:
            if value not in _ENUM[attr]:
                raise ValueError("unsupported presentation value")
        elif attr == "stroke-dasharray" and value == "none":
            continue
        else:
            seq = _numbers(value)
            if (
                attr not in {"viewBox", "points", "stroke-dasharray"} and len(seq) != 1
            ) or (
                attr in {"opacity", "fill-opacity", "stroke-opacity"}
                and not 0 <= seq[0] <= 1
            ):
                raise ValueError("invalid numeric paint attribute")
    return tuple(links)


def _shape(node: ET.Element) -> Complexity:
    kind = node.tag.removeprefix(_SVG)
    if kind == "path":
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            segments = parse_path(node.attrib["d"])
        points = 0
        for segment in segments:
            if isinstance(segment, (Line, Arc)):
                points += 1
            elif isinstance(segment, QuadraticBezier):
                points += 2
            elif isinstance(segment, CubicBezier):
                points += 3
            else:
                raise ValueError("unknown path segment")
        count = len(segments)
    elif kind in {"polygon", "polyline"}:
        length = len(_numbers(node.attrib["points"]))
        if length % 2 or length < (6 if kind == "polygon" else 4):
            raise ValueError("invalid points")
        count = points = length // 2 - (kind == "polyline")
    else:
        count = points = 1 if kind == "line" else 4
        if kind == "rect" and any(
            float(node.get(key, "0")) > 0 for key in ("rx", "ry")
        ):
            count = points = 8
    return Complexity(int(count > 0), count, points)


def inspect_svg(
    data: bytes, max_nodes: int = 50_000, max_segments: int = 250_000
) -> tuple[ET.Element, Complexity]:
    text = data.decode("utf-8")
    if "<!" in text or "<?" in text or "\x00" in text:
        raise ValueError("SVG declarations are unsupported")
    parser = ET.iterparse(StringIO(text), events=("start",))
    nodes: list[ET.Element] = []
    for _, node in parser:
        if len(nodes) >= max_nodes:
            raise SvgBudgetExceeded("SVG node budget")
        nodes.append(node)
    root = nodes[0]
    if root.tag != _SVG + "svg":
        raise ValueError("SVG namespace required")
    ids: dict[str, ET.Element] = {}
    links: dict[ET.Element, tuple[tuple[str, str], ...]] = {}
    shapes: dict[ET.Element, Complexity] = {}
    source_segments = 0
    for node in nodes:
        kind = node.tag.removeprefix(_SVG)
        allowed = _SHAPES.get(kind, _GROUPS.get(kind))
        if (
            node.tag != _SVG + kind
            or allowed is None
            or (kind == "svg" and node is not root)
            or node.attrib.keys() - (allowed | _PAINT | {"id"})
            or (node.text or "").strip()
            or (node.tail or "").strip()
            or (kind in {*_SHAPES, "use"} and len(node))
        ):
            raise ValueError("unsupported SVG node or attribute")
        if identifier := node.get("id"):
            if identifier in ids:
                raise ValueError("duplicate SVG id")
            ids[identifier] = node
        links[node] = _links(node)
        if (
            kind == "use"
            and len([key for key, _ in links[node] if key in {"href", _HREF}]) != 1
        ):
            raise ValueError("ambiguous SVG use")
        if kind in _SHAPES:
            complexity = _shape(node)
            source_segments += complexity.segments
            if source_segments > max_segments:
                raise SvgBudgetExceeded("SVG source segment budget")
            shapes[node] = complexity
    scans = 0
    budget_segments = 0

    def walk(
        node: ET.Element,
        active: frozenset[ET.Element],
        visible: bool,
        paint: dict[str, str],
        as_definition: bool = False,
    ) -> Complexity:
        nonlocal scans, budget_segments
        scans += 1
        if scans > max_nodes:
            raise SvgBudgetExceeded("expanded SVG node budget")
        if node in active:
            raise ValueError("cyclic SVG resources")
        if len(active) > 64:
            raise SvgGeometryBudgetExceeded("SVG resource depth budget")
        active = active | {node}
        kind = node.tag.removeprefix(_SVG)
        visible = visible and float(node.get("opacity", "1")) > 0
        paint = {key: node.get(key, value) for key, value in paint.items()}
        strokes = (
            paint["stroke"] != "none"
            and float(paint["stroke-opacity"]) > 0
            and float(paint["stroke-width"]) > 0
        )
        fills = (
            kind != "line"
            and paint["fill"] != "none"
            and float(paint["fill-opacity"]) > 0
        )
        complexity = shapes.get(node, Complexity())
        budget_segments += complexity.segments
        if budget_segments > max_segments:
            raise SvgBudgetExceeded("expanded SVG segment budget")
        result = complexity if visible and (fills or strokes) else Complexity()
        for attr, key in links[node]:
            target = ids.get(key)
            target_kind = target.tag.removeprefix(_SVG) if target is not None else ""
            expected = _CALLED.get(attr)
            permitted = (
                target_kind == expected
                if expected
                else target_kind in {*_SHAPES, "g", "symbol"}
            )
            if target is None or not permitted:
                raise ValueError("unresolved or incompatible local resource")
            child = walk(target, active, visible and expected is None, paint, True)
            if expected is None:
                result += child
        paint_children = visible and (
            as_definition or kind not in {"defs", "mask", "clipPath", "symbol"}
        )
        for child_node in node:
            result += walk(child_node, active, paint_children, paint)
        return result

    viewbox = _numbers(root.attrib["viewBox"])
    if len(viewbox) != 4 or min(viewbox[2:]) <= 0:
        raise ValueError("invalid SVG viewBox")
    if "width" in root.attrib or "height" in root.attrib:
        width = float(root.attrib["width"])
        height = float(root.attrib["height"])
        if min(width, height) <= 0 or not isclose(
            width / height, viewbox[2] / viewbox[3], rel_tol=1e-9
        ):
            raise ValueError("declared SVG viewport does not match its viewBox")
    paint = {
        "fill": "black",
        "fill-opacity": "1",
        "stroke": "none",
        "stroke-opacity": "1",
        "stroke-width": "1",
    }
    return root, walk(root, frozenset(), True, paint)


def render_svg(root: ET.Element, size: tuple[int, int]) -> Image.Image:
    root.set("width", str(size[0]))
    root.set("height", str(size[1]))
    root.set("preserveAspectRatio", "none")
    png = resvg_py.svg_to_bytes(
        svg_string=ET.tostring(root, encoding="unicode"), skip_system_fonts=True
    )
    with Image.open(BytesIO(png)) as image:
        if image.size != size:
            raise ValueError("unexpected renderer dimensions")
        return image.convert("RGBA")
