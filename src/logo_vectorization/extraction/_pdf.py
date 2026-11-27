"""Forward only selected PDF paint operations to the native SVG device."""

import re
from collections.abc import Callable
from math import isclose
from typing import Any

import pymupdf

from logo_vectorization.core import (
    Config,
    ErrorCode,
    IsolatedLogo,
    Route,
    StageError,
    component_id,
    digest_bytes,
    document_id,
    page_id,
)
from logo_vectorization.ingestion._common import Budget
from logo_vectorization.ingestion._pdf import _preflight
from logo_vectorization.isolation import PaintRole, read_selection

from ._protocol import NativeError
from ._svg import finish_svg

_ENGINE = pymupdf.mupdf
_ORDINAL = re.compile(r"paint:(0|[1-9][0-9]*)")
_SHA256 = re.compile(r"[0-9a-f]{64}")


def _ordered_paints(
    logo: IsolatedLogo, page: pymupdf.Page, budget: Budget
) -> tuple[tuple[str, ...], set[int]]:
    paints = tuple(kind for kind, _ in page.get_bboxlog())
    if len(paints) > budget.components:
        raise NativeError(ErrorCode.LIMIT_EXCEEDED)
    # M01 combines adjacent fill and stroke into one component selector.
    draws = page.get_drawings()
    if sum(len(item["items"]) for item in draws) > budget.path_segments:
        raise NativeError(ErrorCode.LIMIT_EXCEEDED)
    combined = {entry["seqno"] for entry in draws if entry["type"] == "fs"}
    selected: set[int] = set()
    last = -1
    component_page = page_id(document_id(logo.source_ref.artifact.sha256), page.number)
    for entry in read_selection(logo).paints:
        match = _ORDINAL.fullmatch(entry.object_key)
        if (
            entry.adapter.name != "pymupdf"
            or entry.adapter.version != pymupdf.__version__
            or not match
        ):
            raise NativeError(ErrorCode.UNSUPPORTED_FEATURE)
        ordinal = int(match[1])
        if (
            ordinal <= last
            or ordinal >= len(paints)
            or entry.component_id != component_id(component_page, ordinal)
        ):
            raise NativeError(ErrorCode.INVALID_INPUT)
        last = ordinal
        if entry.role == PaintRole.REMOVED_BACKDROP:
            continue
        selected.add(ordinal)
        if ordinal in combined:
            if paints[ordinal : ordinal + 2] != ("fill-path", "stroke-path"):
                raise NativeError(ErrorCode.EXTRACTION_FAILED)
            selected.add(ordinal + 1)
    if not selected:
        raise NativeError(ErrorCode.INVALID_INPUT)
    return paints, selected


def _authorized_fonts(page: pymupdf.Page, config: Config) -> frozenset[str]:
    value = next(
        (
            option.value
            for option in config.options
            if option.key == "extraction.authorized_font_sha256"
        ),
        None,
    )
    if value is None:
        return frozenset()
    if not isinstance(value, str):
        raise NativeError(ErrorCode.INVALID_INPUT)
    permitted = {digest.strip() for digest in value.split(",")}
    if not permitted or any(not _SHA256.fullmatch(digest) for digest in permitted):
        raise NativeError(ErrorCode.INVALID_INPUT)
    embedded = set()
    for resource in page.get_fonts(full=True):
        xref = resource[0]
        name, extension, kind, content = page.parent.extract_font(xref)
        if name and extension != "n/a" and kind != "Type3" and content:
            embedded.add(digest_bytes(content))
    return frozenset(embedded & permitted)


