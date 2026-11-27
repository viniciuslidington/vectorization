"""Write a local M03 overlay, source crops and typed routing report."""

import argparse
import json
from collections import Counter
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw

from logo_vectorization.core import BackgroundPolicy, Route, StageError, resolve_config
from logo_vectorization.detection import BaselineDetector
from logo_vectorization.ingestion import IngestionParser, MemoryArtifactStore
from logo_vectorization.isolation import BaselineIsolator


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--margin", type=float, default=0.04)
    parser.add_argument(
        "--background", choices=list(BackgroundPolicy), default="preserve"
    )
    args = parser.parse_args()
    store = MemoryArtifactStore()
    try:
        config = resolve_config(
            {
                "options.isolation.margin": args.margin,
                "options.isolation.background": args.background,
            }
        )
        source = store.add_file(args.source, config=config)
        document = IngestionParser(store).parse_document(source, config)
        detector, isolator = BaselineDetector(store), BaselineIsolator(store)
        detections = tuple(
            detector.detect_logos(page, config) for page in document.pages
        )
        isolated = tuple(
            isolator.isolate_page(page, result, config)
            for page, result in zip(document.pages, detections, strict=True)
        )
    except StageError as error:
        parser.exit(1, error.issue.model_dump_json() + "\n")

    args.output.mkdir(parents=True, exist_ok=True)
    for page, logos in zip(document.pages, isolated, strict=True):
        prefix = f"page-{page.index + 1:02}"
        print(f"{prefix}: {dict(Counter(logo.route.value for logo in logos))}")
        if page.preview is None:
            continue
        preview = store.resolve(page.preview.artifact)
        with Image.open(BytesIO(preview)) as source_image:
            overlay = source_image.convert("RGBA")
        draw = ImageDraw.Draw(overlay)
        to_pixels = page.preview.to_page.inverse()
        for index, logo in enumerate(logos, 1):
            color = "#FFB64A" if logo.route == Route.NEEDS_REVIEW else "#58F0CD"
            box = to_pixels.bounds(logo.bbox).root
            draw.rectangle(box, outline=color, width=2)
            draw.text(
                (box[0] + 5, max(0, box[1] - 15)),
                f"{index} {logo.route.value}",
                fill=color,
                stroke_width=1,
                stroke_fill="#101014",
            )
            if logo.crop:
                (args.output / f"{prefix}-logo-{index:02}-crop.png").write_bytes(
                    store.resolve(logo.crop.artifact)
                )
        overlay.save(args.output / f"{prefix}-isolation.png")
    report = {
        "config_digest": config.digest,
        "detections": [result.model_dump(mode="json") for result in detections],
        "isolated": [
            [logo.model_dump(mode="json") for logo in logos] for logos in isolated
        ],
    }
    (args.output / "isolation.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
