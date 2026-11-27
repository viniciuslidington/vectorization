"""Export local SVG candidates and optionally compare with independent rendering."""

import argparse
import json
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET

import pymupdf
import resvg_py
from PIL import Image

from logo_vectorization.core import (
    BackgroundPolicy,
    BBox,
    IsolatedLogo,
    StageError,
    resolve_config,
)
from logo_vectorization.detection import BaselineDetector
from logo_vectorization.extraction import NativePdfExtractor
from logo_vectorization.ingestion import IngestionParser, MemoryArtifactStore
from logo_vectorization.isolation import BaselineIsolator, PaintRole, read_selection


def render_svg(svg: bytes, width: int, height: int) -> Image.Image:
    root = ET.fromstring(svg)
    root.set("width", str(width))
    root.set("height", str(height))
    root.set("preserveAspectRatio", "none")
    png = resvg_py.svg_to_bytes(
        svg_string=ET.tostring(root, encoding="unicode"), skip_system_fonts=True
    )
    with Image.open(BytesIO(png)) as image:
        return image.convert("RGBA")


def render_pdf(page: pymupdf.Page, box: BBox, width: int, height: int) -> Image.Image:
    x0, y0, x1, y1 = box.root
    clip = pymupdf.Rect(
        x0 * page.rect.width,
        y0 * page.rect.height,
        x1 * page.rect.width,
        y1 * page.rect.height,
    )
    sx, sy = width / clip.width, height / clip.height
    matrix = pymupdf.Matrix(sx, 0, 0, sy, -clip.x0 * sx, -clip.y0 * sy)
    pix = page.get_pixmap(matrix=matrix, clip=clip, alpha=True, annots=False)
    with Image.open(BytesIO(pix.tobytes("png"))) as image:
        return image.convert("RGBA").crop(
            (-pix.x, -pix.y, width - pix.x, height - pix.y)
        )


def _ssim(reference: Image.Image, candidate: Image.Image) -> float:
    """Mean non-overlapping 8x8 block SSIM over composited RGB channels."""
    sums = []
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    backdrop = Image.new("RGBA", reference.size, (0, 0, 0, 255))
    left = Image.alpha_composite(backdrop, reference).convert("RGB")
    right = Image.alpha_composite(backdrop, candidate).convert("RGB")
    for y in range(0, reference.height, 8):
        for x in range(0, reference.width, 8):
            box = (x, y, min(x + 8, reference.width), min(y + 8, reference.height))
            for a, b in zip(
                left.crop(box).split(), right.crop(box).split(), strict=True
            ):
                p, q = a.tobytes(), b.tobytes()
                n = len(p)
                u, v = sum(p) / n, sum(q) / n
                va = sum(point * point for point in p) / n - u * u
                vb = sum(point * point for point in q) / n - v * v
                cov = sum(i * j for i, j in zip(p, q, strict=True)) / n - u * v
                sums.append(
                    (2 * u * v + c1)
                    * (2 * cov + c2)
                    / ((u * u + v * v + c1) * (va + vb + c2))
                )
    return sum(sums) / len(sums)


def _foreground_iou(
    reference: Image.Image,
    candidate: Image.Image,
    background: tuple[int, int, int] | None,
) -> float | None:
    def foreground(pixel: tuple[int, ...]) -> bool:
        if pixel[3] < 128:
            return False
        if background is None:
            return True
        return (
            max(
                abs(channel - base)
                for channel, base in zip(pixel[:3], background, strict=True)
            )
            > 24
        )

    intersection = union = 0
    for a, b in zip(
        reference.get_flattened_data(), candidate.get_flattened_data(), strict=True
    ):
        p, q = foreground(a), foreground(b)
        intersection += p and q
        union += p or q
    return intersection / union if union else None


def _compare(
    page: pymupdf.Page,
    logo: IsolatedLogo,
    candidate: Image.Image,
    background: tuple[int, int, int] | None,
    output: Path,
) -> dict[str, float | str | None]:
    if any(
        paint.role == PaintRole.REMOVED_BACKDROP
        for paint in read_selection(logo).paints
    ):
        return {"reference": "unavailable_for_modified_backdrop"}
    original = render_pdf(page, logo.bbox, *candidate.size)
    original.save(output)
    return {
        "reference": "original_pdf_region",
        "block_ssim_rgb": _ssim(original, candidate),
        "foreground_iou_proxy": _foreground_iou(original, candidate, background),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--background", choices=[p.value for p in BackgroundPolicy], default="preserve"
    )
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    store = MemoryArtifactStore()
    try:
        config = resolve_config({"options.isolation.background": args.background})
        source = store.add_file(args.source, config=config)
        document = IngestionParser(store).parse_document(source, config)
    except StageError as error:
        parser.exit(1, error.issue.model_dump_json() + "\n")
    args.output.mkdir(parents=True, exist_ok=True)
    detector, isolator, extractor = (
        BaselineDetector(store),
        BaselineIsolator(store),
        NativePdfExtractor(store),
    )
    entries = []
    reference = (
        pymupdf.open(stream=store.resolve(source.artifact), filetype="pdf")
        if args.verify and document.source_format.value == "pdf"
        else None
    )
    try:
        for page in document.pages:
            found = detector.detect_logos(page, config)
            print(
                f"page-{page.index + 1:02}: {found.status.value} ({len(found.instances)} candidates)"
            )
            logos = isolator.isolate_page(page, found, config)
            for index, logo in enumerate(logos, 1):
                stem = f"page-{page.index + 1:02}-logo-{index:02}"
                entry = {"instance": logo.logo_id, "route": logo.route.value}
                entries.append(entry)
                try:
                    asset = extractor.extract_vector(logo, config)
                except StageError as error:
                    entry["issue"] = error.issue.model_dump(mode="json")
                    continue
                svg = store.resolve(asset.svg)
                (args.output / f"{stem}.svg").write_bytes(svg)
                entry["asset"] = asset.model_dump(mode="json")
                if reference is not None:
                    _, _, width, height = asset.view_box.root
                    scale = 960 / max(width, height)
                    candidate = render_svg(
                        svg, max(1, round(width * scale)), max(1, round(height * scale))
                    )
                    candidate.save(args.output / f"{stem}-svg.png")
                    rgb = next(
                        (
                            bg.srgb
                            for bg in page.backgrounds
                            if bg.srgb is not None and bg.alpha == 1
                        ),
                        None,
                    )
                    background = (
                        (round(rgb[0] * 255), round(rgb[1] * 255), round(rgb[2] * 255))
                        if rgb
                        else None
                    )
                    entry["metrics"] = _compare(
                        reference[page.index],
                        logo,
                        candidate,
                        background,
                        args.output / f"{stem}-pdf.png",
                    )
    finally:
        if reference is not None:
            reference.close()
    target = args.output / "extraction.json"
    target.write_text(
        json.dumps({"config_digest": config.digest, "entries": entries}, indent=2)
        + "\n",
        encoding="utf-8",
    )
    print(f"{sum('asset' in entry for entry in entries)} SVG candidates")


if __name__ == "__main__":
    main()