class _SelectionDevice(pymupdf.mupdf.FzDevice2):  # type: ignore[misc]  # SWIG has no base-class stubs.
    def __init__(
        self,
        target: Any,
        paints: tuple[str, ...],
        selected: set[int],
        fonts: frozenset[str],
    ) -> None:
        super().__init__()
        self.target = target.m_internal
        self.paints = paints
        self.selected = selected
        self.fonts = fonts
        self.checked_fonts: dict[int, bool] = {}
        self.index = 0
        self.forwarded: set[int] = set()
        self.failure: ErrorCode | None = None
        self.clips: list[str] = []
        self.groups: list[bool] = []
        self.blocked = 0
        for kind in (
            "fill_path",
            "stroke_path",
            "fill_text",
            "stroke_text",
            "ignore_text",
            "fill_image",
            "fill_image_mask",
            "fill_shade",
            "clip_path",
            "clip_stroke_path",
            "clip_text",
            "clip_stroke_text",
            "clip_image_mask",
            "pop_clip",
            "begin_group",
            "end_group",
            "begin_mask",
            "end_mask",
            "begin_tile",
            "end_tile",
            "set_default_colorspaces",
        ):
            getattr(self, f"use_virtual_{kind}")()

    def _paint(self, kind: str, action: Callable[..., Any] | None, *args: Any) -> None:
        ordinal = self.index
        self.index += 1
        if ordinal >= len(self.paints) or self.paints[ordinal] != kind:
            self.failure = ErrorCode.EXTRACTION_FAILED
            return
        if ordinal not in self.selected or self.failure is not None:
            return
        if action is None or self.blocked:
            self.failure = ErrorCode.UNSUPPORTED_FEATURE
            return
        action(self.target, *args)
        self.forwarded.add(ordinal)

    def fill_path(self, ctx: Any, *args: Any) -> None:
        self._paint("fill-path", _ENGINE.ll_fz_fill_path, *args)

    def stroke_path(self, ctx: Any, *args: Any) -> None:
        self._paint("stroke-path", _ENGINE.ll_fz_stroke_path, *args)

    def _text_permitted(self, text: Any) -> bool:
        if not self.fonts:
            return False
        span = text.head
        while span is not None:
            font = span.font
            key = int(font.this)
            if key not in self.checked_fonts:
                self.checked_fonts[key] = bool(
                    font.buffer
                    and digest_bytes(_ENGINE.ll_fz_buffer_extract_copy(font.buffer))
                    in self.fonts
                )
            if not self.checked_fonts[key]:
                return False
            span = span.next
        return True

    def fill_text(
        self,
        ctx: Any,
        text: Any,
        matrix: Any,
        colorspace: Any,
        color: Any,
        alpha: float,
        color_params: Any,
    ) -> None:
        action = None
        if self.index in self.selected and self._text_permitted(text):
            channels = _ENGINE.ll_fz_colorspace_n(colorspace)
            if 1 <= channels <= 4:
                # The Python fill-text binding expects samples, unlike its stroke binding.
                color = tuple(
                    _ENGINE.floats_getitem(color, index) for index in range(channels)
                )
                action = _ENGINE.ll_fz_fill_text
        self._paint(
            "fill-text", action, text, matrix, colorspace, color, alpha, color_params
        )

    def stroke_text(self, ctx: Any, *args: Any) -> None:
        self._paint(
            "stroke-text",
            _ENGINE.ll_fz_stroke_text
            if self.index in self.selected and self._text_permitted(args[0])
            else None,
            *args,
        )

    def ignore_text(self, ctx: Any, *args: Any) -> None:
        self._paint("ignore-text", None)

    def fill_image(self, ctx: Any, *args: Any) -> None:
        self._paint("fill-image", None)

    def fill_image_mask(self, ctx: Any, *args: Any) -> None:
        self._paint("fill-image", None)

    def fill_shade(self, ctx: Any, *args: Any) -> None:
        self._paint("fill-shade", None)

    def _clip(self, action: Callable[..., Any] | None, *args: Any) -> None:
        if action is None:
            self.clips.append("blocked")
            self.blocked += 1
        elif self.blocked:
            self.clips.append("skipped")
        else:
            action(self.target, *args)
            self.clips.append("forwarded")

    def clip_path(self, ctx: Any, *args: Any) -> None:
        self._clip(_ENGINE.ll_fz_clip_path, *args)

    def clip_stroke_path(self, ctx: Any, *args: Any) -> None:
        self._clip(_ENGINE.ll_fz_clip_stroke_path, *args)

    def clip_text(self, ctx: Any, *args: Any) -> None:
        self._clip(
            _ENGINE.ll_fz_clip_text if self._text_permitted(args[0]) else None, *args
        )

    def clip_stroke_text(self, ctx: Any, *args: Any) -> None:
        self._clip(
            _ENGINE.ll_fz_clip_stroke_text if self._text_permitted(args[0]) else None,
            *args,
        )

    def clip_image_mask(self, ctx: Any, *args: Any) -> None:
        self._clip(None)

    def pop_clip(self, ctx: Any) -> None:
        if not self.clips:
            self.failure = ErrorCode.EXTRACTION_FAILED
            return
        match self.clips.pop():
            case "blocked":
                self.blocked -= 1
            case "forwarded":
                _ENGINE.ll_fz_pop_clip(self.target)

    def begin_group(
        self,
        ctx: Any,
        area: Any,
        cs: Any,
        isolated: int,
        knockout: int,
        blendmode: int,
        alpha: float,
    ) -> None:
        blocked = bool(knockout or blendmode != _ENGINE.FZ_BLEND_NORMAL or alpha != 1)
        self.groups.append(blocked)
        self.blocked += blocked

    def end_group(self, ctx: Any) -> None:
        if self.groups:
            self.blocked -= self.groups.pop()
        else:
            self.failure = ErrorCode.EXTRACTION_FAILED

    def begin_mask(self, ctx: Any, *args: Any) -> None:
        self.blocked += 1

    def end_mask(self, ctx: Any, *args: Any) -> None:
        self.clips.append("blocked")

    def begin_tile(self, ctx: Any, *args: Any) -> int:
        self.blocked += 1
        return 0

    def end_tile(self, ctx: Any) -> None:
        self.blocked -= 1

    def set_default_colorspaces(self, ctx: Any, default: Any) -> None:
        _ENGINE.ll_fz_set_default_colorspaces(self.target, default)

    def validate(self) -> None:
        if self.failure is not None:
            raise NativeError(self.failure)
        if (
            self.index != len(self.paints)
            or self.forwarded != self.selected
            or self.clips
            or self.groups
            or self.blocked
        ):
            raise NativeError(ErrorCode.EXTRACTION_FAILED)


