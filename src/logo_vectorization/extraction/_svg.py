"""Constrain native output to self-contained, editable SVG geometry."""

import re
from xml.etree import ElementTree as ET

from logo_vectorization.core import ErrorCode

from ._protocol import NativeError

SVG = "http://www.w3.org/2000/svg"
XLINK = "http://www.w3.org/1999/xlink"
_PAINT = {
    "fill",
    "fill-opacity",
    "fill-rule",
    "opacity",
    "stroke",
    "stroke-width",
    "stroke-opacity",
    "stroke-linecap",
    "stroke-linejoin",
    "stroke-miterlimit",
    "stroke-dasharray",
    "stroke-dashoffset",
    "clip-rule",
    "clip-path",
    "mask",
}
_COMMON = _PAINT | {"id", "transform"}
_ALLOWED = {
    "svg": {"version", "width", "height", "viewBox", "overflow"},
    "g": _COMMON,
    "defs": set(),
    "path": _COMMON | {"d"},
    "rect": _COMMON | {"x", "y", "width", "height", "rx", "ry"},
    "clipPath": {"id", "transform", "clipPathUnits"},
    "mask": {
        "id",
        "x",
        "y",
        "width",
        "height",
        "maskUnits",
        "maskContentUnits",
        "mask-type",
    },
    "symbol": {"id", "overflow", "viewBox", "preserveAspectRatio"},
    "use": _COMMON | {"x", "y", "width", "height", "href", f"{{{XLINK}}}href"},
}
_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*")
_URL = re.compile(r"url\(#([A-Za-z_][A-Za-z0-9_.-]*)\)")
_COLOR = re.compile(r"(?:none|black|white|#[0-9A-Fa-f]{3}|#[0-9A-Fa-f]{6})")
_EXTERNAL = re.compile(r"url\(|https?:|data:|javascript:", re.IGNORECASE)
_VIEWPORT = "logo-viewport"


def _tag(name: str) -> str:
    return f"{{{SVG}}}{name}"


def _references(element: ET.Element) -> set[str]:
    result = set()
    for key, value in element.attrib.items():
        if key in {"clip-path", "mask"}:
            match = _URL.fullmatch(value)
            if not match:
                raise NativeError(ErrorCode.UNSUPPORTED_FEATURE)
            result.add(match[1])
        elif key in {"href", f"{{{XLINK}}}href"}:
            if not value.startswith("#") or not _ID.fullmatch(value[1:]):
                raise NativeError(ErrorCode.UNSUPPORTED_FEATURE)
            result.add(value[1:])
        elif key in {"fill", "stroke"}:
            if not _COLOR.fullmatch(value):
                raise NativeError(ErrorCode.UNSUPPORTED_FEATURE)
        elif _EXTERNAL.search(value):
            raise NativeError(ErrorCode.UNSUPPORTED_FEATURE)
    return result


def finish_svg(raw: bytes, width: float, height: float, limit: int) -> bytes:
    if len(raw) > limit:
        raise NativeError(ErrorCode.LIMIT_EXCEEDED)
    if b"<!" in raw or b"<?" in raw:
        raise NativeError(ErrorCode.UNSUPPORTED_FEATURE)
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        raise NativeError(ErrorCode.EXTRACTION_FAILED) from None
    if root.tag != _tag("svg"):
        raise NativeError(ErrorCode.UNSUPPORTED_FEATURE)

    ids: dict[str, ET.Element] = {}
    for element in root.iter():
        tag = element.tag.removeprefix(f"{{{SVG}}}")
        if tag == "use":
            element.attrib.pop("data-text", None)
        if (
            element.tag != _tag(tag)
            or tag not in _ALLOWED
            or set(element.attrib) - _ALLOWED[tag]
            or (element.text and element.text.strip())
            or (element.tail and element.tail.strip())
        ):
            raise NativeError(ErrorCode.UNSUPPORTED_FEATURE)
        if identifier := element.get("id"):
            if (
                identifier in ids
                or identifier == _VIEWPORT
                or not _ID.fullmatch(identifier)
            ):
                raise NativeError(ErrorCode.UNSUPPORTED_FEATURE)
            ids[identifier] = element
        _references(element)
        element.text = element.tail = None

    # MuPDF emits clip groups while walking unselected paint. Remove empty groups.
    for element in reversed(list(root.iter())):
        for child in list(element):
            if child.tag == _tag("g") and not len(child):
                element.remove(child)
    visible = [child for child in root if child.tag != _tag("defs")]
    if not visible:
        raise NativeError(ErrorCode.EXTRACTION_FAILED)

    referenced = set()
    pending = [
        key
        for child in visible
        for element in child.iter()
        for key in _references(element)
    ]
    while pending:
        key = pending.pop()
        if key in referenced:
            continue
        if key not in ids:
            raise NativeError(ErrorCode.EXTRACTION_FAILED)
        referenced.add(key)
        pending.extend(ref for item in ids[key].iter() for ref in _references(item))
    if not any(
        element.tag in {_tag("path"), _tag("use"), _tag("rect")}
        for child in visible
        for element in child.iter()
    ):
        raise NativeError(ErrorCode.EXTRACTION_FAILED)

    ET.register_namespace("", SVG)
    ET.register_namespace("xlink", XLINK)
    output = ET.Element(
        _tag("svg"),
        {
            "version": "1.1",
            "width": repr(width),
            "height": repr(height),
            "viewBox": f"0 0 {width!r} {height!r}",
            "overflow": "hidden",
        },
    )
    defs = ET.SubElement(output, _tag("defs"))
    viewport = ET.SubElement(defs, _tag("clipPath"), {"id": _VIEWPORT})
    ET.SubElement(
        viewport, _tag("rect"), {"width": repr(width), "height": repr(height)}
    )
    for container in (child for child in root if child.tag == _tag("defs")):
        for definition in container:
            if any(item.get("id") in referenced for item in definition.iter()):
                defs.append(definition)
    crop = ET.SubElement(output, _tag("g"), {"clip-path": f"url(#{_VIEWPORT})"})
    crop.extend(visible)
    encoded: bytes = ET.tostring(output, encoding="utf-8")
    encoded += b"\n"
    if len(encoded) > limit:
        raise NativeError(ErrorCode.LIMIT_EXCEEDED)
    return encoded
