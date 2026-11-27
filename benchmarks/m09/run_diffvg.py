"""Evaluate limited DiffVG refinements against the preserved M07 references."""

import argparse
import hashlib
import json
import platform
import resource
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Any

import numpy as np

from benchmarks.m07.run import FAMILIES
from logo_vectorization.core import (
    ArtifactRef,
    EvaluationReference,
    Option,
    Producer,
    QualityReport,
    QualityStatus,
    VectorAsset,
    asset_id,
    digest_bytes,
    resolve_config,
)
from logo_vectorization.evaluation import RasterQualityEvaluator
from logo_vectorization.ingestion import MemoryArtifactStore

from .diffvg_fit import PRODUCER, SETTINGS
from .run import _write_json

MODES = ("geometry", "geometry-and-color")
VARIANTS = ("low-resolution", "jpeg")
MIN_SSIM_OR_IOU_GAIN = 0.01
MAX_SSIM_OR_IOU_LOSS = 0.002


def quality_values(report: QualityReport) -> dict[str, float | None]:
    return {metric.name: metric.value for metric in report.metrics}


def choose_candidate(
    fit_status: str, baseline: QualityReport, optimized: QualityReport | None
) -> str:
    if fit_status != "fit":
        return fit_status
    if optimized is None:
        return "candidate_missing"
    if optimized.status != QualityStatus.PASSED:
        return "independent_quality_gate"
    earlier = quality_values(baseline)
    later = quality_values(optimized)
    gains = []
    for name in ("ssim", "foreground_iou"):
        before, after = earlier.get(name), later.get(name)
        if before is None or after is None:
            return "comparison_unavailable"
        gains.append(after - before)
    if min(gains) < -MAX_SSIM_OR_IOU_LOSS or max(gains) < MIN_SSIM_OR_IOU_GAIN:
        return "no_quality_gain"
    return "selected"


def _store_case(
    path: Path,
) -> tuple[MemoryArtifactStore, VectorAsset, EvaluationReference, QualityReport]:
    record = json.loads((path / "case.json").read_text(encoding="utf-8"))
    asset = VectorAsset.model_validate_json(json.dumps(record["asset"]))
    reference = EvaluationReference.model_validate_json(json.dumps(record["reference"]))
    assert reference.raster is not None and reference.mask is not None
    data = {
        asset.svg: (path / "candidate.svg").read_bytes(),
        reference.raster.artifact: (path / "reference.png").read_bytes(),
        reference.mask.artifact: (path / "mask.png").read_bytes(),
    }
    if not all(ref.verifies(content) for ref, content in data.items()):
        raise ValueError("M07 artifact digest mismatch")
    store = MemoryArtifactStore()
    store.publish(data)
    return (
        store,
        asset,
        reference,
        QualityReport.model_validate_json(json.dumps(record["report"])),
    )


def _candidate(
    raw: bytes, mode: str, baseline: VectorAsset, store: MemoryArtifactStore
) -> VectorAsset:
    digest = digest_bytes(raw)
    ref = ArtifactRef(
        key=f"experiment/{digest}.svg",
        sha256=digest,
        content_type="image/svg+xml",
        size_bytes=len(raw),
    )
    store.publish({ref: raw})
    return VectorAsset(
        id=asset_id(baseline.logo_id, baseline.strategy, digest),
        logo_id=baseline.logo_id,
        strategy=baseline.strategy,
        svg=ref,
        view_box=baseline.view_box,
        source_component_ids=baseline.source_component_ids,
        producer=Producer(name=PRODUCER, version="1"),
        provenance=(*baseline.provenance, Option(key="diffvg.mode", value=mode)),
        issues=baseline.issues,
    )


