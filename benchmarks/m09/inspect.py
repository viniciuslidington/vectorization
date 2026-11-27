"""Compare experimental M09 detections on one local PNG, JPEG, or WebP."""

import argparse
import json
import sys
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import asdict
from io import BytesIO
from math import ceil, floor
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from PIL import Image, ImageDraw

from logo_vectorization.core import (
    Config,
    ErrorCode,
    InstanceStatus,
    Issue,
    RasterRef,
    Scope,
    SourceFormat,
    Stage,
    StageError,
    resolve_config,
)
from logo_vectorization.detection import BaselineDetector
from logo_vectorization.ingestion import IngestionParser, MemoryArtifactStore

from .attachment_review import SETTINGS as ATTACHMENT_SETTINGS
from .comparison import (
    INSPECTION_METHODS,
    MethodResult,
    compare_method,
    write_attachment_masks,
)
from .experiment import EDGE_SETTINGS, SETTINGS, Method

_LABELS: dict[Method, str] = {
    "baseline": "M02 original preview",
    "plane-edges": "M09 boundary filter",
    "plane-edges-guarded": "M09 attachment review",
}
_HEADER = 48
_GAP = 8
_DETECTED = "#14af85"
_REVIEW = "#ffad28"


def _issue(code: ErrorCode, stage: Stage) -> StageError:
    return StageError(Issue.create(code, Scope.DOCUMENT, stage))


