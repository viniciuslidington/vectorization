"""Measure fixed CPU detector, mask and OCR ablations on synthetic sheets."""

import argparse
import hashlib
import os
import platform
import resource
import sys
from dataclasses import asdict
from importlib.metadata import version
from io import BytesIO
from pathlib import Path
from subprocess import run
from time import perf_counter
from typing import Any

import numpy as np
from PIL import Image

from logo_vectorization.core import BBox, InstanceStatus, digest_bytes, resolve_config
from logo_vectorization.detection import BaselineDetector
from logo_vectorization.evaluation import score_detection
from logo_vectorization.ingestion import IngestionParser, MemoryArtifactStore

from .comparison import compare_method
from .fixtures import Fixture
from .model_artifacts import ARTIFACTS
from .model_detection import (
    DINO_RESIZE,
    LOW_SCORE,
    MAX_PROMPTS,
    NMS_IOU,
    PROMPT,
    SCORE,
    TEXT_SCORE,
    LocalModels,
    aligned_mask,
    box_mask,
    mask_bbox,
    mask_iou,
    suppress,
)
from .ocr_grouping import (
    MAX_VERTICAL_GAP,
    MIN_CONFIDENCE,
    MIN_HORIZONTAL_OVERLAP,
    attach_lines,
    detect_lines,
    tagline_fixtures,
)
from .run import MAX_SIMPLE_LOSS, MIN_HARD_GAIN, _additional, _screen, _write_json
from .transfer import transfer_fixtures

ENG_DIGEST = "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"


def _rss_mib() -> float:
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return rss / (1024**2 if sys.platform == "darwin" else 1024)


def _cpu_seconds() -> float:
    usage = tuple(
        resource.getrusage(scope)
        for scope in (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN)
    )
    return sum(item.ru_utime + item.ru_stime for item in usage)


def _method(expected: tuple[BBox, ...], boxes: tuple[BBox, ...]) -> dict[str, Any]:
    scores = score_detection(expected, boxes)
    return {"boxes": [item.root for item in boxes], "scores": asdict(scores)}


def _sample(
    fixture: Fixture,
    models: LocalModels,
    binary: Path,
    tessdata: Path,
    *,
    use_models: bool,
) -> dict[str, Any]:
    timing = {}
    cpu_timing = {}

    def measured(name: str, call):
        start = perf_counter()
        cpu_start = _cpu_seconds()
        result = call()
        timing[name] = (perf_counter() - start) * 1000
        cpu_timing[name] = _cpu_seconds() - cpu_start
        return result

    source_format = "JPEG" if fixture.suffix == "jpg" else "PNG"
    with Image.open(BytesIO(fixture.input), formats=[source_format]) as source:
        rgba = source.convert("RGBA")
        image = Image.alpha_composite(
            Image.new("RGBA", rgba.size, "white"), rgba
        ).convert("RGB")
    if image.size != fixture.size or any(
        item.mask.size != fixture.size for item in fixture.annotations
    ):
        raise ValueError("Fixture coordinate frames differ")
    expected = tuple(annotation.box for annotation in fixture.annotations)
    config = resolve_config()
    store = MemoryArtifactStore()
    source_ref = store.add_source(fixture.input, config=config)
    (page,) = measured(
        "ingest", lambda: IngestionParser(store).parse_document(source_ref, config)
    ).pages
    detector = BaselineDetector(store)
    boxes = {}
    confirmed = {}
    for name in ("baseline", "plane-edges-guarded"):
        result = measured(
            name, lambda: compare_method(name, page, config, store, detector)
        )
        confirmed[name] = tuple(
            logo
            for logo in result.detections.instances
            if logo.status == InstanceStatus.DETECTED
        )
        boxes[name] = tuple(logo.bbox for logo in confirmed[name])

    lines = measured("ocr", lambda: detect_lines(binary, tessdata, image))
    boxes["baseline+ocr"], baseline_changes = attach_lines(boxes["baseline"], lines)
    boxes["guarded+ocr"], guarded_changes = attach_lines(
        boxes["plane-edges-guarded"], lines
    )
    masks = {}
    dino_items = ()
    if use_models:
        dino_items = measured("dino_cpu", lambda: models.detect(image))
        boxes["dino"] = suppress(
            tuple(item.box for item in dino_items if item.score >= SCORE)
        )
        boxes["dino-low"] = suppress(tuple(item.box for item in dino_items))
        guarded = boxes["plane-edges-guarded"]
        additions = tuple(
            box
            for box in boxes["dino"]
            if not any(
                # A checked classical candidate retains its coordinates in this arm.
                suppress((primary, box)) == (primary,)
                for primary in guarded
            )
        )
        boxes["guarded+dino"] = (*guarded, *additions)
        if any((guarded, boxes["dino"], expected)):
            embedding = measured(
                "sam_image_encoder", lambda: models.encode_mask_image(image)
            )
            for name, prompts in (
                ("guarded", guarded),
                ("dino", boxes["dino"]),
                ("oracle", expected),
            ):
                if not prompts:
                    continue
                predicted = measured(
                    f"sam_{name}_decoder",
                    lambda: models.masks(embedding, prompts, image.size),
                )
                if name != "oracle":
                    boxes[f"{name}+sam"] = tuple(
                        mask_bbox(mask, box)
                        for box, mask in zip(prompts, predicted, strict=True)
                    )
                items = (
                    tuple((index, index) for index in range(len(expected)))
                    if name == "oracle"
                    else tuple(
                        (truth, proposal)
                        for truth, proposal, _ in score_detection(
                            expected, prompts
                        ).matches
                    )
                )
                masks[name] = [
                    {
                        "truth": truth,
                        "prompt": proposal,
                        "sam_iou": mask_iou(
                            np.asarray(fixture.annotations[truth].mask) > 0,
                            predicted[proposal],
                        ),
                        "rectangle_iou": mask_iou(
                            np.asarray(fixture.annotations[truth].mask) > 0,
                            box_mask(prompts[proposal], image.size),
                        ),
                    }
                    for truth, proposal in items
                ]
                if name == "guarded":
                    for observation in masks[name]:
                        ref = confirmed["plane-edges-guarded"][
                            observation["prompt"]
                        ].mask
                        if ref is not None:
                            expected_mask = (
                                np.asarray(
                                    fixture.annotations[observation["truth"]].mask
                                )
                                > 0
                            )
                            classical = aligned_mask(
                                store.resolve(ref.artifact), ref, image.size
                            )
                            observation["classical_iou"] = mask_iou(
                                expected_mask, classical
                            )
        boxes.setdefault("guarded+sam", guarded)
        boxes.setdefault("dino+sam", boxes["dino"])

    return {
        "case": fixture.name,
        "source_sha256": digest_bytes(fixture.input),
        "size": fixture.size,
        "tier": fixture.tier,
        "expected": [item.root for item in expected],
        "annotation_mask_sha256": [
            digest_bytes(annotation.mask.tobytes())
            for annotation in fixture.annotations
        ],
        "methods": {name: _method(expected, found) for name, found in boxes.items()},
        "ocr": {
            "lines": [box.root for box in lines],
            "baseline_attachments": baseline_changes,
            "guarded_attachments": guarded_changes,
        },
        "dino_candidates": [
            {"box": item.box.root, "score": item.score, "label": item.label}
            for item in dino_items
        ],
        "masks": masks,
        "stage_ms": timing,
        "stage_cpu_seconds": cpu_timing,
        "session_peak_rss_mib": _rss_mib(),
    }


