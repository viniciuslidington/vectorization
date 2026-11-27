"""Run the local raster pipeline and inspect editable M05 candidates."""

import argparse
import json
from dataclasses import asdict
from importlib.metadata import version
from io import BytesIO
from math import isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from inspect_extraction import _foreground_iou, _ssim, render_svg
from PIL import Image

from logo_vectorization._publication import publish_directory
from logo_vectorization.core import (
    Bounds,
    Config,
    Document,
    EvaluationReference,
    EvaluationSettings,
    Producer,
    ReferenceKind,
    Route,
    StageError,
    resolve_config,
)
from logo_vectorization.detection import BaselineDetector
from logo_vectorization.ingestion import IngestionParser, MemoryArtifactStore
from logo_vectorization.isolation import BaselineIsolator
from logo_vectorization.tracing import VTracerRasterTracer


def _trace(
    document: Document,
    store: MemoryArtifactStore,
    config: Config,
    output: Path,
    *,
    verify: bool,
    refine: bool,
) -> int:
    detector = BaselineDetector(store)
    isolator = BaselineIsolator(store)
    tracer = VTracerRasterTracer(store)
    entries = []
    for page in document.pages:
        detections = detector.detect_logos(page, config)
        print(
            f"page-{page.index + 1:02}: {detections.status.value} ({len(detections.instances)} candidates)"
        )
        for index, isolated in enumerate(
            isolator.isolate_page(page, detections, config), 1
        ):
            stem = f"page-{page.index + 1:02}-logo-{index:02}"
            entry = {"logo_id": isolated.logo_id, "route": isolated.route.value}
            entries.append(entry)
            if isolated.route != Route.RASTER_TRACING:
                entry["issues"] = [
                    issue.model_dump(mode="json") for issue in isolated.issues
                ]
                continue
            start = perf_counter()
            try:
                asset = tracer.trace_raster(isolated, config)
            except StageError as error:
                entry["issue"] = error.issue.model_dump(mode="json")
                continue
            entry["elapsed_ms"] = (perf_counter() - start) * 1000
            entry["asset"] = asset.model_dump(mode="json")
            entry["status"] = "needs_review" if asset.issues else "candidate"
            svg = store.resolve(asset.svg)
            (output / f"{stem}.svg").write_bytes(svg)
            crop = isolated.crop
            assert crop is not None
            raw = store.resolve(crop.artifact)
            (output / f"{stem}-raw.png").write_bytes(raw)
            if refine:
                from logo_vectorization.geometry import PolygonRefiner

                reference = EvaluationReference(
                    logo_id=isolated.logo_id,
                    source_ref=isolated.source_ref,
                    raster=crop,
                    mask=isolated.mask,
                    bbox=isolated.bbox,
                    local_to_page=isolated.local_to_page,
                    background=isolated.background,
                    kind=ReferenceKind.PROXY,
                    settings=EvaluationSettings(
                        renderer=Producer(name="resvg", version=version("resvg-py")),
                        width=crop.width,
                        height=crop.height,
                    ),
                )
                fit = PolygonRefiner(store).refine_with_report(asset, reference, config)
                refinement = {
                    "status": fit.status,
                    "paths": [asdict(path) for path in fit.paths],
                    "baseline_iou": fit.baseline_iou,
                    "candidate_iou": fit.candidate_iou,
                    "baseline_error": fit.baseline_error,
                    "candidate_error": fit.candidate_error,
                }
                entry["refinement"] = refinement
                if fit.asset != asset:
                    refined = store.resolve(fit.asset.svg)
                    variant = f"{stem}-{fit.asset.svg.sha256}-refined"
                    svg_file = f"{variant}.svg"
                    (output / svg_file).write_bytes(refined)
                    refinement["svg_file"] = svg_file
                    if verify:
                        preview_file = f"{variant}.png"
                        render_svg(refined, crop.width, crop.height).save(
                            output / preview_file
                        )
                        refinement["preview_file"] = preview_file
            if not verify:
                continue
            with Image.open(BytesIO(raw)) as image:
                reference = image.convert("RGBA")
                has_icc = bool(image.info.get("icc_profile"))
            candidate = render_svg(svg, *reference.size)
            candidate.save(output / f"{stem}-svg.png")
            placement = crop.to_page.bounds(
                Bounds((0, 0, crop.width, crop.height))
            ).root
            if has_icc or not all(
                isclose(actual, intended, rel_tol=0, abs_tol=1e-8)
                for actual, intended in zip(placement, isolated.bbox.root, strict=True)
            ):
                entry["metrics"] = {"reference": "requires_color_or_canvas_alignment"}
                continue
            rgb = next(
                (bg.srgb for bg in page.backgrounds if bg.alpha == 1 and bg.srgb), None
            )
            background = (
                (round(rgb[0] * 255), round(rgb[1] * 255), round(rgb[2] * 255))
                if rgb
                else None
            )
            has_alpha = reference.getchannel("A").getextrema()[0] < 255
            equal = reference.tobytes() == candidate.tobytes()
            has_opaque = reference.getchannel("A").histogram()[255] > 0
            entry["metrics"] = {
                "reference": "unaltered_srgb_crop",
                "block_ssim_rgb": _ssim(reference, candidate),
                "foreground_iou_proxy": _foreground_iou(
                    reference, candidate, background
                )
                if has_alpha or background
                else None,
                "exact_rgba": equal,
                "median_delta_e00_opaque_if_exact": 0.0
                if equal and has_opaque
                else None,
            }
    (output / "tracing.json").write_text(
        json.dumps({"config_digest": config.digest, "entries": entries}, indent=2)
        + "\n",
        encoding="utf-8",
    )
    return sum("asset" in entry for entry in entries)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path, help="new diagnostic output directory")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--refine", action="store_true")
    args = parser.parse_args()
    output = args.output.absolute()
    if output.exists() or output.is_symlink():
        parser.exit(2, "Choose a new diagnostic output directory.\n")
    if not args.source.is_file():
        parser.exit(2, "Choose a regular input file.\n")

    store = MemoryArtifactStore()
    config = resolve_config()
    try:
        source = store.add_file(args.source, config=config)
        document = IngestionParser(store).parse_document(source, config)
        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".logo-tracing-", dir=output.parent) as folder:
            staging = Path(folder)
            count = _trace(
                document, store, config, staging, verify=args.verify, refine=args.refine
            )
            publish_directory(staging, output, marker="tracing.json")
    except StageError as error:
        parser.exit(1, error.issue.model_dump_json() + "\n")
    except (FileExistsError, NotADirectoryError):
        parser.exit(2, "Choose a new diagnostic output directory.\n")
    except OSError:
        parser.exit(1, "Could not publish diagnostic output.\n")
    print(f"{count} raster SVG candidates")


if __name__ == "__main__":
    main()
