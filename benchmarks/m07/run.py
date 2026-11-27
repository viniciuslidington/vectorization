"""Generate original fixtures and run the local M07 reproducibility benchmark."""

import argparse
import json
import multiprocessing
import platform
import random
import resource
from collections import Counter
from dataclasses import asdict, dataclass
from importlib.metadata import version
from io import BytesIO
from multiprocessing.connection import Connection
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import perf_counter
from typing import Any

import numpy as np
from PIL import Image

from logo_vectorization.core import (
    ArtifactRef,
    BackgroundPolicy,
    BBox,
    Bounds,
    Config,
    EvaluationReference,
    EvaluationSettings,
    Frame,
    InstanceStatus,
    LogoInstance,
    Producer,
    RasterRef,
    ReferenceKind,
    StageError,
    Strategy,
    VectorAsset,
    resolve_config,
)
from logo_vectorization.core.coordinates import local_to_page
from logo_vectorization.core.identity import asset_id, digest_bytes, instance_id
from logo_vectorization.detection import BaselineDetector
from logo_vectorization.evaluation import (
    RENDERER,
    RasterQualityEvaluator,
    score_detection,
)
from logo_vectorization.evaluation._svg import inspect_svg, render_svg
from logo_vectorization.geometry import PolygonRefiner
from logo_vectorization.ingestion import IngestionParser, MemoryArtifactStore
from logo_vectorization.isolation import BaselineIsolator
from logo_vectorization.tracing import VTracerRasterTracer

EDGE = 96
CANVAS = BBox((0, 0, 1, 1))
BOUNDS = Bounds((0, 0, EDGE, EDGE))
ANNOTATION_VERSION = 1
SIMPLE_F1_FLOOR = 0.90
BENCHMARK = Producer(name="synthetic-m07", version="1")
INK = "#274ba6"
PAPER = (255, 255, 255, 255)


@dataclass(frozen=True)
class Family:
    name: str
    split: str
    path: str
    holes: int


# Identity and split are chosen once, before variant generation.
FAMILIES = (
    Family("square-ring", "dev", "M12 12H84V84H12Z M31 31H65V65H31Z", 1),
    Family("chevron", "dev", "M12 12H35L84 48L35 84H12L60 48Z", 0),
    Family(
        "diamond-ring",
        "held-out",
        "M48 12L84 48L48 84L12 48Z M48 34L62 48L48 62L34 48Z",
        1,
    ),
    Family("stepped-mark", "held-out", "M12 12H84V38H58V63H84V84H12V57H36V37H12Z", 0),
)
VARIANTS = ("alpha", "low-resolution", "jpeg", "noise", "pixel-grid")


def _draw(family: Family, variant: str = "identity") -> bytes:
    path = family.path
    fill = INK
    extra = ""
    if variant == "wrong-color":
        fill = "#d12521"
    if variant == "deleted-hole":
        path = path.split(" M")[0]
    if variant == "clipped":
        extra = (
            '<defs><clipPath id="crop"><rect width="54" height="96"/></clipPath></defs>'
        )
    clip = ' clip-path="url(#crop)"' if variant == "clipped" else ""
    if variant == "blank":
        shape = ""
    elif variant == "background-only":
        shape = '<rect width="96" height="96" fill="white"/>'
    else:
        shape = f'<path d="{path}" fill-rule="evenodd" fill="{fill}"{clip}/>'
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96">{extra}{shape}</svg>'.encode()


def _render(svg: bytes, size: int = EDGE) -> Image.Image:
    root, _ = inspect_svg(svg)
    return render_svg(root, (size, size))


def _encode(image: Image.Image, format_: str = "PNG") -> bytes:
    stream = BytesIO()
    if format_ == "JPEG":
        image.convert("RGB").save(stream, format_, quality=60, subsampling=2)
    else:
        image.save(stream, format_)
    return stream.getvalue()


def _artifact(
    store: MemoryArtifactStore, name: str, content: bytes, mime: str
) -> ArtifactRef:
    artifact = ArtifactRef(
        key=f"benchmark/{name}",
        content_type=mime,
        sha256=digest_bytes(content),
        size_bytes=len(content),
    )
    store.publish({artifact: content})
    return artifact


