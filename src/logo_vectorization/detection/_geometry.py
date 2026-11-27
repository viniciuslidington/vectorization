"""Deterministic spacing-based grouping in aspect-correct page coordinates."""

from dataclasses import dataclass
from math import hypot
from statistics import median
from time import monotonic
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from logo_vectorization.core import BBox, Config, ErrorCode


class DetectionLimit(Exception):
    def __init__(self, code: ErrorCode) -> None:
        self.code = code
        super().__init__(code.value)


@dataclass(frozen=True)
class Shape:
    bbox: BBox
    small: bool = False


@dataclass(frozen=True)
class Group:
    indices: tuple[int, ...]
    review: bool


class Options(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    split_gap: float = Field(0.62, gt=0, le=2)
    join_gap: float = Field(0.22, gt=0, le=1)
    attachment_gap: float = Field(0.48, gt=0, le=1)
    ambiguity_margin: float = Field(0.12, ge=0, le=1)
    foreground_tolerance: int = Field(26, ge=1, le=127)
    min_component_area: float = Field(0.00004, ge=0, le=0.01)
    max_atoms: int = Field(4_000, ge=1, le=20_000)
    max_pairs: int = Field(200_000, ge=1, le=2_000_000)

    @classmethod
    def from_config(cls, config: Config) -> Self:
        return cls.model_validate(
            {
                option.key.removeprefix("detection."): option.value
                for option in config.options
                if option.key.startswith("detection.")
            }
        )

    @model_validator(mode="after")
    def check_gap_order(self) -> Self:
        if (
            max(self.join_gap + self.ambiguity_margin, self.attachment_gap)
            > self.split_gap
        ):
            raise ValueError(
                "attachment and ambiguity ranges must fit under the split threshold"
            )
        return self


type Rect = tuple[float, float, float, float]


def combined(boxes: tuple[BBox, ...]) -> BBox:
    return BBox(
        (
            min(box.root[0] for box in boxes),
            min(box.root[1] for box in boxes),
            max(box.root[2] for box in boxes),
            max(box.root[3] for box in boxes),
        )
    )


def overlaps(left: BBox, right: BBox) -> bool:
    a, b = left.root, right.root
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def area(box: BBox) -> float:
    x0, y0, x1, y1 = box.root
    return (x1 - x0) * (y1 - y0)


def spans(box: Rect) -> tuple[float, float]:
    return box[2] - box[0], box[3] - box[1]


def _gap_cut(
    indices: tuple[int, ...], rects: tuple[Rect, ...], options: Options
) -> tuple[tuple[int, ...], tuple[int, ...]] | None:
    reference = median(max(spans(rects[index])) for index in indices)
    best_score = options.split_gap
    best: tuple[list[int], int] | None = None
    for axis in (0, 1):
        ordered = sorted(indices, key=lambda index: (rects[index][axis], index))
        edge = ordered[0]
        for offset, index in enumerate(ordered[1:], 1):
            before, after = rects[edge], rects[index]
            gap = after[axis] - before[axis + 2]
            scale = max(reference, 0.6 * max(*spans(before), *spans(after)))
            score = gap / scale
            if score > best_score:
                best_score = score
                best = ordered, offset
            if after[axis + 2] > before[axis + 2]:
                edge = index
    if best is None:
        return None
    ordered, offset = best
    return tuple(ordered[:offset]), tuple(ordered[offset:])


def _relation(a: Rect, b: Rect, options: Options) -> bool | None:
    """Return True for a competing interpretation, False for a strong edge."""
    aw, ah = spans(a)
    bw, bh = spans(b)
    ox = min(a[2], b[2]) - max(a[0], b[0])
    oy = min(a[3], b[3]) - max(a[1], b[1])
    small_area, large_area = sorted((aw * ah, bw * bh))
    if large_area == 0:
        raise DetectionLimit(ErrorCode.INVALID_INPUT)
    area_ratio = small_area / large_area
    if ox > 0 and oy > 0:
        containment = ox * oy / small_area
        return containment < 0.8 and area_ratio >= 0.25
    gx, gy = max(0.0, -ox), max(0.0, -oy)
    scale = max(aw, ah, bw, bh)
    if area_ratio <= 0.16 and hypot(gx, gy) <= options.join_gap * scale:
        return False
    if ox >= 0.3 * min(aw, bw) and gy > 0:
        # Flat lettering can sit farther below a symbol than a second symbol.
        thin = min(ah, bh) <= 0.48 * max(ah, bh)
        if thin and ox >= 0.5 * min(aw, bw) and gy <= options.attachment_gap * scale:
            return False
        if gy <= (options.join_gap + options.ambiguity_margin) * scale:
            return True
    if oy >= 0.3 * min(ah, bh) and gx > 0:
        # Side-by-side narrow glyphs can form a wordmark.
        narrow = max(aw / ah, bw / bh) <= 0.78
        if narrow and gx <= options.join_gap * scale:
            return False
        if gx <= (options.join_gap + options.ambiguity_margin) * scale:
            return True
    if ox >= 0 and oy >= 0:
        return True
    return None


def _local_groups(
    regions: list[tuple[int, ...]],
    rects: tuple[Rect, ...],
    shapes: tuple[Shape, ...],
    options: Options,
    deadline: float,
) -> tuple[Group, ...]:
    parents = list(range(len(shapes)))
    ambiguous: set[int] = set()

    def root(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    checks = 0
    for region in regions:
        ordered = sorted(region, key=lambda index: (rects[index][0], index))
        margin = max(max(spans(rects[index])) for index in ordered) * (
            options.attachment_gap + options.ambiguity_margin
        )
        for offset, index in enumerate(ordered):
            if monotonic() >= deadline:
                raise DetectionLimit(ErrorCode.TIMEOUT)
            for position in range(offset + 1, len(ordered)):
                other = ordered[position]
                if rects[other][0] > rects[index][2] + margin:
                    break
                checks += 1
                if checks > options.max_pairs:
                    raise DetectionLimit(ErrorCode.LIMIT_EXCEEDED)
                relation = _relation(rects[index], rects[other], options)
                if relation is True:
                    ambiguous.update((index, other))
                elif relation is False:
                    parents[root(other)] = root(index)

    members: dict[int, list[int]] = {}
    for index in range(len(shapes)):
        members.setdefault(root(index), []).append(index)
    return tuple(
        Group(
            tuple(indices),
            any(index in ambiguous for index in indices)
            or all(shapes[index].small for index in indices),
        )
        for indices in members.values()
    )


def _separated_native_row(
    regions: list[tuple[int, ...]], rects: tuple[Rect, ...]
) -> bool:
    """Recognize dense, aligned artwork separated by unambiguous whitespace."""
    if len(regions) < 2 or any(len(region) < 8 for region in regions):
        return False
    panels = []
    for region in regions:
        members = sorted((rects[index] for index in region), key=lambda rect: rect[0])
        right_edge = members[0][2]
        internal_gap = 0.0
        for member in members[1:]:
            internal_gap = max(internal_gap, member[0] - right_edge)
            right_edge = max(right_edge, member[2])
        top = min(member[1] for member in members)
        bottom = max(member[3] for member in members)
        panels.append((members[0][0], right_edge, top, bottom, internal_gap))
    panels.sort()
    overlap = min(panel[3] for panel in panels) - max(panel[2] for panel in panels)
    if overlap < 0.6 * max(panel[3] - panel[2] for panel in panels):
        return False
    for left, right in zip(panels, panels[1:]):
        gap = right[0] - left[1]
        min_height = min(left[3] - left[2], right[3] - right[2])
        if gap < 0.4 * min_height or gap <= 4 * max(left[4], right[4]):
            return False
    return True


def group_shapes(
    shapes: tuple[Shape, ...],
    width: float,
    height: float,
    options: Options,
    deadline: float,
    *,
    dense_native_row: bool = False,
) -> tuple[Group, ...]:
    if not shapes:
        return ()
    if len(shapes) > options.max_atoms:
        raise DetectionLimit(ErrorCode.LIMIT_EXCEEDED)
    longest = max(width, height)
    sx, sy = width / longest, height / longest
    rects = tuple(
        (x0 * sx, y0 * sy, x1 * sx, y1 * sy)
        for x0, y0, x1, y1 in (shape.bbox.root for shape in shapes)
    )
    if any(min(spans(rect)) <= 0 for rect in rects):
        raise DetectionLimit(ErrorCode.INVALID_INPUT)
    regions = []
    pending = [(tuple(range(len(shapes))), 0)]
    while pending:
        if monotonic() >= deadline:
            raise DetectionLimit(ErrorCode.TIMEOUT)
        indices, depth = pending.pop()
        cut = (
            _gap_cut(indices, rects, options)
            if len(indices) > 1 and depth < 24
            else None
        )
        if cut is None:
            regions.append(indices)
        else:
            pending.extend((part, depth + 1) for part in cut)
    if dense_native_row and _separated_native_row(regions, rects):
        return tuple(Group(tuple(sorted(region)), review=False) for region in regions)
    return _local_groups(regions, rects, shapes, options, deadline)
