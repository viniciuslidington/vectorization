"""Fixed synthetic layouts for the M02 gate. Unit fixtures are kept separately."""

import json
from dataclasses import dataclass

import pymupdf
from PIL import Image, ImageDraw
from test_detection import inspect, png

from logo_vectorization.core import InstanceStatus

_FAMILIES = (
    ((0, 0.45), (0.27, 0), (0.82, 0.12), (1, 0.61), (0.67, 1), (0.12, 0.84)),
    (
        (0, 0.3),
        (0.3, 0.3),
        (0.3, 0),
        (0.7, 0),
        (0.7, 0.3),
        (1, 0.3),
        (1, 0.7),
        (0.7, 0.7),
        (0.7, 1),
        (0.3, 1),
        (0.3, 0.7),
        (0, 0.7),
    ),
    ((0, 0), (1, 0.18), (0.77, 0.71), (0.32, 1), (0, 0.6)),
)


@dataclass(frozen=True)
class Layout:
    name: str
    kind: str
    canvas: tuple[int, int]
    # Each mark has an independently known body box and detached baseline.
    placements: tuple[tuple[int, int, int, int], ...]


_LAYOUTS = (
    Layout(
        "wide-vector",
        "pdf",
        (640, 170),
        ((36, 30, 57, 49), (182, 41, 63, 46), (330, 29, 71, 53), (501, 39, 58, 45)),
    ),
    Layout(
        "portrait-vector",
        "pdf",
        (210, 480),
        ((64, 23, 59, 51), (78, 177, 49, 42), (60, 333, 65, 48)),
    ),
    Layout(
        "grid-vector",
        "pdf",
        (420, 380),
        (
            (44, 27, 57, 47),
            (258, 31, 65, 51),
            (50, 158, 61, 45),
            (265, 161, 52, 54),
            (42, 289, 64, 47),
            (251, 288, 59, 49),
        ),
    ),
    Layout(
        "wide-alpha",
        "alpha",
        (790, 183),
        ((49, 30, 82, 56), (223, 37, 65, 56), (415, 25, 87, 65), (627, 34, 68, 59)),
    ),
    Layout(
        "offset-opaque",
        "opaque",
        (503, 393),
        ((53, 22, 54, 41), (350, 36, 71, 53), (196, 157, 76, 51), (48, 291, 63, 48)),
    ),
    Layout(
        "grid-alpha",
        "alpha",
        (470, 430),
        ((49, 29, 56, 53), (243, 42, 78, 54), (98, 211, 72, 54), (307, 194, 59, 64)),
    ),
)


def fixture(layout):
    width, height = layout.canvas
    expected = []
    with pymupdf.open() as pdf:
        if layout.kind == "pdf":
            page = pdf.new_page(width=width, height=height)
            page.draw_rect(page.rect, color=None, fill=(0.16, 0.19, 0.21))
        else:
            background = (
                (0, 0, 0, 0) if layout.kind == "alpha" else (240, 238, 238, 255)
            )
            image = Image.new("RGBA", layout.canvas, background)
            draw = ImageDraw.Draw(image)
        for index, (x, y, w, h) in enumerate(layout.placements):
            family = _FAMILIES[(index + 1) % len(_FAMILIES)]
            vertices = [(x + round(w * a), y + round(h * b)) for a, b in family]
            bar = (x, y + h + 13, x + w, y + h + 18)
            if layout.kind == "pdf":
                page.draw_polyline(
                    vertices, color=None, fill=(0.90, 0.60, 0.30), closePath=True
                )
                page.draw_rect(bar, color=None, fill=(0.90, 0.60, 0.30))
            else:
                draw.polygon(vertices, fill=(48, 60, 121, 255))
                draw.rectangle(bar, fill=(48, 60, 121, 255))
            right = x + w + (layout.kind != "pdf")
            bottom = bar[3] + (layout.kind != "pdf")
            expected.append((x / width, y / height, right / width, bottom / height))
        data = pdf.tobytes(no_new_id=True) if layout.kind == "pdf" else png(image)
    return data, tuple(expected)


def _area(box):
    return (box[2] - box[0]) * (box[3] - box[1])


def _intersection(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(
        0, min(a[3], b[3]) - max(a[1], b[1])
    )


def _iou(a, b):
    overlap = _intersection(a, b)
    return overlap / (_area(a) + _area(b) - overlap)


def _maximum_matches(expected, actual):
    edges = [
        sorted(
            (index for index, box in enumerate(actual) if _iou(target, box) >= 0.75),
            key=lambda index: (-_iou(target, actual[index]), index),
        )
        for target in expected
    ]
    assigned = {}

    def try_match(target, seen):
        for index in edges[target]:
            if index in seen:
                continue
            seen.add(index)
            if index not in assigned or try_match(assigned[index], seen):
                assigned[index] = target
                return True
        return False

    return sum(try_match(index, set()) for index in range(len(expected)))


def _split_count(primary, secondary):
    return sum(
        sum(
            _intersection(box, candidate) >= 0.2 * min(_area(box), _area(candidate))
            for candidate in secondary
        )
        > 1
        for box in primary
    )


def test_simple_synthetic_acceptance_gate():
    rows = []
    for layout in _LAYOUTS:
        data, expected = fixture(layout)
        _, (result,), _ = inspect(data)
        actual = tuple(
            logo.bbox.root
            for logo in result.instances
            if logo.status == InstanceStatus.DETECTED
        )
        matches = _maximum_matches(expected, actual)
        rows.append(
            {
                "layout": layout.name,
                "tp": matches,
                "fp": len(actual) - matches,
                "fn": len(expected) - matches,
                "exact_count": len(actual) == len(expected),
                "splits": _split_count(expected, actual),
                "merges": _split_count(actual, expected),
            }
        )
    tp, fp, fn = (sum(row[key] for row in rows) for key in ("tp", "fp", "fn"))
    summary = {
        "cases": rows,
        "iou_threshold": 0.75,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": tp / (tp + fp) if tp + fp else 0,
        "recall": tp / (tp + fn),
        "f1": 2 * tp / (2 * tp + fp + fn),
        "exact_count_accuracy": sum(row["exact_count"] for row in rows) / len(rows),
        "splits": sum(row["splits"] for row in rows),
        "merges": sum(row["merges"] for row in rows),
    }
    print(json.dumps(summary, sort_keys=True))
    assert summary["f1"] >= 0.90, summary
