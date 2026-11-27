"""Optional, quality-guarded refinement of M05 polygon contours."""

import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from io import BytesIO
from math import isclose
from time import monotonic
from typing import Protocol
from xml.etree import ElementTree as ET

from PIL import Image, ImageChops
from pydantic import Field, ValidationError

from logo_vectorization.core import (
    ArtifactRef,
    Bounds,
    Config,
    EvaluationReference,
    Frame,
    Option,
    Producer,
    StageError,
    Strategy,
    Transform,
    VectorAsset,
    asset_id,
    digest_bytes,
)
from logo_vectorization.core._wire import WireModel

from ._canvas import (
    appearance_error,
    coverage_mask,
    parse_svg,
    render,
    same_raster_topology,
    silhouette_iou,
)
from ._contours import fit_ring, parse_rings, path_data, same_topology

_INPUT = Producer(name="vtracer_regions", version="1")
_PRODUCER = Producer(name="polygon_refiner", version="1")


class GeometryArtifacts(Protocol):
    def read(self, reference: ArtifactRef, *, max_bytes: int) -> bytes: ...
    def publish(self, artifacts: Mapping[ArtifactRef, bytes]) -> None: ...


class _Settings(WireModel):
    tolerance_px: float = Field(default=0.65, gt=0, le=1)

    @classmethod
    def from_config(cls, config: Config) -> "_Settings":
        return cls.model_validate(
            {
                option.key.removeprefix("geometry."): option.value
                for option in config.options
                if option.key.startswith("geometry.")
            }
        )


@dataclass(frozen=True)
class PathDecision:
    index: int
    original_vertices: int
    candidate_vertices: int
    status: str


@dataclass(frozen=True)
class RefinementResult:
    asset: VectorAsset
    status: str
    paths: tuple[PathDecision, ...] = ()
    baseline_iou: float | None = None
    candidate_iou: float | None = None
    baseline_error: float | None = None
    candidate_error: float | None = None


def _aligned(a: tuple[float, ...], b: tuple[float, ...]) -> bool:
    return all(
        isclose(x, y, rel_tol=0, abs_tol=1e-8) for x, y in zip(a, b, strict=True)
    )


