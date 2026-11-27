"""Measure the M02 baseline and the experimental foreground pass on original hard layouts."""

import argparse
import json
import platform
import resource
from collections import Counter
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from time import perf_counter
from typing import Any

import numpy as np

from logo_vectorization.core import (
    Config,
    DetectionResult,
    InstanceStatus,
    digest_bytes,
    resolve_config,
)
from logo_vectorization.detection import BaselineDetector
from logo_vectorization.evaluation import score_detection
from logo_vectorization.ingestion import IngestionParser, MemoryArtifactStore

from .attachment_review import SETTINGS as ATTACHMENT_SETTINGS
from .comparison import compare_method, write_attachment_masks
from .experiment import EDGE_SETTINGS, SETTINGS, Method
from .fixtures import ANNOTATION_VERSION, Fixture, fixtures
from .transfer import transfer_fixtures

METHODS: tuple[Method, ...] = (
    "baseline",
    "plane",
    "plane-edges",
    "plane-edges-core",
    "plane-edges-guarded",
)
TRANSFER_METHODS: tuple[Method, ...] = (
    "baseline",
    "plane",
    "plane-edges",
    "plane-edges-guarded",
)
MIN_HARD_GAIN = 0.05
MAX_SIMPLE_LOSS = 0.01
TRIALS = 3


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def _outcomes(fixture: Fixture, result: DetectionResult) -> dict[str, Any]:
    confirmed = tuple(
        logo.bbox for logo in result.instances if logo.status == InstanceStatus.DETECTED
    )
    review = tuple(
        logo.bbox
        for logo in result.instances
        if logo.status == InstanceStatus.NEEDS_REVIEW
    )
    scores = score_detection(
        tuple(annotation.box for annotation in fixture.annotations), confirmed
    )
    flags = {
        "unmatched_predicted": bool(scores.false_positives),
        "unmatched_expected": bool(scores.false_negatives),
        "split": bool(scores.splits),
        "merge": bool(scores.merges),
        "review": result.status.value == "needs_review",
        "error": result.status.value in {"failed", "unsupported"},
    }
    return {
        "status": result.status.value,
        "confirmed": [box.root for box in confirmed],
        "review": [box.root for box in review],
        "issues": [issue.model_dump(mode="json") for issue in result.issues],
        "scores": {
            **asdict(scores),
            "precision": scores.precision,
            "recall": scores.recall,
            "f1": scores.f1,
        },
        "failure_classes": [flag for flag, present in flags.items() if present],
    }


def _case(
    fixture: Fixture,
    config: Config,
    output: Path,
    methods: tuple[Method, ...] = METHODS,
) -> dict[str, Any]:
    output.mkdir(parents=True)
    name = f"input.{fixture.suffix}"
    (output / name).write_bytes(fixture.input)
    annotation = []
    for index, item in enumerate(fixture.annotations, start=1):
        filename = f"mark-{index:02}-mask.png"
        item.mask.save(output / filename)
        annotation.append(
            {
                "box": item.box.root,
                "mask": filename,
                "occluded": item.occluded,
                "has_detached_tagline": item.detached,
            }
        )

    store = MemoryArtifactStore()
    source = store.add_source(fixture.input, config=config)
    (page,) = IngestionParser(store).parse_document(source, config).pages
    detector = BaselineDetector(store)
    measures = {}
    for method in methods:
        trials = []
        outcomes = []
        for _ in range(TRIALS):
            start = perf_counter()
            attempt = compare_method(method, page, config, store, detector)
            trials.append((perf_counter() - start) * 1000)
            outcomes.append(attempt)
        result = attempt.detections
        reason = attempt.reason
        reviewed = attempt.reviewed_ids
        view = attempt.view
        if outcomes[1:] != outcomes[:-1]:
            raise RuntimeError("detection outcomes varied across trials")
        measures[method] = {
            **_outcomes(fixture, result),
            "reason": reason,
            "trials_ms": trials,
        }
        if method == "plane-edges-guarded":
            measures[method]["attachment_review_ids"] = reviewed
            selected = tuple(logo for logo in result.instances if logo.id in reviewed)
            measures[method]["attachment_review_masks"] = write_attachment_masks(
                output, attempt, store
            )
            review_scores = score_detection(
                tuple(item.box for item in fixture.annotations),
                tuple(logo.bbox for logo in selected),
            )
            measures[method]["merges_sent_to_review"] = len(review_scores.merges)
        if method != "baseline" and reason == "applied":
            assert view.preview is not None
            (output / f"{method}-preview.png").write_bytes(
                store.resolve(view.preview.artifact)
            )
    case: dict[str, Any] = {
        "family": fixture.family.name,
        "split": fixture.family.split,
        "variant": fixture.variant,
        "tier": fixture.tier,
        "input": name,
        "input_sha256": digest_bytes(fixture.input),
        "annotation": annotation,
        "methods": measures,
    }
    if fixture.render_sha256 is not None:
        case["image_size"] = fixture.size
        case["render_sha256_before_encoding"] = fixture.render_sha256
    _write_json(output / "case.json", case)
    return case