def _raster(store: MemoryArtifactStore, name: str, image: Image.Image) -> RasterRef:
    return RasterRef(
        artifact=_artifact(store, name, _encode(image), "image/png"),
        width=image.width,
        height=image.height,
        to_page=local_to_page(Frame.CROP_PIXELS, Bounds((0, 0, *image.size)), CANVAS),
    )


def _dump(path: Path, data: Any) -> None:
    payload = json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n"
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as temp:
        temporary = Path(temp.name)
        try:
            temp.write(payload)
            temp.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def _quality(
    out: Path,
    family: Family,
    variant: str,
    reference: Image.Image,
    mask: Image.Image,
    source: Image.Image,
    config: Config,
) -> dict[str, Any]:
    store = MemoryArtifactStore()
    file = "input.jpg" if variant == "jpeg" else "input.png"
    raw = _encode(source, "JPEG" if variant == "jpeg" else "PNG")
    (out / file).write_bytes(raw)
    input_ref = store.add_source(raw, config=config)
    mask_ref = _raster(store, "mask.png", mask)
    reference_raster = _raster(store, "reference.png", reference)
    for raster in (mask_ref, reference_raster):
        (out / Path(raster.artifact.key).name).write_bytes(
            store.resolve(raster.artifact)
        )
    evaluation = EvaluationReference(
        logo_id=family.name,
        raster=reference_raster,
        mask=mask_ref,
        bbox=CANVAS,
        local_to_page=local_to_page(Frame.SVG_LOCAL, BOUNDS, CANVAS),
        background=BackgroundPolicy.PRESERVE,
        kind=ReferenceKind.GROUND_TRUTH,
        settings=EvaluationSettings(renderer=RENDERER, width=EDGE, height=EDGE),
    )
    data: dict[str, Any] = {
        "expected_holes": family.holes,
    }
    evaluator = RasterQualityEvaluator(store)
    crop = None
    if variant in VARIANTS:
        try:
            (page,) = IngestionParser(store).parse_document(input_ref, config).pages
            (component,) = page.components
            instance = LogoInstance(
                id=instance_id(page.id, 0),
                page_id=page.id,
                bbox=CANVAS,
                component_ids=(component.id,),
                method=BENCHMARK,
                status=InstanceStatus.DETECTED,
            )
            isolated = BaselineIsolator(store).isolate_logo(page, instance, config)
            crop = isolated.crop
            assert isolated.bbox == CANVAS and crop is not None
            evaluation = EvaluationReference(
                logo_id=isolated.logo_id,
                source_ref=isolated.source_ref,
                raster=reference_raster,
                mask=mask_ref,
                bbox=isolated.bbox,
                local_to_page=isolated.local_to_page,
                background=isolated.background,
                kind=ReferenceKind.GROUND_TRUTH,
                settings=evaluation.settings,
            )
            start = perf_counter()
            asset = VTracerRasterTracer(store).trace_raster(isolated, config)
            data["trace_ms"] = (perf_counter() - start) * 1000
        except StageError as error:
            data["trace_issue"] = error.issue.model_dump(mode="json")
            data["reference"] = evaluation.model_dump(mode="json")
            return data
    else:
        svg = _artifact(store, "candidate.svg", _draw(family, variant), "image/svg+xml")
        strategy = (
            Strategy.NATIVE_EXTRACTION
            if variant == "identity"
            else Strategy.RASTER_TRACING
        )
        asset = VectorAsset(
            id=asset_id(family.name, strategy, svg.sha256),
            logo_id=family.name,
            strategy=strategy,
            svg=svg,
            view_box=BOUNDS,
            producer=BENCHMARK,
        )
    data["reference"] = evaluation.model_dump(mode="json")
    data["asset"] = asset.model_dump(mode="json")
    (out / "candidate.svg").write_bytes(store.resolve(asset.svg))
    trials = []
    for _ in range(4):
        start = perf_counter()
        report = evaluator.evaluate(asset, evaluation, config)
        trials.append((perf_counter() - start) * 1000)
    data.update(
        report=report.model_dump(mode="json"),
        evaluation_ms={"first": trials[0], "warm": trials[1:]},
    )
    if variant == "pixel-grid":
        assert crop is not None
        # M06's guard takes the untouched crop as a proxy. Evaluate its result against the same authored ground truth.
        proxy = evaluation.model_copy(
            update={"raster": crop, "mask": None, "kind": ReferenceKind.PROXY}
        )
        refinement = PolygonRefiner(store).refine_with_report(asset, proxy, config)
        data["refinement_status"] = refinement.status
        if refinement.asset != asset:
            (out / "refined.svg").write_bytes(store.resolve(refinement.asset.svg))
            data["refined_asset"] = refinement.asset.model_dump(mode="json")
            data["refined_report"] = evaluator.evaluate(
                refinement.asset, evaluation, config
            ).model_dump(mode="json")
    return data


