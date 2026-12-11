"""Sandboxed region execution with stage tracking, cancellation, and atomic commit."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from time import monotonic
from uuid import UUID

from pydantic import TypeAdapter

from ..._local_worker import (
    CancellationHandle,
    WorkerCancelledError,
    cancellation_scope,
)
from ...core import (
    BBox,
    Bounds,
    ComponentKind,
    Config,
    DetectionResult,
    Document,
    ErrorCode,
    EvaluationReference,
    InstanceOutcome,
    InstanceStatus,
    IsolatedLogo,
    Issue,
    LogoInstance,
    Option,
    Page,
    ProcessingStatus,
    Producer,
    QualityReport,
    Scope,
    Stage,
    StageError,
    VectorAsset,
    VisualComponent,
    resolve_config,
)
from ...detection import RASTER_FRAME_METHOD, BaselineDetector
from ...evaluation import RasterQualityEvaluator
from ...evaluation._svg import inspect_svg
from ...extraction import NativePdfExtractor
from ...geometry import PolygonRefiner
from ...ingestion import IngestionParser, MemoryArtifactStore
from ...isolation import BaselineIsolator
from ...pipeline._frame import clip_frame
from ...pipeline._reference import make_reference
from ...pipeline.engine import Pipeline
from ...tracing import VTracerRasterTracer
from ..entitlements.service import StaticEntitlements
from ..identity.models import User
from ..library.models import RegionV2, SelectionV2
from ..library.service import LibraryService
from ..platform.clock import Clock, SystemClock
from ..platform.db import DatabasePool
from ..platform.errors import AppError
from ..platform.observability import ProductMetrics
from ..storage.models import BlobStore, asset_svg_key
from .models import JobStage, JobStatus, RegionOutcomeStatus
from .repository import JobRow, ProcessingRepository


def product_config() -> Config:
    return resolve_config({"limits.max_decompressed_bytes_per_document": 32 * 1024**2})


_INVENTORY = TypeAdapter(tuple[VisualComponent, ...])
_SELECTION_ADAPTER = TypeAdapter(SelectionV2)
_JOB_STORE_CAP = 72 * 1024**2
_MAX_OUTPUT_BYTES = 32 * 1024**2
_MANUAL = Producer(name="manual_selection", version="1")


def _inside(outer: BBox, inner: BBox | Bounds) -> bool:
    a, b = outer.root, inner.root
    return (
        a[0] <= b[0] + 1e-9
        and a[1] <= b[1] + 1e-9
        and a[2] >= b[2] - 1e-9
        and a[3] >= b[3] - 1e-9
    )


def _intersects(first: BBox, second: BBox) -> bool:
    a, b = first.root, second.root
    return max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])


def _issue(logo_id: str, code: ErrorCode, stage: Stage) -> Issue:
    return Issue.create(code, Scope.INSTANCE, stage, logo_id)


def _candidate(
    page: Page, region: RegionV2, origins: tuple[LogoInstance, ...]
) -> tuple[LogoInstance, bool]:
    if len(origins) == 1 and region.bbox == origins[0].bbox:
        origin = origins[0]
        if region.confirmed:
            return origin.model_copy(
                update={"status": InstanceStatus.DETECTED, "issues": ()}
            ), True
        return origin, False
    identifier = f"{page.id}:manual:{region.id}"
    available = {
        key
        for origin in origins
        for key in (*origin.component_ids, *origin.shared_dependency_ids)
    }
    native = []
    images = []
    clipped = False
    primary = {key for origin in origins for key in origin.component_ids}
    for part in page.components:
        if part.id not in available or not _intersects(region.bbox, part.bbox):
            continue
        if part.kind == ComponentKind.IMAGE:
            images.append(part.id)
        elif part.id in primary:
            if _inside(region.bbox, part.bbox):
                native.append(part.id)
            else:
                clipped = True
    shared = images + [
        part.id
        for part in page.components
        if part.id in available
        and part.id not in primary
        and part.kind != ComponentKind.IMAGE
    ]
    ambiguous = clipped or not (native or images)
    issues = (
        (_issue(identifier, ErrorCode.DETECTION_AMBIGUOUS, Stage.ISOLATION),)
        if ambiguous
        else ()
    )
    mask = origins[0].mask if len(origins) == 1 and len(images) == 1 else None
    if mask is not None:
        mask_box = mask.to_page.bounds(Bounds((0, 0, mask.width, mask.height)))
        if not _inside(region.bbox, mask_box):
            mask = None
    return LogoInstance(
        id=identifier,
        page_id=page.id,
        bbox=region.bbox,
        method=_MANUAL,
        component_ids=tuple(native),
        shared_dependency_ids=tuple(shared),
        mask=mask,
        status=InstanceStatus.NEEDS_REVIEW if ambiguous else InstanceStatus.DETECTED,
        issues=issues,
    ), True


def _verified_svg(
    store: MemoryArtifactStore, asset: VectorAsset, config: Config
) -> bytes:
    raw = store.read(asset.svg, max_bytes=config.limits.max_svg_artifact_bytes)
    if not asset.svg.verifies(raw):
        raise ValueError("asset digest mismatch")
    inspect_svg(raw)
    return raw


@dataclass(frozen=True)
class ProcessedRegionResult:
    outcome: InstanceOutcome
    svg: bytes | None = None
    config_digest: str | None = None


class _StageTrackingIsolator:
    def __init__(
        self,
        inner: BaselineIsolator,
        *,
        on_stage: Callable[[JobStage], None],
        cancel_handle: CancellationHandle,
        metrics: ProductMetrics,
        clock: Clock,
    ) -> None:
        self._inner = inner
        self._on_stage = on_stage
        self._cancel = cancel_handle
        self._metrics = metrics
        self._clock = clock

    def isolate_logo(
        self,
        page: Page,
        logo: LogoInstance,
        config: Config,
        *,
        peers: tuple[BBox, ...] | None = None,
    ) -> IsolatedLogo:
        self._cancel.check_cancelled()
        self._on_stage("isolating")
        started = self._clock.monotonic()
        isolated = self._inner.isolate_logo(page, logo, config, peers=peers)
        self._metrics.observe_region_stage(
            "isolating", isolated.route.value, self._clock.monotonic() - started
        )
        return isolated


class _StageTrackingExtractor:
    def __init__(
        self,
        inner: NativePdfExtractor,
        *,
        on_stage: Callable[[JobStage], None],
        cancel_handle: CancellationHandle,
        metrics: ProductMetrics,
        clock: Clock,
    ) -> None:
        self._inner = inner
        self._on_stage = on_stage
        self._cancel = cancel_handle
        self._metrics = metrics
        self._clock = clock

    def extract_vector(self, isolated: IsolatedLogo, config: Config) -> VectorAsset:
        self._cancel.check_cancelled()
        self._on_stage("extracting")
        started = self._clock.monotonic()
        try:
            return self._inner.extract_vector(isolated, config)
        finally:
            self._metrics.observe_region_stage(
                "extracting", "native_extraction", self._clock.monotonic() - started
            )


class _StageTrackingTracer:
    def __init__(
        self,
        inner: VTracerRasterTracer,
        *,
        on_stage: Callable[[JobStage], None],
        cancel_handle: CancellationHandle,
        metrics: ProductMetrics,
        clock: Clock,
    ) -> None:
        self._inner = inner
        self._on_stage = on_stage
        self._cancel = cancel_handle
        self._metrics = metrics
        self._clock = clock

    def _call(
        self,
        fn: Callable[[IsolatedLogo, Config], VectorAsset],
        isolated: IsolatedLogo,
        config: Config,
    ) -> VectorAsset:
        self._cancel.check_cancelled()
        self._on_stage("tracing")
        started = self._clock.monotonic()
        try:
            return fn(isolated, config)
        finally:
            self._metrics.observe_region_stage(
                "tracing", "raster_tracing", self._clock.monotonic() - started
            )

    def trace_raster(self, isolated: IsolatedLogo, config: Config) -> VectorAsset:
        return self._call(self._inner.trace_raster, isolated, config)

    def trace_raster_with_mask(
        self, isolated: IsolatedLogo, config: Config
    ) -> VectorAsset:
        return self._call(self._inner.trace_raster_with_mask, isolated, config)

    def trace_raster_compact(
        self, isolated: IsolatedLogo, config: Config
    ) -> VectorAsset:
        return self._call(self._inner.trace_raster_compact, isolated, config)

    def trace_raster_layered(
        self, isolated: IsolatedLogo, config: Config
    ) -> VectorAsset:
        return self._call(self._inner.trace_raster_layered, isolated, config)


class _StageTrackingEvaluator:
    def __init__(
        self,
        inner: RasterQualityEvaluator,
        *,
        on_stage: Callable[[JobStage], None],
        cancel_handle: CancellationHandle,
        metrics: ProductMetrics,
        clock: Clock,
    ) -> None:
        self._inner = inner
        self._on_stage = on_stage
        self._cancel = cancel_handle
        self._metrics = metrics
        self._clock = clock

    def evaluate(
        self, asset: VectorAsset, reference: EvaluationReference, config: Config
    ) -> QualityReport:
        self._cancel.check_cancelled()
        self._on_stage("evaluating")
        started = self._clock.monotonic()
        try:
            return self._inner.evaluate(asset, reference, config)
        finally:
            self._metrics.observe_region_stage(
                "evaluating", asset.strategy.value, self._clock.monotonic() - started
            )


def _tracked_pipeline(
    store: MemoryArtifactStore,
    *,
    on_stage: Callable[[JobStage], None],
    cancel_handle: CancellationHandle,
    metrics: ProductMetrics,
    clock: Clock,
) -> Pipeline:
    tracer = _StageTrackingTracer(
        VTracerRasterTracer(store),
        on_stage=on_stage,
        cancel_handle=cancel_handle,
        metrics=metrics,
        clock=clock,
    )

    def tracked_reference(
        page: Page, logo: IsolatedLogo, asset: VectorAsset, config: Config
    ) -> EvaluationReference:
        cancel_handle.check_cancelled()
        on_stage("evaluating")
        return make_reference(store, page, logo, asset, config)

    return Pipeline(
        IngestionParser(store),
        BaselineDetector(store),
        _StageTrackingIsolator(
            BaselineIsolator(store),
            on_stage=on_stage,
            cancel_handle=cancel_handle,
            metrics=metrics,
            clock=clock,
        ),
        _StageTrackingExtractor(
            NativePdfExtractor(store),
            on_stage=on_stage,
            cancel_handle=cancel_handle,
            metrics=metrics,
            clock=clock,
        ),
        tracer,
        tracked_reference,
        _StageTrackingEvaluator(
            RasterQualityEvaluator(store),
            on_stage=on_stage,
            cancel_handle=cancel_handle,
            metrics=metrics,
            clock=clock,
        ),
        PolygonRefiner(store),
        raster_retry=tracer.trace_raster_with_mask,
        compact_raster=tracer.trace_raster_compact,
        layered_raster=tracer.trace_raster_layered,
        frame_clipper=partial(clip_frame, store),
    )


def process_region_v2(
    *,
    document: Document,
    detections: tuple[DetectionResult, ...],
    artifact_store: MemoryArtifactStore,
    selection: SelectionV2,
    region: RegionV2,
    config: Config,
    deadline: float,
    on_stage: Callable[[JobStage], None],
    cancel_handle: CancellationHandle,
    metrics: ProductMetrics,
    clock: Clock,
) -> ProcessedRegionResult:
    """Execute one selection region using the exact baseline pipeline semantics."""
    cancel_handle.check_cancelled()
    store = artifact_store.fork(max_resident_bytes=_JOB_STORE_CAP)
    page = document.pages[region.page_index]
    if page.inventory_ref is not None:
        inventory = store.read(
            page.inventory_ref, max_bytes=config.limits.max_inventory_artifact_bytes
        )
        if not page.inventory_ref.verifies(inventory):
            raise ValueError("inventory digest mismatch")
        components = _INVENTORY.validate_json(inventory)
        page = page.model_copy(update={"components": components, "inventory_ref": None})
    originals = detections[region.page_index].instances
    origin_by_id = {item.id: item for item in originals}
    logo, edited = _candidate(
        page, region, tuple(origin_by_id[key] for key in region.origin_ids)
    )
    represented = {
        key
        for item in selection.regions
        if item.page_index == page.index
        for key in item.origin_ids
    }
    peers = (
        *(
            item.bbox
            for item in selection.regions
            if item.page_index == page.index and item.id != region.id
        ),
        *(item.bbox for item in originals if item.id not in represented),
    )
    options = {item.key: item for item in config.options}
    options["isolation.background"] = Option(
        key="isolation.background", value=region.background.value
    )
    if edited or logo.method == RASTER_FRAME_METHOD:
        options["isolation.margin"] = Option(key="isolation.margin", value=0.0)
    effective = config.model_copy(
        update={"options": tuple(sorted(options.values(), key=lambda item: item.key))}
    )
    pipeline = _tracked_pipeline(
        store,
        on_stage=on_stage,
        cancel_handle=cancel_handle,
        metrics=metrics,
        clock=clock,
    )
    result = pipeline.process_candidate(
        page, logo, effective, deadline=deadline, peers=peers
    )
    cancel_handle.check_cancelled()
    if result.status != ProcessingStatus.APPROVED:
        return ProcessedRegionResult(result, config_digest=effective.digest)
    assert result.asset is not None
    try:
        data = _verified_svg(store, result.asset, effective)
    except Exception:
        return ProcessedRegionResult(
            InstanceOutcome(
                logo_id=result.logo_id,
                status=ProcessingStatus.FAILED,
                asset=result.asset,
                report=result.report,
                issues=(
                    *result.issues,
                    _issue(result.logo_id, ErrorCode.INVALID_INPUT, Stage.EXPORT),
                ),
            ),
            config_digest=effective.digest,
        )
    return ProcessedRegionResult(result, data, effective.digest)


def run_region(
    *,
    document: Document,
    detections: tuple[DetectionResult, ...],
    artifact_store: MemoryArtifactStore,
    selection: SelectionV2,
    region: RegionV2,
    config: Config,
    deadline: float,
    on_stage: Callable[[JobStage], None],
    cancel_handle: CancellationHandle,
    metrics: ProductMetrics,
    clock: Clock,
) -> ProcessedRegionResult:
    """Execute one region inside `cancellation_scope`, converting StageError cleanly."""
    with cancellation_scope(cancel_handle):
        try:
            cancel_handle.check_cancelled()
            if monotonic() >= deadline:
                raise StageError(
                    Issue.create(
                        ErrorCode.TIMEOUT,
                        Scope.INSTANCE,
                        Stage.PIPELINE,
                        f"region:{region.id}",
                    )
                )
            return process_region_v2(
                document=document,
                detections=detections,
                artifact_store=artifact_store,
                selection=selection,
                region=region,
                config=config,
                deadline=deadline,
                on_stage=on_stage,
                cancel_handle=cancel_handle,
                metrics=metrics,
                clock=clock,
            )
        except WorkerCancelledError:
            raise
        except Exception as error:
            code = (
                error.issue.code
                if isinstance(error, StageError)
                else ErrorCode.INTERNAL_ERROR
            )
            synthetic = f"region:{region.id}"
            return ProcessedRegionResult(
                InstanceOutcome(
                    logo_id=synthetic,
                    status=ProcessingStatus.FAILED,
                    issues=(
                        Issue.create(code, Scope.INSTANCE, Stage.PIPELINE, synthetic),
                    ),
                )
            )


def _region_status_from_outcome(status: ProcessingStatus) -> RegionOutcomeStatus:
    mapping: dict[ProcessingStatus, RegionOutcomeStatus] = {
        ProcessingStatus.APPROVED: "approved",
        ProcessingStatus.NEEDS_REVIEW: "needs_review",
        ProcessingStatus.FAILED: "failed",
        ProcessingStatus.NOT_PROCESSED: "not_processed",
    }
    return mapping[status]


class JobRunner:
    """Executes claimed `process` jobs region-by-region with resume and atomic commits."""

    def __init__(
        self,
        *,
        db: DatabasePool,
        library: LibraryService,
        entitlements: StaticEntitlements,
        blob_store: BlobStore,
        metrics: ProductMetrics,
        clock: Clock | None = None,
        config: Config | None = None,
        lease_ttl_s: float = 60.0,
        region_executor: Callable[..., ProcessedRegionResult] | None = None,
    ) -> None:
        self._db = db
        self._library = library
        self._entitlements = entitlements
        self._blobs = blob_store
        self._metrics = metrics
        self._clock = clock or SystemClock()
        self._config = config or product_config()
        self._lease_ttl_s = lease_ttl_s
        self._repo = ProcessingRepository()
        self._execute_region = region_executor or run_region

    def run_process_job(
        self,
        job: JobRow,
        *,
        worker_id: str,
        cancel_handle: CancellationHandle,
    ) -> None:
        """Load document snapshot, skip completed regions, run remaining regions atomically."""
        if job.document_id is None:
            raise ValueError("Process job requires document_id")

        project_id = self._library.get_document_project_id(
            owner_id=job.owner_id, document_id=job.document_id
        )
        document, detections, _, artifact_store = (
            self._library.load_document_for_processing(
                owner_id=job.owner_id, document_id=job.document_id
            )
        )
        selection = _SELECTION_ADAPTER.validate_python(job.selection, strict=False)
        enabled_regions = [region for region in selection.regions if region.enabled]

        with self._db.connect() as conn:
            existing_regions = self._repo.list_job_regions(conn, job.id)
        done_region_ids = {r.region_id for r in existing_regions}

        deadline = monotonic() + self._config.limits.max_document_seconds
        user = User(
            id=job.owner_id,
            email_verified=True,
            token_version=0,
            status="active",
        )

        last_reported_stage: list[JobStage | None] = [job.stage]

        def on_stage(stage: JobStage) -> None:
            if last_reported_stage[0] == stage:
                return
            last_reported_stage[0] = stage
            with self._db.transaction() as conn:
                self._repo.update_stage(
                    conn,
                    job_id=job.id,
                    worker_id=worker_id,
                    stage=stage,
                    now=self._clock.now(),
                )

        for position, region in enumerate(enabled_regions):
            cancel_handle.check_cancelled()
            if region.id in done_region_ids:
                continue

            try:
                processed = self._execute_region(
                    document=document,
                    detections=detections,
                    artifact_store=artifact_store,
                    selection=selection,
                    region=region,
                    config=self._config,
                    deadline=deadline,
                    on_stage=on_stage,
                    cancel_handle=cancel_handle,
                    metrics=self._metrics,
                    clock=self._clock,
                )
            except StageError as err:
                synthetic = f"region:{region.id}"
                processed = ProcessedRegionResult(
                    InstanceOutcome(
                        logo_id=synthetic,
                        status=ProcessingStatus.FAILED,
                        issues=(err.issue,),
                    )
                )
            cancel_handle.check_cancelled()
            self._persist_region_atomically(
                job=job,
                user=user,
                project_id=project_id,
                position=position,
                region=region,
                processed=processed,
                worker_id=worker_id,
                cancel_handle=cancel_handle,
            )

        # Handle edge case where all regions were already recorded prior to resume
        if len(done_region_ids) >= len(enabled_regions):
            with self._db.transaction() as conn:
                current = self._repo.get_job_by_id(conn, job.id, for_update=True)
                if current is not None and current.status == "running":
                    regions = self._repo.list_job_regions(conn, job.id)
                    approved = sum(1 for r in regions if r.status == "approved")
                    final_status: JobStatus = (
                        "completed"
                        if approved == current.total
                        else "partial"
                        if approved > 0
                        else "failed"
                    )
                    self._repo.complete_non_region_job(
                        conn,
                        job_id=job.id,
                        worker_id=worker_id,
                        status=final_status,
                        now=self._clock.now(),
                    )

    def _persist_region_atomically(
        self,
        *,
        job: JobRow,
        user: User,
        project_id: UUID,
        position: int,
        region: RegionV2,
        processed: ProcessedRegionResult,
        worker_id: str,
        cancel_handle: CancellationHandle,
    ) -> None:
        outcome = processed.outcome
        svg_bytes = processed.svg
        if outcome.status == ProcessingStatus.APPROVED and (
            svg_bytes is None or len(svg_bytes) > _MAX_OUTPUT_BYTES
        ):
            code = (
                ErrorCode.INTERNAL_ERROR
                if svg_bytes is None
                else ErrorCode.LIMIT_EXCEEDED
            )
            outcome = outcome.model_copy(
                update={
                    "status": ProcessingStatus.FAILED,
                    "issues": (
                        *outcome.issues,
                        Issue.create(
                            code, Scope.INSTANCE, Stage.PIPELINE, outcome.logo_id
                        ),
                    ),
                }
            )
            svg_bytes = None

        now = self._clock.now()
        created_asset_blob_key: str | None = None

        try:
            with self._db.transaction() as conn:
                current = self._repo.get_job_by_id(conn, job.id, for_update=True)
                if (
                    current is None
                    or current.status != "running"
                    or current.lease_owner != worker_id
                    or current.cancel_requested_at is not None
                    or cancel_handle.is_cancelled()
                ):
                    raise WorkerCancelledError(
                        "Job cancelled or lease lost before region commit."
                    )

                self._entitlements.record_usage(
                    conn,
                    user_id=job.owner_id,
                    kind="region_processed",
                    quantity=1,
                    ref_id=job.id,
                    at=now,
                )

                asset_id: UUID | None = None
                if (
                    outcome.status == ProcessingStatus.APPROVED
                    and svg_bytes is not None
                ):
                    assert outcome.asset is not None
                    x0, y0, x1, y1 = outcome.asset.view_box.root
                    view_box = {
                        "x": x0,
                        "y": y0,
                        "width": x1 - x0,
                        "height": y1 - y0,
                        "bounds": [x0, y0, x1, y1],
                    }
                    quality = (
                        outcome.report.model_dump(mode="json")
                        if outcome.report is not None
                        else {}
                    )
                    try:
                        asset_detail = self._library.create_asset(
                            user=user,
                            project_id=project_id,
                            document_id=job.document_id,
                            svg_bytes=svg_bytes,
                            strategy=outcome.asset.strategy.value,
                            job_id=job.id,
                            region_id=region.id,
                            view_box=view_box,
                            quality=quality,
                            conn=conn,
                        )
                        asset_id = asset_detail.id
                        created_asset_blob_key = asset_svg_key(
                            job.owner_id, asset_detail.id
                        )
                    except AppError as exc:
                        if exc.code != "QUOTA_EXCEEDED":
                            raise
                        outcome = outcome.model_copy(
                            update={
                                "status": ProcessingStatus.FAILED,
                                "issues": (
                                    *outcome.issues,
                                    Issue.create(
                                        ErrorCode.LIMIT_EXCEEDED,
                                        Scope.INSTANCE,
                                        Stage.EXPORT,
                                        outcome.logo_id,
                                    ),
                                ),
                            }
                        )

                region_status = _region_status_from_outcome(outcome.status)
                updated = self._repo.record_region_and_advance(
                    conn,
                    job_id=job.id,
                    worker_id=worker_id,
                    position=position,
                    region_id=region.id,
                    region_status=region_status,
                    outcome_payload=outcome.model_dump(mode="json"),
                    effective_config_digest=processed.config_digest,
                    asset_id=asset_id,
                    now=now,
                    lease_ttl_s=self._lease_ttl_s,
                )
                if updated is None:
                    raise WorkerCancelledError(
                        "Job cancelled or lease lost during region commit."
                    )
                self._metrics.inc_region_outcome(region_status)
        except BaseException:
            if created_asset_blob_key is not None:
                self._blobs.delete_prefix(created_asset_blob_key)
            raise