def _aggregate(cases: list[dict[str, Any]]) -> dict[str, Any]:
    methods = {}
    for name in cases[0]["methods"]:
        scores = [case["methods"][name]["scores"] for case in cases]
        tp, fp, fn = (
            sum(len(score[key]) for score in scores)
            for key in ("matches", "false_positives", "false_negatives")
        )
        denominator = 2 * tp + fp + fn
        methods[name] = {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "f1": 2 * tp / denominator if denominator else None,
            "merges": sum(len(item["merges"]) for item in scores),
            "splits": sum(len(item["splits"]) for item in scores),
            "exact_count_pages": sum(item["exact_count"] for item in scores),
        }
    stages = {}
    for name in sorted({name for case in cases for name in case["stage_ms"]}):
        wall = [case["stage_ms"][name] for case in cases if name in case["stage_ms"]]
        cpu = [
            case["stage_cpu_seconds"][name]
            for case in cases
            if name in case["stage_cpu_seconds"]
        ]
        stages[name] = {
            "pages": len(wall),
            "p95_wall_ms": float(np.percentile(wall, 95)),
            "mean_cpu_seconds": float(np.mean(cpu)),
        }
    masks = {}
    for name in ("guarded", "dino", "oracle"):
        measurements = [item for case in cases for item in case["masks"].get(name, [])]
        masks[name] = {
            "count": len(measurements),
            **{
                key: float(np.mean([item[key] for item in measurements]))
                if measurements
                else None
                for key in ("sam_iou", "rectangle_iou")
            },
        }
    guarded = [
        item["classical_iou"]
        for case in cases
        for item in case["masks"].get("guarded", [])
        if "classical_iou" in item
    ]
    masks["guarded"]["classical_count"] = len(guarded)
    masks["guarded"]["classical_iou"] = float(np.mean(guarded)) if guarded else None
    return {"pages": len(cases), "methods": methods, "stages": stages, "masks": masks}


def _recommendation(
    summaries: dict[str, Any], cases: list[dict[str, Any]]
) -> dict[str, Any]:
    hard = summaries["hard"]["methods"]
    simple = summaries["simple"]["methods"]
    blank = [case for case in cases if not case["expected"]]
    baseline = "baseline"
    return {
        name: _screen(
            hard[name]["f1"] - hard[baseline]["f1"],
            simple[name]["f1"] - simple[baseline]["f1"],
            _additional(blank, name, "false_positives"),
            _additional(cases, name, "merges"),
            _additional(cases, name, "splits"),
        )
        for name in hard
        if name != baseline
    }