def _detection(
    out: Path,
    family: Family,
    master: Image.Image,
    variant: str,
    rng: random.Random,
    config: Config,
) -> dict[str, Any]:
    size = (320, 240)
    page = Image.new("RGBA", size, (0, 0, 0, 0) if variant == "alpha" else PAPER)
    positions = (
        [(24, 20), (184, 112)]
        if variant == "alpha"
        else [(20, 25), (172, 18), (94, 118)]
    )
    boxes = []
    for x, y in positions:
        x, y = x + rng.randrange(8), y + rng.randrange(8)
        page.alpha_composite(master, (x, y))
        # The authoring geometry occupies [12, 84] on each axis in all four masters.
        boxes.append(
            BBox(
                (
                    (x + 12) / size[0],
                    (y + 12) / size[1],
                    (x + 84) / size[0],
                    (y + 84) / size[1],
                )
            )
        )
    name = "detection.jpg" if variant == "jpeg" else "detection.png"
    raw = _encode(page, "JPEG" if variant == "jpeg" else "PNG")
    (out / name).write_bytes(raw)
    store = MemoryArtifactStore()
    document = IngestionParser(store).parse_document(
        store.add_source(raw, config=config), config
    )
    start = perf_counter()
    result = BaselineDetector(store).detect_logos(document.pages[0], config)
    elapsed_ms = (perf_counter() - start) * 1000
    predictions = tuple(
        logo.bbox for logo in result.instances if logo.status == InstanceStatus.DETECTED
    )
    scores = score_detection(tuple(boxes), predictions)
    return {
        **asdict(scores),
        "expected": [box.root for box in boxes],
        "predicted": [box.root for box in predictions],
        "family": family.name,
        "status": result.status.value,
        "elapsed_ms": elapsed_ms,
        "review_candidates": len(result.instances) - len(predictions),
        "precision": scores.precision,
        "recall": scores.recall,
        "f1": scores.f1,
    }


def _aggregate(cases: list[dict[str, Any]]) -> dict[str, Any]:
    # Only alpha sheets belong to the predeclared simple-layout gate. JPEG remains visible separately.
    result = {}
    for variant in ("alpha", "jpeg"):
        sheets = [case["detection"] for case in cases if case["variant"] == variant]
        tp = sum(len(sheet["matches"]) for sheet in sheets)
        fp = sum(len(sheet["false_positives"]) for sheet in sheets)
        fn = sum(len(sheet["false_negatives"]) for sheet in sheets)
        total = 2 * tp + fp + fn
        f1 = 2 * tp / total if total else None
        result[variant] = {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "pages": len(sheets),
            "f1": f1,
            "precision": tp / (tp + fp) if tp + fp else None,
            "recall": tp / (tp + fn) if tp + fn else None,
            "exact_count_pages": sum(sheet["exact_count"] for sheet in sheets),
            "splits": sum(len(sheet["splits"]) for sheet in sheets),
            "merges": sum(len(sheet["merges"]) for sheet in sheets),
            "gate_floor": SIMPLE_F1_FLOOR if variant == "alpha" else None,
            "gate_passed": f1 >= SIMPLE_F1_FLOOR
            if variant == "alpha" and f1 is not None
            else None,
        }
    return result