def _backdrop(source: Image.Image) -> Image.Image:
    source.thumbnail((960, 960), Image.Resampling.LANCZOS)
    width, height = source.size
    base = Image.new("RGBA", source.size, "#eeeeee")
    draw = ImageDraw.Draw(base)
    tile = 16
    for top in range(0, height, tile):
        start = (top // tile % 2) * tile
        for left in range(start, width, tile * 2):
            draw.rectangle((left, top, left + tile - 1, top + tile - 1), fill="#d6d6d6")
    return Image.alpha_composite(base, source).convert("RGB")


def _draw_comparison(
    source: Image.Image,
    preview: RasterRef,
    attempts: Mapping[Method, MethodResult],
) -> Image.Image:
    base = _backdrop(source.copy())
    width, height = base.size
    panel_width = max(216, width)
    compare = Image.new(
        "RGB",
        (len(attempts) * panel_width + (len(attempts) - 1) * _GAP, height + _HEADER),
        "#182328",
    )
    to_preview = preview.to_page.inverse()
    sx = width / preview.width
    sy = height / preview.height
    for column, (method, attempt) in enumerate(attempts.items()):
        offset = column * (panel_width + _GAP)
        panel = base.copy()
        boxes = ImageDraw.Draw(panel)
        detections = attempt.detections.instances
        confirmed = sum(logo.status == InstanceStatus.DETECTED for logo in detections)
        pending = len(detections) - confirmed
        for ordinal, logo in enumerate(detections, 1):
            x0, y0, x1, y1 = to_preview.bounds(logo.bbox).root
            box = (
                max(0, min(width - 1, floor(x0 * sx))),
                max(0, min(height - 1, floor(y0 * sy))),
                max(0, min(width - 1, ceil(x1 * sx) - 1)),
                max(0, min(height - 1, ceil(y1 * sy) - 1)),
            )
            color = _DETECTED if logo.status == InstanceStatus.DETECTED else _REVIEW
            boxes.rectangle(box, outline="#10161a", width=3)
            boxes.rectangle(box, outline=color, width=1)
            boxes.text(
                (box[0] + 2, box[1] + 1),
                str(ordinal),
                fill=color,
                stroke_width=1,
                stroke_fill="#10161a",
            )
        compare.paste(panel, (offset + (panel_width - width) // 2, _HEADER))
        header = Image.new("RGB", (panel_width, _HEADER), "#182328")
        heading = ImageDraw.Draw(header)
        heading.text((5, 6), _LABELS[method], fill="white")
        heading.text(
            (5, 25),
            f"{attempt.detections.status.value} | {confirmed} detected / {pending} review",
            fill="#e5ecef",
        )
        compare.paste(header, (offset, 0))
    return compare


def _publish(staging: Path, output: Path) -> None:
    output.mkdir(mode=0o700)
    published = []
    try:
        for entry in sorted(
            staging.iterdir(),
            key=lambda path: (path.name == "comparison.json", path.name),
        ):
            target = output / entry.name
            target.hardlink_to(entry)
            published.append(target)
    except OSError:
        for target in reversed(published):
            with suppress(OSError):
                target.unlink()
        with suppress(OSError):
            output.rmdir()
        raise


def inspect_file(source: Path, output: Path, config: Config) -> dict[str, Any]:
    if output.exists() or output.is_symlink():
        raise _issue(ErrorCode.INVALID_INPUT, Stage.EXPORT)
    if not source.is_file():
        raise _issue(ErrorCode.INVALID_INPUT, Stage.INGESTION)
    store = MemoryArtifactStore()
    request = store.add_file(source, config=config)
    if request.declared_format not in {
        SourceFormat.PNG,
        SourceFormat.JPEG,
        SourceFormat.WEBP,
    }:
        raise _issue(ErrorCode.UNSUPPORTED_FEATURE, Stage.INGESTION)
    document = IngestionParser(store).parse_document(request, config)
    (page,) = document.pages
    preview = page.preview
    if preview is None:
        raise _issue(ErrorCode.UNSUPPORTED_FEATURE, Stage.INGESTION)
    detector = BaselineDetector(store)
    attempts = {
        method: compare_method(method, page, config, store, detector)
        for method in INSPECTION_METHODS
    }
    source_preview = store.resolve(preview.artifact)

    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".m09-inspection-", dir=output.parent) as folder:
        staging = Path(folder)
        (staging / "source-preview.png").write_bytes(source_preview)
        with Image.open(BytesIO(source_preview), formats=["PNG"]) as decoded:
            _draw_comparison(decoded.convert("RGBA"), preview, attempts).save(
                staging / "comparison.png"
            )

        edge_view = attempts["plane-edges"]
        edge_preview = None
        if edge_view.reason == "applied":
            evidence = edge_view.view.preview
            assert evidence is not None
            (staging / "edge-preview.png").write_bytes(store.resolve(evidence.artifact))
            edge_preview = {
                "file": "edge-preview.png",
                "raster": evidence.model_dump(mode="json"),
            }
        methods = {}
        for method, attempt in attempts.items():
            instances = attempt.detections.instances
            confirmed = sum(
                logo.status == InstanceStatus.DETECTED for logo in instances
            )
            methods[method] = {
                "reason": attempt.reason,
                "confirmed_count": confirmed,
                "review_count": len(instances) - confirmed,
                "edge_preview": "edge-preview.png"
                if method != "baseline" and attempt.reason == "applied"
                else None,
                "detection": attempt.detections.model_dump(mode="json"),
                "attachment_review_ids": attempt.reviewed_ids,
                "attachment_review_masks": write_attachment_masks(
                    staging, attempt, store
                ),
            }

        report = {
            "format": 1,
            "source": {
                "format": document.source_format.value,
                "sha256": document.sha256,
            },
            "config_digest": config.digest,
            "plane_settings": asdict(SETTINGS),
            "edge_settings": asdict(EDGE_SETTINGS),
            "attachment_settings": asdict(ATTACHMENT_SETTINGS),
            "preview": {
                "file": "source-preview.png",
                "raster": preview.model_dump(mode="json"),
            },
            "comparison": "comparison.png",
            "edge_preview": edge_preview,
            "method_order": INSPECTION_METHODS,
            "methods": methods,
        }
        (staging / "comparison.json").write_text(
            json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        try:
            _publish(staging, output)
        except FileExistsError:
            raise _issue(ErrorCode.INVALID_INPUT, Stage.EXPORT) from None
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="new directory for comparison artifacts",
    )
    args = parser.parse_args(argv)
    try:
        report = inspect_file(args.source, args.output, resolve_config())
    except StageError as error:
        print(error.issue.model_dump_json(), file=sys.stderr)
        if error.issue.code in {
            ErrorCode.INVALID_INPUT,
            ErrorCode.UNSUPPORTED_FEATURE,
            ErrorCode.LIMIT_EXCEEDED,
        }:
            return 2
        return 1
    except (OSError, ValueError):
        print(
            _issue(ErrorCode.INTERNAL_ERROR, Stage.PIPELINE).issue.model_dump_json(),
            file=sys.stderr,
        )
        return 1
    for method in report["method_order"]:
        result = report["methods"][method]
        print(
            f"{method}: {result['detection']['status']} "
            f"({result['confirmed_count']} detected, {result['review_count']} review)"
        )
    print("Artifacts: comparison.png, comparison.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