def _conditional_ocr(cases: list[dict[str, Any]]) -> dict[str, Any]:
    """Score attachment given a correct symbol box on both labels of identical pixels."""
    by_name = {case["case"]: case for case in cases}
    results = []
    for name, caption in by_name.items():
        if not name.endswith("/nearby-caption"):
            continue
        attached = by_name[name.removesuffix("nearby-caption") + "detached"]
        if caption["source_sha256"] != attached["source_sha256"]:
            raise ValueError("OCR control pair must have identical image bytes")
        symbol = tuple(BBox(tuple(raw)) for raw in caption["expected"])
        lines = tuple(BBox(tuple(raw)) for raw in caption["ocr"]["lines"])
        merged, changes = attach_lines(symbol, lines)
        results.append(
            {
                "pair": name.rsplit("/", 1)[0],
                "attachments": len(changes),
                "matches_expected_tagline": len(
                    score_detection(
                        tuple(BBox(tuple(raw)) for raw in attached["expected"]), merged
                    ).matches
                ),
                "matches_expected_unrelated_caption": len(
                    score_detection(symbol, merged).matches
                ),
            }
        )
    return {
        "purpose": "oracle symbol boxes; excluded from detection gates",
        "pairs": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--weights", type=Path, required=True)
    parser.add_argument("--tesseract", type=Path, required=True)
    parser.add_argument("--tessdata", type=Path, required=True)
    parser.add_argument("--threads", type=int, default=4, choices=range(1, 9))
    parser.add_argument("--seed", type=int, default=71)
    args = parser.parse_args()
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    args.tesseract = args.tesseract.resolve()
    args.tessdata = args.tessdata.resolve()
    with (args.tessdata / "eng.traineddata").open("rb") as stream:
        ocr_digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if ocr_digest != ENG_DIGEST:
        parser.error("The pinned English OCR traineddata is required")
    tesseract = run(
        [str(args.tesseract), "--version"],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    args.output.mkdir(parents=True, exist_ok=False)
    models = LocalModels(args.weights, args.threads)
    print("Models loaded locally; running transfer cases.", flush=True)
    cases = []
    for fixture in transfer_fixtures(args.seed):
        case = _sample(fixture, models, args.tesseract, args.tessdata, use_models=True)
        cases.append(case)
        _write_json(args.output / f"transfer-{len(cases):02}.json", case)
        print(fixture.name, flush=True)
    taglines = [
        _sample(fixture, models, args.tesseract, args.tessdata, use_models=False)
        for fixture in tagline_fixtures()
    ]
    _write_json(args.output / "ocr-cases.json", {"cases": taglines})
    groups = {
        "hard": [case for case in cases if case["tier"] == "hard"],
        "simple": [case for case in cases if case["tier"] == "simple"],
        "blank": [case for case in cases if not case["expected"]],
    }
    summary = {name: _aggregate(group) for name, group in groups.items()}
    _write_json(
        args.output / "summary.json",
        {
            "format": 1,
            "seed": args.seed,
            "platform": platform.platform(),
            "device": "cpu",
            "threads": args.threads,
            "startup_ms": models.startup_ms,
            "peak_rss_mib": _rss_mib(),
            "versions": {
                name: version(name)
                for name in (
                    "torch",
                    "torchvision",
                    "transformers",
                    "pillow",
                    "resvg-py",
                    "numpy",
                )
            },
            "artifacts": ARTIFACTS,
            "ocr_traineddata_sha256": ocr_digest,
            "tesseract": tesseract.stdout.splitlines()[:2],
            "settings": {
                "prompt": PROMPT,
                "box_score": SCORE,
                "box_score_low": LOW_SCORE,
                "text_score": TEXT_SCORE,
                "nms_iou": NMS_IOU,
                "max_raw_prompts": MAX_PROMPTS,
                "dino_resize": DINO_RESIZE,
                "rgb_alpha_background": "white",
                "ocr_min_confidence": MIN_CONFIDENCE,
                "ocr_max_vertical_gap": MAX_VERTICAL_GAP,
                "ocr_min_horizontal_overlap": MIN_HORIZONTAL_OVERLAP,
                "minimum_hard_gain": MIN_HARD_GAIN,
                "maximum_simple_loss": MAX_SIMPLE_LOSS,
            },
            "transfer": summary,
            "ocr_controls": {
                name: _aggregate(
                    [case for case in taglines if case["case"].endswith(f"/{name}")]
                )
                for name in (
                    "detached",
                    "distant-label",
                    "nearby-caption",
                    "offset-label",
                )
            },
            "ocr_with_oracle_symbol_boxes": _conditional_ocr(taglines),
            "recommendations": _recommendation(summary, cases),
        },
    )


if __name__ == "__main__":
    main()