def _svg_matrix(logo: IsolatedLogo, page: pymupdf.Page) -> tuple[float, float, Any]:
    a, b, c, d, e, f = logo.local_to_page.coefficients
    x0, y0, x1, y1 = logo.bbox.root
    if (
        b != 0
        or c != 0
        or a <= 0
        or d <= 0
        or not (
            isclose(e, x0, rel_tol=0, abs_tol=1e-9)
            and isclose(f, y0, rel_tol=0, abs_tol=1e-9)
        )
    ):
        raise NativeError(ErrorCode.INVALID_INPUT)
    width, height = (x1 - x0) / a, (y1 - y0) / d
    if page.rect.is_empty or page.rect.is_infinite:
        raise NativeError(ErrorCode.INVALID_INPUT)
    sx, sy = 1 / (page.rect.width * a), 1 / (page.rect.height * d)
    matrix = _ENGINE.FzMatrix(sx, 0, 0, sy, -e / a, -f / d)
    return width, height, matrix


def extract_pdf(
    payload: bytes, logo: IsolatedLogo, config: Config
) -> tuple[bytes, float, float, str]:
    if logo.route != Route.NATIVE_EXTRACTION or not payload.startswith(b"%PDF-"):
        raise NativeError(ErrorCode.UNSUPPORTED_FEATURE)
    if not payload.rstrip().endswith(b"%%EOF") or not logo.source_ref.artifact.verifies(
        payload
    ):
        raise NativeError(ErrorCode.INVALID_INPUT)
    budget = Budget(config)
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
    with pymupdf.open(stream=payload, filetype="pdf") as document:
        try:
            _preflight(document, budget)
        except StageError as error:
            raise NativeError(error.issue.code) from None
        index = logo.source_ref.page_index
        if index >= document.page_count:
            raise NativeError(ErrorCode.INVALID_INPUT)
        page = document[index]
        paints, selected = _ordered_paints(logo, page, budget)
        width, height, matrix = _svg_matrix(logo, page)
        buffer = _ENGINE.fz_new_buffer(1024)
        output = _ENGINE.FzOutput(buffer)
        target = _ENGINE.fz_new_svg_device(
            output, width, height, _ENGINE.FZ_SVG_TEXT_AS_PATH, 0
        )
        device = _SelectionDevice(
            target, paints, selected, _authorized_fonts(page, config)
        )
        _ENGINE.fz_run_page_contents(page.this, device, matrix, _ENGINE.FzCookie())
        _ENGINE.fz_close_device(device)
        device.validate()
        _ENGINE.fz_close_device(target)
        output.fz_close_output()
        raw: bytes = _ENGINE.fz_buffer_extract_copy(buffer)
    return (
        finish_svg(raw, width, height, budget.decompressed_bytes),
        width,
        height,
        pymupdf.__version__,
    )