def _summary(cases: list[dict[str, Any]], method: str) -> dict[str, Any]:
    results = [item["methods"][method] for item in cases]
    scores = [item["scores"] for item in results]
    tp = sum(len(score["matches"]) for score in scores)
    fp = sum(len(score["false_positives"]) for score in scores)
    fn = sum(len(score["false_negatives"]) for score in scores)
    times = [value for item in results for value in item["trials_ms"]]
    p50, p95 = np.percentile(times, [50, 95]).tolist()
    return {
        "pages": len(results),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "f1": 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else None,
        "exact_count_pages": sum(score["exact_count"] for score in scores),
        "resolved_exact_count_pages": sum(
            score["exact_count"] and result["status"] in {"detected", "empty"}
            for score, result in zip(scores, results, strict=True)
        ),
        "review_pages": sum(item["status"] == "needs_review" for item in results),
        "error_pages": sum(
            item["status"] in {"failed", "unsupported"} for item in results
        ),
        "split_instances": sum(len(score["splits"]) for score in scores),
        "merged_predictions": sum(len(score["merges"]) for score in scores),
        "p50_ms": p50,
        "p95_ms": p95,
        "timed_trials": len(times),
    }


def _screen(
    hard_gain: float,
    simple_gain: float,
    extra_blank_predictions: int,
    extra_merges: int = 0,
    extra_splits: int = 0,
) -> dict[str, Any]:
    f1_passed = hard_gain >= MIN_HARD_GAIN and simple_gain >= -MAX_SIMPLE_LOSS
    negative_regression = extra_blank_predictions > 0
    return {
        "hard_f1_gain": hard_gain,
        "minimum_hard_f1_gain": MIN_HARD_GAIN,
        "simple_f1_gain": simple_gain,
        "maximum_simple_f1_loss": MAX_SIMPLE_LOSS,
        "f1_screen_passed": f1_passed,
        "extra_confirmed_blank_predictions": extra_blank_predictions,
        "negative_control_regression": negative_regression,
        "extra_confirmed_merges": extra_merges,
        "extra_confirmed_splits": extra_splits,
        "activation_recommendation": "needs_additional_validation"
        if f1_passed and not negative_regression and extra_merges == extra_splits == 0
        else "do_not_activate",
    }


def _additional(cases: list[dict[str, Any]], method: str, score: str) -> int:
    return sum(
        max(
            0,
            len(case["methods"][method]["scores"][score])
            - len(case["methods"]["baseline"]["scores"][score]),
        )
        for case in cases
    )


def _encoding_pairs(
    cases: list[dict[str, Any]], methods: tuple[Method, ...]
) -> dict[str, Any]:
    report = {}
    for label, prefix in (("full_size", "ramp"), ("half_size", "ramp-small")):
        png_by_family = {
            case["family"]: case for case in cases if case["variant"] == f"{prefix}-png"
        }
        jpeg_by_family = {
            case["family"]: case
            for case in cases
            if case["variant"] == f"{prefix}-jpeg"
        }
        if not png_by_family or png_by_family.keys() != jpeg_by_family.keys():
            raise ValueError("encoding fixtures require complete PNG/JPEG pairs")
        pngs = list(png_by_family.values())
        jpegs = [jpeg_by_family[family] for family in png_by_family]
        for png, jpeg in zip(pngs, jpegs, strict=True):
            if (
                png["render_sha256_before_encoding"]
                != jpeg["render_sha256_before_encoding"]
                or png["annotation"] != jpeg["annotation"]
            ):
                raise ValueError(
                    "encoding fixtures must share the same source and annotations"
                )
        metrics = {}
        for method in methods:
            png = _summary(pngs, method)
            jpeg = _summary(jpegs, method)
            metrics[method] = {
                "pairs": len(pngs),
                "png_f1": png["f1"],
                "jpeg_f1": jpeg["f1"],
                "jpeg_minus_png_f1": jpeg["f1"] - png["f1"],
                "png_matches": png["tp"],
                "jpeg_matches": jpeg["tp"],
            }
        report[label] = metrics
    return report


