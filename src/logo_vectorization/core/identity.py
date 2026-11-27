"""Content identity and deterministic ordering without I/O."""

from collections.abc import Callable, Iterable
from hashlib import sha256

from .coordinates import BBox


def document_id(source_digest: str) -> str:
    return f"doc:{source_digest}"


def digest_bytes(content: bytes) -> str:
    return sha256(content).hexdigest()


def page_id(document: str, index: int) -> str:
    return f"{document}:page:{index}"


def component_id(page: str, paint_order: int) -> str:
    return f"{page}:component:{paint_order}"


def instance_id(page: str, ordinal: int) -> str:
    return f"{page}:logo:{ordinal}"


def asset_id(logo: str, strategy: str, svg_digest: str) -> str:
    return f"{logo}:asset:{strategy}:{svg_digest}"


def _same_row(anchor: BBox, candidate: BBox) -> bool:
    _, a_top, _, a_bottom = anchor.root
    _, b_top, _, b_bottom = candidate.root
    overlap = min(a_bottom, b_bottom) - max(a_top, b_top)
    return overlap >= 0.5 * min(a_bottom - a_top, b_bottom - b_top)


def reading_order[T](
    candidates: Iterable[T], bbox: Callable[[T], BBox], stable_key: Callable[[T], str]
) -> tuple[T, ...]:
    """Group by fixed topmost row anchors, then read each row from the left."""
    entries = [(bbox(item), stable_key(item), item) for item in candidates]

    def top_key(entry: tuple[BBox, str, T]) -> tuple[float, float, float, float, str]:
        x0, y0, x1, y1 = entry[0].root
        return y0, x0, y1, x1, entry[1]

    def left_key(entry: tuple[BBox, str, T]) -> tuple[float, float, float, float, str]:
        x0, y0, x1, y1 = entry[0].root
        return x0, y0, x1, y1, entry[1]

    if len({top_key(entry) for entry in entries}) != len(entries):
        raise ValueError("duplicate equivalent reading-order candidates")
    rows: list[list[tuple[BBox, str, T]]] = []
    for entry in sorted(entries, key=top_key):
        for row in rows:
            if _same_row(row[0][0], entry[0]):
                row.append(entry)
                break
        else:
            rows.append([entry])
    return tuple(entry[2] for row in rows for entry in sorted(row, key=left_key))
