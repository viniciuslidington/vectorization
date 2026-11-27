"""Corner-preserving polygon fitting for the closed pixel contours from M05."""

import re
from itertools import chain, pairwise
from math import hypot, isfinite

type Point = tuple[float, float]
type Ring = tuple[Point, ...]

_NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
_TOKEN = re.compile(rf"[MLZ]|{_NUMBER}")
_SEPARATOR = re.compile(r"[\s,]*")


def parse_rings(path: str) -> tuple[Ring, ...]:
    if len(path) > 1_000_000:
        raise ValueError("contour exceeds fitting budget")
    tokens = []
    end = 0
    for match in _TOKEN.finditer(path):
        if not _SEPARATOR.fullmatch(path[end : match.start()]):
            raise ValueError("unsupported path command")
        tokens.append(match[0])
        end = match.end()
    if not _SEPARATOR.fullmatch(path[end:]):
        raise ValueError("unsupported path data")
    rings = []
    points: list[Point] = []
    index = 0
    while index < len(tokens):
        command = tokens[index]
        if command == "Z" and len(points) >= 3:
            rings.append(tuple(points[:-1] if points[0] == points[-1] else points))
            points = []
            index += 1
            continue
        if command != ("L" if points else "M") or index + 2 >= len(tokens):
            raise ValueError("expected explicit closed polygon")
        x, y = float(tokens[index + 1]), float(tokens[index + 2])
        if not (isfinite(x) and isfinite(y) and max(abs(x), abs(y)) <= 100_000):
            raise ValueError("invalid contour point")
        if not points or points[-1] != (x, y):
            points.append((x, y))
        index += 3
    if points or not rings or any(len(ring) < 3 for ring in rings):
        raise ValueError("incomplete contour")
    return tuple(rings)


def path_data(rings: tuple[Ring, ...]) -> str:
    def number(value: float) -> str:
        return str(int(value)) if value.is_integer() else repr(value)

    return " ".join(
        "M" + "L".join(f"{number(x)} {number(y)}" for x, y in ring) + "Z"
        for ring in rings
    )


def _distance(point: Point, start: Point, stop: Point) -> float:
    dx, dy = stop[0] - start[0], stop[1] - start[1]
    length = dx * dx + dy * dy
    if not length:
        return hypot(point[0] - start[0], point[1] - start[1])
    metric = ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / length
    t = max(0.0, min(metric, 1.0))
    return hypot(point[0] - start[0] - dx * t, point[1] - start[1] - dy * t)


def _fit_open(points: Ring, tolerance: float) -> Ring:
    kept = {0, len(points) - 1}
    pending = [(0, len(points) - 1)]
    visits = 0
    while pending:
        start, stop = pending.pop()
        if stop <= start + 1:
            continue
        visits += stop - start - 1
        if visits > 200_000:
            raise ValueError("contour fitting budget exceeded")
        distance, chosen = max(
            (_distance(points[index], points[start], points[stop]), index)
            for index in range(start + 1, stop)
        )
        if distance > tolerance:
            kept.add(chosen)
            pending.extend(((start, chosen), (chosen, stop)))
    return tuple(points[index] for index in sorted(kept))


def fit_ring(ring: Ring, tolerance: float) -> Ring:
    if len(ring) < 5:
        return ring
    anchor = min(range(len(ring)), key=lambda index: ring[index])
    rotated = ring[anchor:] + ring[:anchor]
    start = rotated[0]
    farthest = max(
        range(1, len(rotated)),
        key=lambda index: (
            (rotated[index][0] - start[0]) ** 2 + (rotated[index][1] - start[1]) ** 2
        ),
    )
    first = _fit_open(rotated[: farthest + 1], tolerance)
    second = _fit_open(rotated[farthest:] + rotated[:1], tolerance)
    return first[:-1] + second[:-1]


def _orientation(a: Point, b: Point, c: Point) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _edges(ring: Ring) -> tuple[tuple[Point, Point], ...]:
    return tuple(pairwise(ring + ring[:1]))


def _area(ring: Ring) -> float:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in _edges(ring))


def _intersects(a: Point, b: Point, c: Point, d: Point) -> bool:
    if any(
        max(min(a[i], b[i]), min(c[i], d[i])) > min(max(a[i], b[i]), max(c[i], d[i]))
        for i in (0, 1)
    ):
        return False
    return (
        _orientation(a, b, c) * _orientation(a, b, d) <= 0
        and _orientation(c, d, a) * _orientation(c, d, b) <= 0
    )


def _inside(point: Point, ring: Ring) -> bool:
    x, y = point
    return (
        sum(
            (a[1] > y) != (b[1] > y)
            and x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]
            for a, b in _edges(ring)
        )
        % 2
        == 1
    )


def same_topology(original: tuple[Ring, ...], candidate: tuple[Ring, ...]) -> bool:
    if (
        len(original) != len(candidate)
        or sum(map(len, candidate)) > 640
        or any(
            len(b) < 3 or _area(a) * _area(b) <= 0
            for a, b in zip(original, candidate, strict=True)
        )
    ):
        return False
    all_segments = [tuple(_edges(ring)) for ring in candidate]
    for left, parts in enumerate(all_segments):
        for index, (a, b) in enumerate(parts):
            for c, d in parts[index + 2 : len(parts) - (index == 0)]:
                if _intersects(a, b, c, d):
                    return False
            for c, d in chain.from_iterable(all_segments[left + 1 :]):
                if _intersects(a, b, c, d):
                    return False
        for right in range(len(candidate)):
            if left != right and (
                _inside(original[left][0], original[right])
                != _inside(candidate[left][0], candidate[right])
            ):
                return False
    return True
