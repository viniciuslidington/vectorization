"""Write local M02 instance boxes, masks and outcomes for an input document."""

import argparse
import json
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw

from logo_vectorization.core import InstanceStatus, StageError, resolve_config
from logo_vectorization.detection import BaselineDetector
from logo_vectorization.ingestion import IngestionParser, MemoryArtifactStore


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    config = resolve_config()
    store = MemoryArtifactStore()
    try:
        source = store.add_file(args.source, config=config)
        document = IngestionParser(store).parse_document(source, config)
    except StageError as error:
        parser.exit(1, error.issue.model_dump_json() + "\n")

    args.output.mkdir(parents=True, exist_ok=True)
    detector = BaselineDetector(store)
    detections = [detector.detect_logos(page, config) for page in document.pages]
    for page, result in zip(document.pages, detections, strict=True):
        prefix = f"page-{page.index + 1:02}"
        print(f"{prefix}: {result.status.value}, {len(result.instances)} candidates")
        if page.preview is None:
            continue
        preview = store.resolve(page.preview.artifact)
        (args.output / f"{prefix}.png").write_bytes(preview)
        with Image.open(BytesIO(preview)) as source_image:
            image = source_image.convert("RGBA")
        draw = ImageDraw.Draw(image)
        to_pixels = page.preview.to_page.inverse()
        for index, logo in enumerate(result.instances, 1):
            color = "#58F0CD" if logo.status == InstanceStatus.DETECTED else "#FFB64A"
            box = to_pixels.bounds(logo.bbox).root
            draw.rectangle(box, outline=color, width=2)
            draw.text(
                (box[0] + 4, max(0, box[1] - 13)),
                str(index),
                fill=color,
                stroke_width=1,
                stroke_fill="#101014",
            )
            if logo.mask:
                (args.output / f"{prefix}-logo-{index:02}-mask.png").write_bytes(
                    store.resolve(logo.mask.artifact)
                )
        image.save(args.output / f"{prefix}-instances.png")
    report = {
        "document": document.model_dump(mode="json"),
        "detections": [result.model_dump(mode="json") for result in detections],
    }
    (args.output / "detection.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
