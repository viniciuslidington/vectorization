"""Translate a captured selection into existing engine processing requests."""

from dataclasses import dataclass

from pydantic import TypeAdapter

from ..core import (
    BBox,
    Bounds,
    ComponentKind,
    Config,
    ErrorCode,
    InstanceOutcome,
    InstanceStatus,
    Issue,
    LogoInstance,
    Option,
    Page,
    ProcessingStatus,
    Producer,
    Scope,
    Stage,
    VectorAsset,
    VisualComponent,
)
from ..detection import RASTER_FRAME_METHOD
from ..evaluation._svg import inspect_svg
from ..ingestion import MemoryArtifactStore
from ..pipeline import baseline_pipeline
from .application.document_state import Inspected
from .contracts import Region, Selection

_INVENTORY = TypeAdapter(tuple[VisualComponent, ...])
_JOB_STORE_CAP = 72 * 1024**2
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
    page: Page, region: Region, origins: tuple[LogoInstance, ...]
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
    # Keep required dependencies; the isolator validates their closure and composition.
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


@dataclass(frozen=True)
class ProcessedRegion:
    outcome: InstanceOutcome
    svg: bytes | None = None
    config_digest: str | None = None


def _verified_svg(
    store: MemoryArtifactStore, asset: VectorAsset, config: Config
) -> bytes:
    raw = store.read(asset.svg, max_bytes=config.limits.max_svg_artifact_bytes)
    if not asset.svg.verifies(raw):
        raise ValueError("asset digest mismatch")
    inspect_svg(raw)
    return raw


def process_region(
    inspected: Inspected,
    selection: Selection,
    region: Region,
    config: Config,
    deadline: float,
) -> ProcessedRegion:
    store = inspected.store.fork(max_resident_bytes=_JOB_STORE_CAP)
    page = inspected.document.pages[region.page_index]
    if page.inventory_ref is not None:
        inventory = store.read(
            page.inventory_ref, max_bytes=config.limits.max_inventory_artifact_bytes
        )
        if not page.inventory_ref.verifies(inventory):
            raise ValueError("inventory digest mismatch")
        components = _INVENTORY.validate_json(inventory)
        page = page.model_copy(update={"components": components, "inventory_ref": None})
    originals = inspected.detections[region.page_index].instances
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
    result = baseline_pipeline(store).process_candidate(
        page, logo, effective, deadline=deadline, peers=peers
    )
    if result.status != ProcessingStatus.APPROVED:
        return ProcessedRegion(result, config_digest=effective.digest)
    assert result.asset is not None
    try:
        data = _verified_svg(store, result.asset, effective)
    except Exception:
        return ProcessedRegion(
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
    return ProcessedRegion(result, data, effective.digest)