def run(output: Path, split: str, seed: int) -> dict[str, Any]:
    config = resolve_config()
    output.mkdir(parents=True)
    cases = []
    image_sizes: set[tuple[int, int]] = set()
    transfer = split == "transfer"
    methods = TRANSFER_METHODS if transfer else METHODS
    source = transfer_fixtures(seed) if transfer else fixtures(split, seed)
    for fixture in source:
        image_sizes.add(fixture.size)
        location = output / fixture.name
        study = _case(fixture, config, location, methods)
        study["report"] = str((location / "case.json").relative_to(output))
        cases.append(study)
    simple = [case for case in cases if case["tier"] == "simple"]
    hard = [case for case in cases if case["tier"] == "hard"]
    hard_stats = {method: _summary(hard, method) for method in methods}
    simple_stats = {method: _summary(simple, method) for method in methods}
    negatives = [case for case in hard if not case["annotation"]]
    negative_stats = {method: _summary(negatives, method) for method in methods}
    gates_by_method = {}
    for method in methods[1:]:
        extra_blank_predictions = _additional(negatives, method, "false_positives")
        extra_merges = _additional(cases, method, "merges")
        extra_splits = _additional(cases, method, "splits")
        gates_by_method[method] = _screen(
            hard_stats[method]["f1"] - hard_stats["baseline"]["f1"],
            simple_stats[method]["f1"] - simple_stats["baseline"]["f1"],
            extra_blank_predictions,
            extra_merges,
            extra_splits,
        )
    applied = [
        case for case in cases if case["methods"]["plane"]["reason"] == "applied"
    ]
    multiplier = 1 if platform.system() == "Darwin" else 1024
    data = {
        "format": 2,
        "annotation_version": ANNOTATION_VERSION,
        "seed": seed,
        "split": split,
        "source": "original SVG raster composites"
        if transfer
        else "original synthetic fixtures",
        "license": "MIT",
        "image_size": next(iter(image_sizes)) if len(image_sizes) == 1 else None,
        "image_sizes": sorted(image_sizes),
        "annotation_basis": "pre-encoding rendered SVG silhouette at alpha >= 128"
        if transfer
        else "authored binary shapes in the original fixture generator",
        "benchmark": "M09 planar-background and boundary-evidence comparison",
        "config_digest": config.digest,
        "plane_settings": asdict(SETTINGS),
        "edge_settings": asdict(EDGE_SETTINGS),
        "attachment_settings": asdict(ATTACHMENT_SETTINGS),
        "attachment_review": {
            "page_count": sum(
                bool(case["methods"]["plane-edges-guarded"]["attachment_review_ids"])
                for case in cases
            ),
            "candidate_count": sum(
                len(case["methods"]["plane-edges-guarded"]["attachment_review_ids"])
                for case in cases
            ),
            "merges_sent_to_review": sum(
                case["methods"]["plane-edges-guarded"]["merges_sent_to_review"]
                for case in cases
            ),
        },
        "gates": gates_by_method["plane"],
        "gates_by_method": gates_by_method,
        "negative_controls": negative_stats,
        "plane_decisions": dict(
            Counter(case["methods"]["plane"]["reason"] for case in cases)
        ),
        "decisions_by_method": {
            method: dict(Counter(case["methods"][method]["reason"] for case in cases))
            for method in methods[1:]
        },
        "applied_cases": {
            method: _summary(applied, method) if applied else None for method in methods
        },
        "hard": hard_stats,
        "simple": simple_stats,
        "by_variant": {
            variant: {
                method: _summary(
                    [case for case in cases if case["variant"] == variant], method
                )
                for method in methods
            }
            for variant in sorted({case["variant"] for case in cases})
        },
        "runtime": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "python": platform.python_version(),
            "cpu_only": True,
            "model_or_service_fees": 0,
            "runner_peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            * multiplier,
            "largest_ingestion_child_peak_rss_bytes": resource.getrusage(
                resource.RUSAGE_CHILDREN
            ).ru_maxrss
            * multiplier,
            "dependencies": {
                name: version(name)
                for name in (
                    "logo-vectorization",
                    "pillow",
                    "numpy",
                    "scipy",
                    "resvg-py",
                )
            },
        },
        "report_paths": [case["report"] for case in cases],
    }
    if transfer:
        data["paired_encoding"] = _encoding_pairs(cases, methods)
    _write_json(output / "summary.json", data)
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--split", choices=("dev", "held-out", "validation", "transfer"), default="dev"
    )
    parser.add_argument("--seed", type=int, default=97)
    parser.add_argument(
        "--output", type=Path, required=True, help="new benchmark output directory"
    )
    args = parser.parse_args()
    try:
        report = run(args.output, args.split, args.seed)
    except FileExistsError:
        parser.error("the benchmark requires a new output directory")
    print(f"{len(report['report_paths'])} pages; see {args.output / 'summary.json'}")


if __name__ == "__main__":
    main()
