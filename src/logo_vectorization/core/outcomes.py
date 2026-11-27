"""Stage outcomes, quality reports and manifest graph validation."""

from enum import StrEnum
from typing import Self

from pydantic import FiniteFloat, model_validator

from ._wire import SHA256, Index, NonEmpty, SchemaVersion, WireModel
from .errors import ErrorCode, Issue
from .identity import instance_id, reading_order
from .models import (
    ArtifactRef,
    Document,
    EvaluationSettings,
    InstanceStatus,
    LogoInstance,
    Producer,
    ReferenceKind,
    VectorAsset,
)


class DetectionStatus(StrEnum):
    DETECTED = "detected"
    EMPTY = "empty"
    NEEDS_REVIEW = "needs_review"
    UNSUPPORTED = "unsupported"
    FAILED = "failed"


class DetectionResult(WireModel):
    page_id: NonEmpty
    status: DetectionStatus
    instances: tuple[LogoInstance, ...] = ()
    issues: tuple[Issue, ...] = ()

    @model_validator(mode="after")
    def validate_detection(self) -> Self:
        match self.status:
            case DetectionStatus.DETECTED:
                if not self.instances or any(
                    instance.status != InstanceStatus.DETECTED
                    for instance in self.instances
                ):
                    raise ValueError("detected page must contain confirmed detections")
            case DetectionStatus.NEEDS_REVIEW:
                if not self.issues:
                    raise ValueError("page under review requires issue evidence")
            case _:
                if self.instances:
                    raise ValueError(
                        "empty, unsupported and failed pages cannot contain detections"
                    )
                if self.status != DetectionStatus.EMPTY and not self.issues:
                    raise ValueError(
                        "unsupported and failed pages require issue evidence"
                    )

        if self.status == DetectionStatus.UNSUPPORTED and not any(
            issue.code == ErrorCode.UNSUPPORTED_FEATURE for issue in self.issues
        ):
            raise ValueError(
                "unsupported detection requires an unsupported feature issue"
            )
        if self.instances != reading_order(
            self.instances, lambda logo: logo.bbox, LogoInstance.candidate_key
        ):
            raise ValueError("instances must be in canonical reading order")
        primary: set[str] = set()
        for ordinal, instance in enumerate(self.instances):
            if instance.page_id != self.page_id or instance.id != instance_id(
                self.page_id, ordinal
            ):
                raise ValueError(
                    "instance ID must match page and reading-order ordinal"
                )
            if instance.status == InstanceStatus.DETECTED:
                if primary.intersection(instance.component_ids):
                    raise ValueError(
                        "primary components cannot have two committed owners"
                    )
                primary.update(instance.component_ids)
        return self


class QualityStatus(StrEnum):
    PASSED = "passed"
    NEEDS_REVIEW = "needs_review"
    FAILED = "failed"


class Comparison(StrEnum):
    MINIMUM = "minimum"
    MAXIMUM = "maximum"


class MetricLimit(WireModel):
    comparison: Comparison
    bound: FiniteFloat

    def accepts(self, value: float) -> bool:
        if self.comparison == Comparison.MINIMUM:
            return value >= self.bound
        return value <= self.bound


class Metric(WireModel):
    name: NonEmpty
    unit: NonEmpty
    value: FiniteFloat | None
    unavailable_reason: NonEmpty | None = None
    required: bool
    limit: MetricLimit | None = None

    @model_validator(mode="after")
    def validate_availability(self) -> Self:
        if (self.value is None) != (self.unavailable_reason is not None):
            raise ValueError(
                "only unavailable metrics must carry an unavailable reason"
            )
        return self

    def blocks_approval(self) -> bool:
        return self.required and (
            self.value is None
            or (self.limit is not None and not self.limit.accepts(self.value))
        )


class QualityReport(WireModel):
    asset_id: NonEmpty
    evaluator: Producer
    reference_kind: ReferenceKind
    settings: EvaluationSettings
    metrics: tuple[Metric, ...]
    status: QualityStatus
    critical_failures: tuple[Issue, ...] = ()
    issues: tuple[Issue, ...] = ()

    @model_validator(mode="after")
    def validate_gates(self) -> Self:
        if len({metric.name for metric in self.metrics}) != len(self.metrics):
            raise ValueError("metric names must be unique")
        if self.status == QualityStatus.PASSED and (
            not any(metric.required for metric in self.metrics)
            or any(metric.blocks_approval() for metric in self.metrics)
            or self.critical_failures
        ):
            raise ValueError(
                "approval requires measured passing gates and no critical failures"
            )
        return self


class ProcessingStatus(StrEnum):
    APPROVED = "approved"
    NEEDS_REVIEW = "needs_review"
    FAILED = "failed"
    NOT_PROCESSED = "not_processed"