def _rss_bytes() -> dict[str, int]:
    multiplier = 1 if platform.system() == "Darwin" else 1024
    return {
        "runner_peak": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * multiplier,
        "largest_terminated_child_peak": resource.getrusage(
            resource.RUSAGE_CHILDREN
        ).ru_maxrss
        * multiplier,
    }


def _percentiles(samples: list[float]) -> dict[str, float]:
    median, p95 = np.percentile(samples, [50, 95]).tolist()
    return {"p50_ms": median, "p95_ms": p95, "samples": len(samples)}


def _cold_evaluation(path: Path, producer: Connection) -> None:
    with producer:
        case = json.loads(path.read_text(encoding="utf-8"))
        asset = VectorAsset.model_validate_json(json.dumps(case["asset"]))
        reference = EvaluationReference.model_validate_json(
            json.dumps(case["reference"])
        )
        assert reference.raster is not None and reference.mask is not None
        store = MemoryArtifactStore()
        store.publish(
            {
                artifact: (path.parent / filename).read_bytes()
                for artifact, filename in (
                    (asset.svg, "candidate.svg"),
                    (reference.raster.artifact, "reference.png"),
                    (reference.mask.artifact, "mask.png"),
                )
            }
        )
        config = resolve_config()
        start = perf_counter()
        report = RasterQualityEvaluator(store).evaluate(asset, reference, config)
        producer.send(((perf_counter() - start) * 1000, report.status.value))


def _cold_profile(
    output: Path, cases: list[dict[str, Any]], config: Config
) -> dict[str, Any]:
    fresh = multiprocessing.get_context("spawn")
    evaluations, wall = [], []
    for case in (item for item in cases if item["variant"] == "identity"):
        consumer, producer = fresh.Pipe(duplex=False)
        with consumer, producer:
            child = fresh.Process(
                target=_cold_evaluation, args=(output / case["report_path"], producer)
            )
            start = perf_counter()
            child.start()
            producer.close()
            try:
                if not consumer.poll(config.limits.max_instance_seconds + 10):
                    raise RuntimeError("cold evaluation exceeded its benchmark budget")
                elapsed, status = consumer.recv()
                if status != case["report"]["status"]:
                    raise RuntimeError(
                        "cold evaluation disagreed with the in-process report"
                    )
                evaluations.append(elapsed)
            finally:
                child.join(timeout=2)
                if child.is_alive():
                    child.kill()
                    child.join()
                child.close()
            wall.append((perf_counter() - start) * 1000)
    return {
        "evaluation": _percentiles(evaluations),
        "process_startup_setup_and_evaluation": _percentiles(wall),
    }


def _refinement_summary(cases: list[dict[str, Any]]) -> dict[str, Any]:
    def segments(report: dict[str, Any]) -> int:
        return int(
            next(
                metric["value"]
                for metric in report["metrics"]
                if metric["name"] == "normalized_segments"
            )
            or 0
        )

    original = final = accepted = 0
    for case in (
        item for item in cases if item["variant"] == "pixel-grid" and "report" in item
    ):
        baseline = case["report"]
        refined = case.get("refined_report")
        original += segments(baseline)
        if refined and refined["status"] == baseline["status"] == "passed":
            accepted += 1
            final += segments(refined)
        else:
            final += segments(baseline)
    return {
        "baseline_segments": original,
        "selected_segments": final,
        "refinements_passing": accepted,
        "fraction_reduced": 1 - final / original if original else None,
    }