class PolygonRefiner:
    """Keep the original candidate whenever the fit or quality guards fail."""

    def __init__(self, artifacts: GeometryArtifacts) -> None:
        self._artifacts = artifacts

    def refine(
        self, asset: VectorAsset, reference: EvaluationReference, config: Config
    ) -> VectorAsset:
        return self.refine_with_report(asset, reference, config).asset

    def refine_with_report(
        self, asset: VectorAsset, reference: EvaluationReference, config: Config
    ) -> RefinementResult:
        if asset.strategy != Strategy.RASTER_TRACING or asset.producer != _INPUT:
            return RefinementResult(asset, "unsupported_baseline")
        if asset.issues:
            return RefinementResult(asset, "baseline_requires_review")
        try:
            settings = _Settings.from_config(config)
        except ValidationError:
            return RefinementResult(asset, "invalid_settings")
        deadline = monotonic() + min(
            config.limits.max_document_seconds, config.limits.max_instance_seconds
        )
        try:
            located = self._reference(asset, reference, config)
            if monotonic() >= deadline:
                return RefinementResult(asset, "fit_budget")
            if located is None:
                return RefinementResult(asset, "unaligned_or_unsupported_reference")
            source, crop_to_local = located
            cap = min(
                config.limits.max_decompressed_bytes_per_document or 8 * 1024 * 1024,
                8 * 1024 * 1024,
            )
            raw = self._read(asset.svg, cap)
            if monotonic() >= deadline:
                return RefinementResult(asset, "fit_budget")
            return self._fit(asset, source, raw, settings, deadline, crop_to_local)
        except (KeyError, OSError, RuntimeError, StageError, ValueError, ET.ParseError):
            return RefinementResult(asset, "unavailable_or_invalid_artifact")

    def _read(self, artifact: ArtifactRef, cap: int) -> bytes:
        if artifact.size_bytes is not None and artifact.size_bytes > cap:
            raise ValueError("artifact budget exceeded")
        data = self._artifacts.read(artifact, max_bytes=cap)
        if len(data) > cap or not artifact.verifies(data):
            raise ValueError("unexpected artifact data")
        return data

    def _reference(
        self, asset: VectorAsset, reference: EvaluationReference, config: Config
    ) -> tuple[Image.Image, Transform] | None:
        raster = reference.raster
        if (
            reference.logo_id != asset.logo_id
            or raster is None
            or raster.artifact.content_type != "image/png"
        ):
            return None
        provenance = {option.key: option.value for option in asset.provenance}
        if (
            provenance.get("tracing.background") != reference.background.value
            or provenance.get("tracing.source_crop_sha256") != raster.artifact.sha256
            or raster.width * raster.height
            > min(2_097_152, config.limits.max_decoded_pixels_per_page)
        ):
            return None
        if not _aligned(
            reference.local_to_page.inverse().bounds(reference.bbox).root,
            asset.view_box.root,
        ):
            return None
        if not _aligned(
            raster.to_page.bounds(Bounds((0, 0, raster.width, raster.height))).root,
            reference.bbox.root,
        ):
            return None
        a, b, c, d, _, _ = raster.to_page.coefficients
        if raster.to_page.source != Frame.CROP_PIXELS or b or c or a <= 0 or d <= 0:
            return None
        cap = min(
            8 * 1024 * 1024,
            config.limits.max_decompressed_bytes_per_document or 8 * 1024 * 1024,
        )
        with Image.open(
            BytesIO(self._read(raster.artifact, cap)), formats=["PNG"]
        ) as image:
            if (
                image.size != (raster.width, raster.height)
                or image.info.get("icc_profile")
                or getattr(image, "n_frames", 1) != 1
            ):
                return None
            return image.convert("RGBA"), raster.to_page.then(
                reference.local_to_page.inverse()
            )

    def _fit(
        self,
        asset: VectorAsset,
        source: Image.Image,
        raw: bytes,
        settings: _Settings,
        deadline: float,
        crop_to_local: Transform,
    ) -> RefinementResult:
        root = parse_svg(raw, asset.view_box, crop_to_local.coefficients)
        path_count = len(root[0])
        pixels = source.width * source.height
        if (
            pixels * path_count > 24_000_000
            or path_count > 128
            or monotonic() >= deadline
        ):
            return RefinementResult(asset, "fit_budget")
        baseline = render(root, source.size)
        baseline_iou = silhouette_iou(source, baseline)
        baseline_error = appearance_error(source, baseline)
        if baseline_iou < 0.95 or baseline_error > 0.025:
            return RefinementResult(
                asset,
                "baseline_quality_below_guard",
                baseline_iou=baseline_iou,
                baseline_error=baseline_error,
            )
        masks = []
        coverage = Image.new("L", source.size)
        growth = Image.new("L", source.size)
        for path in root[0]:
            if monotonic() >= deadline:
                return RefinementResult(asset, "fit_budget")
            mask = coverage_mask(render(root, source.size, path))
            masks.append(mask)
            coverage = ImageChops.add(coverage, mask)
        decisions: list[PathDecision] = []
        for index, path in enumerate(root[0]):
            if monotonic() >= deadline:
                return RefinementResult(asset, "fit_budget", tuple(decisions))
            rings = parse_rings(path.attrib["d"])
            before = sum(map(len, rings))
            if before <= 4:
                decisions.append(PathDecision(index, before, before, "already_compact"))
                continue
            try:
                fitted = tuple(fit_ring(ring, settings.tolerance_px) for ring in rings)
            except ValueError:
                decisions.append(PathDecision(index, before, before, "fit_budget"))
                continue
            after = sum(map(len, fitted))
            if after >= before:
                decisions.append(PathDecision(index, before, before, "no_reduction"))
                continue
            if not same_topology(rings, fitted):
                decisions.append(
                    PathDecision(index, before, before, "topology_rejected")
                )
                continue
            replacement = ET.Element(path.tag, path.attrib)
            replacement.set("d", path_data(fitted))
            original_mask = masks[index]
            changed_mask = coverage_mask(render(root, source.size, replacement))
            common = ImageChops.darker(original_mask, changed_mask).histogram()[1]
            union = ImageChops.lighter(original_mask, changed_mask).histogram()[1]
            if not union or common / union < 0.99:
                decisions.append(
                    PathDecision(index, before, before, "paint_coverage_rejected")
                )
                continue
            if not same_raster_topology(original_mask, changed_mask, deadline):
                decisions.append(
                    PathDecision(index, before, before, "raster_topology_rejected")
                )
                continue
            other_paint = ImageChops.add(
                ImageChops.subtract(coverage, original_mask), growth
            )
            blocked = other_paint.point([0] + [255] * 255)
            difference = ImageChops.difference(original_mask, changed_mask)
            if ImageChops.multiply(difference, blocked).getbbox():
                decisions.append(
                    PathDecision(index, before, before, "paint_overlap_rejected")
                )
                continue
            growth = ImageChops.lighter(
                growth, ImageChops.subtract(changed_mask, original_mask)
            )
            path.set("d", replacement.attrib["d"])
            decisions.append(PathDecision(index, before, after, "simplified"))
        outcome = tuple(decisions)
        if not any(decision.status == "simplified" for decision in outcome):
            return RefinementResult(
                asset,
                "no_accepted_paths",
                outcome,
                baseline_iou=baseline_iou,
                baseline_error=baseline_error,
            )
        candidate = render(root, source.size)
        candidate_iou = silhouette_iou(source, candidate)
        candidate_error = appearance_error(source, candidate)
        if (
            monotonic() >= deadline
            or candidate_iou < max(0.95, baseline_iou - 0.003)
            or silhouette_iou(baseline, candidate) < 0.995
            or candidate_error > min(0.025, baseline_error + 0.003)
            or not same_raster_topology(
                coverage_mask(baseline), coverage_mask(candidate), deadline
            )
        ):
            return RefinementResult(
                asset,
                "candidate_quality_rejected",
                outcome,
                baseline_iou,
                candidate_iou,
                baseline_error,
                candidate_error,
            )
        encoded: bytes = ET.tostring(root, encoding="utf-8")
        encoded += b"\n"
        if len(encoded) >= len(raw):
            return RefinementResult(
                asset,
                "no_size_reduction",
                outcome,
                baseline_iou,
                candidate_iou,
                baseline_error,
                candidate_error,
            )
        digest = digest_bytes(encoded)
        svg = ArtifactRef(
            key=f"svg/{digest}.svg",
            content_type="image/svg+xml",
            sha256=digest,
            size_bytes=len(encoded),
        )
        provenance = asset.provenance + (
            Option(key="geometry.parent_svg_sha256", value=asset.svg.sha256),
            Option(key="geometry.parent_svg_key", value=asset.svg.key),
            Option(key="geometry.tolerance_px", value=settings.tolerance_px),
            Option(
                key="geometry.path_decisions",
                value=json.dumps(
                    [asdict(decision) for decision in outcome], separators=(",", ":")
                ),
            ),
        )
        refined = VectorAsset(
            id=asset_id(asset.logo_id, asset.strategy, digest),
            logo_id=asset.logo_id,
            strategy=asset.strategy,
            svg=svg,
            view_box=asset.view_box,
            producer=_PRODUCER,
            source_component_ids=asset.source_component_ids,
            provenance=provenance,
            issues=asset.issues,
        )
        if monotonic() >= deadline:
            return RefinementResult(asset, "fit_budget", outcome)
        self._artifacts.publish({svg: encoded})
        return RefinementResult(
            refined,
            "refined",
            outcome,
            baseline_iou,
            candidate_iou,
            baseline_error,
            candidate_error,
        )