class InstanceOutcome(WireModel):
    logo_id: NonEmpty
    status: ProcessingStatus
    asset: VectorAsset | None = None
    report: QualityReport | None = None
    issues: tuple[Issue, ...] = ()

    @model_validator(mode="after")
    def validate_processing(self) -> Self:
        if self.asset and self.asset.logo_id != self.logo_id:
            raise ValueError("asset belongs to another logo")
        if self.report and (
            self.asset is None or self.report.asset_id != self.asset.id
        ):
            raise ValueError("report belongs to another asset")
        if self.status == ProcessingStatus.APPROVED:
            if self.report is None or self.report.status != QualityStatus.PASSED:
                raise ValueError("approved instance requires a passing report")
        elif not self.issues and (
            self.report is None or self.report.status == QualityStatus.PASSED
        ):
            raise ValueError("unapproved instance requires diagnostic evidence")
        if self.status == ProcessingStatus.NOT_PROCESSED and (
            self.asset or self.report
        ):
            raise ValueError("unprocessed instance cannot carry output")
        return self


class RunStatus(StrEnum):
    EMPTY = "empty"
    COMPLETED = "completed"
    PARTIAL = "partial"
    FAILED = "failed"
    UNSUPPORTED = "unsupported"
    NEEDS_REVIEW = "needs_review"


class RunSummary(WireModel):
    status: RunStatus
    detected_count: Index
    review_count: Index
    approved_count: Index

    @classmethod
    def from_outcomes(
        cls,
        detections: tuple[DetectionResult, ...],
        outcomes: tuple[InstanceOutcome, ...],
    ) -> Self:
        page_statuses = {detection.status for detection in detections}
        outcome_statuses = {outcome.status for outcome in outcomes}
        approved = sum(
            outcome.status == ProcessingStatus.APPROVED for outcome in outcomes
        )
        if approved:
            complete_pages = page_statuses <= {
                DetectionStatus.DETECTED,
                DetectionStatus.EMPTY,
            }
            status = (
                RunStatus.COMPLETED
                if complete_pages and approved == len(outcomes)
                else RunStatus.PARTIAL
            )
        elif page_statuses == {DetectionStatus.EMPTY}:
            status = RunStatus.EMPTY
        elif (
            DetectionStatus.FAILED in page_statuses
            or ProcessingStatus.FAILED in outcome_statuses
            or ProcessingStatus.NOT_PROCESSED in outcome_statuses
        ):
            status = RunStatus.FAILED
        elif page_statuses <= {DetectionStatus.EMPTY, DetectionStatus.UNSUPPORTED}:
            status = RunStatus.UNSUPPORTED
        else:
            status = RunStatus.NEEDS_REVIEW
        return cls(
            status=status,
            detected_count=sum(
                logo.status == InstanceStatus.DETECTED
                for detection in detections
                for logo in detection.instances
            ),
            review_count=sum(
                outcome.status == ProcessingStatus.NEEDS_REVIEW for outcome in outcomes
            ),
            approved_count=approved,
        )


class RunResult(WireModel):
    document: Document
    detections: tuple[DetectionResult, ...]
    outcomes: tuple[InstanceOutcome, ...]
    summary: RunSummary
    issues: tuple[Issue, ...] = ()

    @model_validator(mode="after")
    def validate_graph(self) -> Self:
        if tuple(page.id for page in self.document.pages) != tuple(
            result.page_id for result in self.detections
        ):
            raise ValueError("each document page requires an ordered detection outcome")
        logos = tuple(logo for result in self.detections for logo in result.instances)
        if tuple(logo.id for logo in logos) != tuple(
            outcome.logo_id for outcome in self.outcomes
        ):
            raise ValueError("each candidate requires an ordered processing outcome")
        if self.summary != RunSummary.from_outcomes(self.detections, self.outcomes):
            raise ValueError("run summary does not match outcomes")
        for page, detection in zip(self.document.pages, self.detections, strict=True):
            if page.inventory_ref is not None:
                continue
            component_ids = {component.id for component in page.components}
            for logo in detection.instances:
                if not component_ids.issuperset(
                    logo.component_ids + logo.shared_dependency_ids
                ):
                    raise ValueError(
                        "detection references unknown or cross-page components"
                    )
        for logo, outcome in zip(logos, self.outcomes, strict=True):
            if (
                logo.status == InstanceStatus.NEEDS_REVIEW
                and outcome.status == ProcessingStatus.APPROVED
            ):
                raise ValueError("unresolved detection cannot be approved")
            if outcome.asset and not set(
                logo.component_ids + logo.shared_dependency_ids
            ).issuperset(outcome.asset.source_component_ids):
                raise ValueError(
                    "asset provenance references components outside its instance"
                )
        return self


class Manifest(RunResult):
    schema_version: SchemaVersion
    config_digest: SHA256
    artifacts: tuple[ArtifactRef, ...] = ()

    @model_validator(mode="after")
    def validate_artifacts(self) -> Self:
        by_key = {artifact.key: artifact for artifact in self.artifacts}
        if len(by_key) != len(self.artifacts):
            raise ValueError("artifact keys must be unique")
        for outcome in self.outcomes:
            if outcome.status == ProcessingStatus.APPROVED:
                assert outcome.asset is not None
                svg = outcome.asset.svg
                if by_key.get(svg.key) != svg:
                    raise ValueError(
                        "approved SVG must be present in manifest artifacts"
                    )
        return self