def run(output: Path, split: str, seed: int) -> dict[str, Any]:
    config = resolve_config()
    output.mkdir(parents=True, exist_ok=True)
    cases = []
    for family in (item for item in FAMILIES if split in {"all", item.split}):
        master = _render(_draw(family))
        mask = master.getchannel("A").point(lambda alpha: 255 if alpha >= 128 else 0)
        pixel_grid = Image.new("RGBA", master.size, INK)
        pixel_grid.putalpha(mask)
        opaque = Image.alpha_composite(Image.new("RGBA", master.size, PAPER), master)
        per_family = random.Random(f"{seed}:{family.name}")
        noise = np.random.default_rng(per_family.getrandbits(64))
        pixels = np.asarray(opaque).astype(np.int16)
        pixels[..., :3] += noise.integers(-6, 7, (*pixels.shape[:2], 3), dtype=np.int16)
        noisy = Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8))
        variants = {
            "alpha": (master, master),
            "low-resolution": (master, _render(_draw(family), EDGE // 2)),
            "jpeg": (opaque, opaque),
            "noise": (opaque, noisy),
            "pixel-grid": (pixel_grid, pixel_grid),
            "identity": (master, master),
            "blank": (master, master),
            "wrong-color": (master, master),
            "clipped": (master, master),
            "background-only": (opaque, opaque),
        }
        if family.holes:
            variants["deleted-hole"] = (master, master)
        for variant, (reference, source) in variants.items():
            out = output / family.split / family.name / variant
            out.mkdir(parents=True, exist_ok=True)
            (out / "original.svg").write_bytes(_draw(family))
            case = _quality(out, family, variant, reference, mask, source, config)
            case.update(family=family.name, split=family.split, variant=variant)
            if variant in {"alpha", "jpeg"}:
                case["detection"] = _detection(
                    out, family, master, variant, per_family, config
                )
            if variant not in VARIANTS:
                case["expected_status"] = (
                    "passed" if variant == "identity" else "failed"
                )
            _dump(out / "case.json", case)
            case["report_path"] = str((out / "case.json").relative_to(output))
            cases.append(case)
    quality = [case for case in cases if "report" in case]
    first = [case["evaluation_ms"]["first"] for case in quality]
    warm = [sample for case in quality for sample in case["evaluation_ms"]["warm"]]
    cold = _cold_profile(output, quality, config)
    summary = {
        "seed": seed,
        "split": split,
        "annotation_version": ANNOTATION_VERSION,
        "source": "original synthetic geometry authored for this repository",
        "license": "MIT",
        "config_digest": config.digest,
        "quality_policy": "SPEC-07 provisional baseline v1",
        "hardware": {
            "system": platform.system(),
            "machine": platform.machine(),
            "platform": platform.platform(),
        },
        "dependencies": {
            name: version(name)
            for name in (
                "logo-vectorization",
                "pillow",
                "numpy",
                "scipy",
                "scikit-image",
                "svgpathtools",
                "resvg-py",
                "vtracer",
                "pymupdf",
            )
        }
        | {"python": platform.python_version()},
        "canvas_px": [EDGE, EDGE],
        "detection_canvas_px": [320, 240],
        "detection": {
            name: _aggregate([case for case in cases if case["split"] == name])
            for name in sorted({case["split"] for case in cases})
        },
        "quality_status": dict(Counter(case["report"]["status"] for case in quality)),
        "traced_quality_status": dict(
            Counter(case["report"]["status"] for case in quality if "trace_ms" in case)
        ),
        "refinement": _refinement_summary(cases),
        "controls_mismatched": [
            case["report_path"]
            for case in quality
            if "expected_status" in case
            and case["expected_status"] != case["report"]["status"]
        ],
        "trace_failures": [
            case["report_path"] for case in cases if "trace_issue" in case
        ],
        "performance": {
            "cold_process_on_identity_controls": cold,
            "first_case_evaluation": _percentiles(first),
            "warm_evaluation_same_process": _percentiles(warm),
            "peak_rss_bytes": _rss_bytes(),
        },
        "case_reports": [case["report_path"] for case in cases],
    }
    _dump(output / "summary.json", summary)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--split", choices=("dev", "held-out", "all"), default="dev")
    parser.add_argument("--seed", type=int, default=71)
    args = parser.parse_args()
    summary = run(args.output, args.split, args.seed)
    print(
        f"{len(summary['case_reports'])} cases; summary written to {args.output / 'summary.json'}"
    )
    if summary["controls_mismatched"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