def _fit_case(path: Path, output: Path) -> dict[str, Any]:
    store, baseline, reference, previous = _store_case(path)
    variant = path.name
    source = path / ("input.jpg" if variant == "jpeg" else "input.png")
    if source.stat().st_size > 256_000:
        raise ValueError("M07 source size budget")
    source_bytes = source.read_bytes()
    if reference.source_ref is None or not reference.source_ref.artifact.verifies(
        source_bytes
    ):
        raise ValueError("M07 degraded source digest mismatch")
    config = resolve_config()
    evaluator = RasterQualityEvaluator(store)
    report = evaluator.evaluate(baseline, reference, config)
    if report != previous:
        raise ValueError("M07 baseline report changed")
    result = {
        "baseline": report.model_dump(mode="json"),
        "source_sha256": reference.source_ref.artifact.sha256,
        "baseline_sha256": baseline.svg.sha256,
        "reference_sha256": reference.raster.artifact.sha256,
        "reference_mask_sha256": reference.mask.artifact.sha256,
        "modes": {},
    }
    with TemporaryDirectory(prefix="m09-diffvg-input-") as temporary:
        baseline_svg = Path(temporary) / "baseline.svg"
        degraded_input = Path(temporary) / source.name
        baseline_svg.write_bytes(store.resolve(baseline.svg))
        degraded_input.write_bytes(source_bytes)
        for mode in MODES:
            output_svg = output / f"{mode}.svg"
            start = perf_counter()
            cpu_before = resource.getrusage(resource.RUSAGE_CHILDREN)
            try:
                worker = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "benchmarks.m09.diffvg_fit",
                        str(baseline_svg),
                        str(degraded_input),
                        mode,
                        str(output_svg),
                    ],
                    timeout=SETTINGS.max_seconds + 10,
                    capture_output=True,
                    check=False,
                )
                if worker.returncode != 0:
                    (output / f"{mode}.stderr").write_bytes(worker.stderr)
                    details = {
                        "status": "worker_error",
                        "returncode": worker.returncode,
                    }
                else:
                    details = json.loads(worker.stdout)
            except subprocess.TimeoutExpired:
                details = {"status": "worker_timeout"}
            worker_ms = (perf_counter() - start) * 1000
            cpu_after = resource.getrusage(resource.RUSAGE_CHILDREN)
            worker_cpu = (
                cpu_after.ru_utime
                + cpu_after.ru_stime
                - cpu_before.ru_utime
                - cpu_before.ru_stime
            )
            fitted = None
            evaluated = None
            # A subprocess may die after a write. Only its successful report
            # authorizes reading a candidate for independent evaluation.
            if (
                details["status"] in {"fit", "no_independent_source_gain"}
                and output_svg.is_file()
            ):
                raw = output_svg.read_bytes()
                fitted = _candidate(raw, mode, baseline, store)
                evaluated = evaluator.evaluate(fitted, reference, config)
            decision = choose_candidate(details["status"], report, evaluated)
            result["modes"][mode] = {
                "fit": details,
                "worker_ms": worker_ms,
                "worker_cpu_seconds": worker_cpu,
                "candidate_sha256": fitted.svg.sha256 if fitted else None,
                "independent_report": evaluated.model_dump(mode="json")
                if evaluated
                else None,
                "decision": decision,
                "selected_sha256": fitted.svg.sha256
                if decision == "selected" and fitted
                else baseline.svg.sha256,
            }
    return result


def _summarize(cases: list[dict[str, Any]]) -> dict[str, Any]:
    groups = {}
    for split in ("dev", "held-out"):
        for kind in VARIANTS:
            scores = {}
            subset = [
                case
                for case in cases
                if case["split"] == split and case["variant"] == kind
            ]
            for mode in MODES:
                results = [case["modes"][mode] for case in subset]
                workers = [item["worker_ms"] for item in results]
                scores[mode] = {
                    "cases": len(results),
                    "candidates_evaluated": sum(
                        item["independent_report"] is not None for item in results
                    ),
                    "selected": sum(item["decision"] == "selected" for item in results),
                    "worker_p95_ms": float(np.percentile(workers, 95)),
                    "worker_cpu_seconds": sum(
                        item["worker_cpu_seconds"] for item in results
                    ),
                    "worker_peak_rss_mib": max(
                        item["fit"].get("peak_rss_mib", 0) for item in results
                    ),
                    "decisions": [item["decision"] for item in results],
                }
            groups[f"{split}/{kind}"] = scores
    return groups


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--development", type=Path, required=True)
    parser.add_argument("--held-out", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    cases = []
    for family in FAMILIES:
        source_root = args.development if family.split == "dev" else args.held_out
        for variant in VARIANTS:
            component = Path(family.split) / family.name / variant
            target = args.output / component
            target.mkdir(parents=True, exist_ok=False)
            case = _fit_case(source_root / component, target)
            case.update(family=family.name, split=family.split, variant=variant)
            _write_json(target / "case.json", case)
            cases.append(case)
            print(
                component,
                [item["decision"] for item in case["modes"].values()],
                flush=True,
            )
    summary = {
        "format": 1,
        "device": "cpu",
        "platform": platform.platform(),
        "diffvg_source_revision": "85802a71fbcc72d79cb75716eb4da4392fd09532",
        "settings": {
            "fit": vars(SETTINGS),
            "minimum_ssim_or_iou_gain": MIN_SSIM_OR_IOU_GAIN,
            "maximum_ssim_or_iou_loss": MAX_SSIM_OR_IOU_LOSS,
        },
        "groups": _summarize(cases),
        "evidence_sha256": hashlib.sha256(
            json.dumps(
                [
                    (
                        item["family"],
                        item["variant"],
                        item["source_sha256"],
                        item["baseline_sha256"],
                        item["reference_sha256"],
                        item["reference_mask_sha256"],
                    )
                    for item in cases
                ],
                separators=(",", ":"),
            ).encode()
        ).hexdigest(),
    }
    _write_json(args.output / "summary.json", summary)


if __name__ == "__main__":
    main()
