"""Use local OCR geometry as grouping evidence on synthetic tagline controls."""

import csv
from collections import defaultdict
from io import BytesIO, StringIO
from pathlib import Path
from subprocess import run

from PIL import Image, ImageDraw, ImageFont

from logo_vectorization.core import BBox

from .fixtures import Annotation, Family, Fixture
from .model_detection import pixel_box

SOURCE_SIZE = (640, 320)
MIN_CONFIDENCE = 55.0
MAX_VERTICAL_GAP = 0.095
MIN_HORIZONTAL_OVERLAP = 0.55


def union(boxes: tuple[BBox, ...]) -> BBox:
    return BBox(
        (
            min(box.root[0] for box in boxes),
            min(box.root[1] for box in boxes),
            max(box.root[2] for box in boxes),
            max(box.root[3] for box in boxes),
        )
    )


def detect_lines(binary: Path, tessdata: Path, image: Image.Image) -> tuple[BBox, ...]:
    raw = BytesIO()
    image.save(raw, "PNG")
    result = run(
        [
            str(binary),
            "stdin",
            "stdout",
            "--tessdata-dir",
            str(tessdata),
            "-l",
            "eng",
            "--oem",
            "1",
            "--psm",
            "11",
            "tsv",
        ],
        env={"OMP_THREAD_LIMIT": "1"},
        input=raw.getvalue(),
        capture_output=True,
        timeout=10,
        check=True,
    )
    by_line = defaultdict(list)
    for row in csv.DictReader(StringIO(result.stdout.decode()), delimiter="\t"):
        if (
            row["level"] != "5"
            or not row["text"].strip()
            or float(row["conf"]) < MIN_CONFIDENCE
        ):
            continue
        x, y, width, height = (
            int(row[key]) for key in ("left", "top", "width", "height")
        )
        box = pixel_box((x, y, x + width, y + height), image.size)
        if box is not None:
            by_line[
                tuple(
                    row[key] for key in ("page_num", "block_num", "par_num", "line_num")
                )
            ].append(box)
    return tuple(union(tuple(words)) for words in by_line.values())


def attach_lines(
    boxes: tuple[BBox, ...], lines: tuple[BBox, ...]
) -> tuple[tuple[BBox, ...], tuple[tuple[int, int], ...]]:
    changes = []
    additions = defaultdict(list)
    for line_index, line in enumerate(lines):
        left, top, right, bottom = line.root
        # An already-owned line supplies no new evidence.
        if any(
            a <= left and b <= top and right <= c and bottom <= d
            for a, b, c, d in (box.root for box in boxes)
        ):
            continue
        matches = []
        for i, box in enumerate(boxes):
            a, b, c, d = box.root
            overlap = min(c, right) - max(a, left)
            if (
                0 < top - d <= MAX_VERTICAL_GAP
                and overlap >= MIN_HORIZONTAL_OVERLAP * (right - left)
                and bottom - top <= (d - b) * 0.35
            ):
                matches.append(i)
        if len(matches) == 1:
            [index] = matches
            changes.append((index, line_index))
            additions[index].append(line)
    return (
        tuple(union((box, *additions[index])) for index, box in enumerate(boxes)),
        tuple(changes),
    )


def tagline_fixtures() -> tuple[Fixture, ...]:
    cases = []
    font = ImageFont.load_default(size=23)
    for index, wording in enumerate(("NARROW STUDIO", "OPEN FORM", "STATIC FIELD")):
        name = f"ocr-sheet-{index + 1}"
        family = Family(name, "ocr", "text-control", (30, 51, 89))
        left = 94 + 13 * index
        for variant, center, line_y, part_of_logo in (
            ("detached", left + 86, 174, True),
            ("distant-label", left + 86, 257, False),
            ("nearby-caption", left + 86, 174, False),
            ("offset-label", 476, 174, False),
        ):
            image = Image.new("RGB", SOURCE_SIZE, (251, 248, 240))
            mark = Image.new("L", SOURCE_SIZE)
            symbol = ImageDraw.Draw(mark)
            if index == 0:
                symbol.polygon(
                    [(left, 148), (left + 48, 55), (left + 145, 55), (left + 172, 148)],
                    fill=255,
                )
            elif index == 1:
                symbol.rounded_rectangle(
                    (left, 55, left + 172, 148), radius=30, fill=255
                )
                symbol.ellipse((left + 40, 74, left + 101, 129), fill=0)
            else:
                symbol.polygon(
                    [
                        (left, 56),
                        (left + 52, 144),
                        (left + 94, 93),
                        (left + 170, 148),
                        (left + 172, 56),
                    ],
                    fill=255,
                )
            image.paste((30, 51, 89), mask=mark)
            label = Image.new("L", SOURCE_SIZE)
            ImageDraw.Draw(label).text(
                (center, line_y), wording, anchor="mt", font=font, fill=255
            )
            image.paste((30, 51, 89), mask=label)
            if part_of_logo:
                mark.paste(
                    255, mask=label.point(lambda alpha: 255 if alpha >= 128 else 0)
                )
            bounds = mark.getbbox()
            assert bounds is not None
            box = pixel_box(bounds, SOURCE_SIZE)
            assert box is not None
            content = BytesIO()
            image.save(content, "PNG")
            cases.append(
                Fixture(
                    family,
                    variant,
                    "hard",
                    content.getvalue(),
                    "png",
                    (Annotation(box, mark, False, part_of_logo),),
                    SOURCE_SIZE,
                )
            )
    return tuple(cases)
