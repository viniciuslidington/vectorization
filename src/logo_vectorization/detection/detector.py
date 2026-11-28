"""Page-local detector implementing the M00 LogoDetector protocol."""

from collections import Counter
from collections.abc import Mapping
from time import monotonic
from typing import Protocol

from pydantic import TypeAdapter

from logo_vectorization.core import (
    ArtifactRef,
    BBox,
    ComponentKind,
    Config,
    ContentType,
    DetectionResult,
    DetectionStatus,
    ErrorCode,
    InstanceStatus,
    Issue,
    LogoInstance,
    Page,
    Producer,
    RasterRef,
    Scope,
    Severity,
    Stage,
    StageError,
    VisualComponent,
    instance_id,
    reading_order,
)
from logo_vectorization.core.interfaces import ArtifactResolver

from . import _raster
from ._geometry import (
    DetectionLimit,
    Group,
    Options,
    Shape,
    area,
    combined,
    group_shapes,
    overlaps,
)

_VECTOR = Producer(name="native_spacing", version="2")
_RASTER = Producer(name="preview_foreground_spacing", version="1")
RASTER_FRAME_METHOD = Producer(name="preview_raster_frame", version="1")
_INVENTORY = TypeAdapter(tuple[VisualComponent, ...])


class DetectionArtifacts(ArtifactResolver, Protocol):
    def publish(self, artifacts: Mapping[ArtifactRef, bytes]) -> None:
        """Publish verified detector masks as a batch."""
        ...


def _issue(page: Page, code: ErrorCode, *, review: bool = False) -> Issue:
    return Issue.create(
        code,
        Scope.PAGE,
        Stage.DETECTION,
        page.id,
        severity=Severity.WARNING if review else Severity.ERROR,
    )


def _terminal(page: Page, status: DetectionStatus, code: ErrorCode) -> DetectionResult:
    return DetectionResult(page_id=page.id, status=status, issues=(_issue(page, code),))


def _candidate(
    page: Page,
    component_ids: tuple[str, ...],
    shared_ids: tuple[str, ...],
    bbox: BBox,
    method: Producer,
    *,
    review: bool,
    mask: RasterRef | None = None,
) -> LogoInstance:
    return LogoInstance(
        id=instance_id(page.id, 0),
        page_id=page.id,
        bbox=bbox,
        component_ids=component_ids,
        shared_dependency_ids=shared_ids,
        mask=mask,
        method=method,
        status=InstanceStatus.NEEDS_REVIEW if review else InstanceStatus.DETECTED,
        issues=(_issue(page, ErrorCode.DETECTION_AMBIGUOUS, review=True),)
        if review
        else (),
    )


def _result(page: Page, candidates: tuple[LogoInstance, ...]) -> DetectionResult:
    if not candidates:
        return DetectionResult(page_id=page.id, status=DetectionStatus.EMPTY)
    ordered = reading_order(
        candidates, lambda logo: logo.bbox, LogoInstance.candidate_key
    )
    instances = tuple(
        logo.model_copy(update={"id": instance_id(page.id, index)})
        for index, logo in enumerate(ordered)
    )
    if any(logo.status == InstanceStatus.NEEDS_REVIEW for logo in instances):
        return DetectionResult(
            page_id=page.id,
            status=DetectionStatus.NEEDS_REVIEW,
            instances=instances,
            issues=(_issue(page, ErrorCode.DETECTION_AMBIGUOUS, review=True),),
        )
    return DetectionResult(
        page_id=page.id, status=DetectionStatus.DETECTED, instances=instances
    )


def _background(
    page: Page, components: tuple[VisualComponent, ...]
) -> VisualComponent | None:
    first = components[0]
    if first.kind == ComponentKind.PATH and any(
        evidence.paint_order == first.paint_order
        and evidence.alpha == 1
        and evidence.coverage >= 0.95
        and evidence.bbox == first.bbox
        for evidence in page.backgrounds
    ):
        return first
    return None


def _composition_uncertain(page: Page) -> bool:
    return any(feature != "pdf.clipped_paint" for feature in page.unsupported_features)


def _shared(
    inventory: dict[str, VisualComponent],
    primary: tuple[str, ...],
    background: VisualComponent | None,
    bbox: BBox,
) -> tuple[str, ...]:
    seen = set(primary)
    pending = [
        dependency for key in primary for dependency in inventory[key].dependency_ids
    ]
    if background and overlaps(background.bbox, bbox):
        pending.append(background.id)
    while pending:
        key = pending.pop()
        if key not in seen:
            seen.add(key)
            pending.extend(inventory[key].dependency_ids)
    return tuple(
        sorted(seen.difference(primary), key=lambda key: inventory[key].paint_order)
    )


class BaselineDetector:
    """Detect native instances and raster instances with stored foreground masks."""

    def __init__(self, artifacts: DetectionArtifacts | None = None) -> None:
        self._artifacts = artifacts

    def _read(self, ref: ArtifactRef, limit: int) -> bytes:
        if ref.size_bytes is not None and ref.size_bytes > limit:
            raise DetectionLimit(ErrorCode.LIMIT_EXCEEDED)
        if self._artifacts is None:
            raise DetectionLimit(ErrorCode.UNSUPPORTED_FEATURE)
        try:
            data = self._artifacts.resolve(ref)
        except (OSError, KeyError, StageError):
            raise DetectionLimit(ErrorCode.INVALID_INPUT) from None
        if len(data) > limit:
            raise DetectionLimit(ErrorCode.LIMIT_EXCEEDED)
        if not ref.verifies(data):
            raise DetectionLimit(ErrorCode.INVALID_INPUT)
        return data

    def _inventory(self, page: Page, config: Config) -> Page:
        if page.inventory_ref is None:
            return page
        content = self._read(
            page.inventory_ref, config.limits.max_inventory_artifact_bytes
        )
        components = _INVENTORY.validate_json(content)
        return Page.model_validate(
            page.model_dump(exclude={"components", "inventory_ref"})
            | {"components": components}
        )

    def detect_logos(self, page: Page, config: Config) -> DetectionResult:
        if page.content_type == ContentType.EMPTY:
            return DetectionResult(page_id=page.id, status=DetectionStatus.EMPTY)
        if page.content_type == ContentType.UNSUPPORTED:
            return _terminal(
                page, DetectionStatus.UNSUPPORTED, ErrorCode.UNSUPPORTED_FEATURE
            )
        deadline = monotonic() + config.limits.max_document_seconds
        try:
            options = Options.from_config(config)
            page = self._inventory(page, config)
            if not page.components:
                return _terminal(
                    page, DetectionStatus.UNSUPPORTED, ErrorCode.UNSUPPORTED_FEATURE
                )
            background = _background(page, page.components)
            components = tuple(
                component for component in page.components if component != background
            )
            if not components:
                components = page.components
                return _result(
                    page,
                    (
                        _candidate(
                            page,
                            (components[0].id,),
                            (),
                            components[0].bbox,
                            _VECTOR,
                            review=True,
                        ),
                    ),
                )
            if all(component.kind == ComponentKind.IMAGE for component in components):
                return self._raster_result(
                    page, config, options, deadline, components, background
                )
            return self._native_result(page, options, deadline, components, background)
        except DetectionLimit as error:
            status = (
                DetectionStatus.UNSUPPORTED
                if error.code == ErrorCode.UNSUPPORTED_FEATURE
                else DetectionStatus.FAILED
            )
            return _terminal(page, status, error.code)
        except (ValueError, OSError):
            return _terminal(page, DetectionStatus.FAILED, ErrorCode.INVALID_INPUT)

    def _native_result(
        self,
        page: Page,
        options: Options,
        deadline: float,
        components: tuple[VisualComponent, ...],
        background: VisualComponent | None,
    ) -> DetectionResult:
        shapes = tuple(Shape(component.bbox) for component in components)
        uncertain = _composition_uncertain(page) or any(
            component.kind == ComponentKind.IMAGE and area(component.bbox) >= 0.75
            for component in components
        )
        groups = group_shapes(
            shapes,
            page.width,
            page.height,
            options,
            deadline,
            dense_native_row=not uncertain
            and all(
                component.kind in {ComponentKind.PATH, ComponentKind.TEXT}
                for component in components
            ),
        )
        candidates = []
        inventory = {component.id: component for component in page.components}
        for group in groups:
            if monotonic() >= deadline:
                raise DetectionLimit(ErrorCode.TIMEOUT)
            members = tuple(components[index] for index in group.indices)
            bbox = combined(tuple(member.bbox for member in members))
            ids = tuple(member.id for member in members)
            candidates.append(
                _candidate(
                    page,
                    ids,
                    _shared(inventory, ids, background, bbox),
                    bbox,
                    _VECTOR,
                    review=group.review
                    or uncertain
                    or any(member.kind == ComponentKind.OTHER for member in members),
                )
            )
        return _result(page, tuple(candidates))

    def _raster_result(
        self,
        page: Page,
        config: Config,
        options: Options,
        deadline: float,
        components: tuple[VisualComponent, ...],
        background: VisualComponent | None,
    ) -> DetectionResult:
        preview = page.preview
        store = self._artifacts
        if not preview or not store:
            raise DetectionLimit(ErrorCode.UNSUPPORTED_FEATURE)
        pixel_count = preview.width * preview.height
        if (
            pixel_count > config.limits.max_decoded_pixels_per_page
            or max(preview.width, preview.height) > config.limits.max_preview_edge_px
        ):
            raise DetectionLimit(ErrorCode.LIMIT_EXCEEDED)
        payload = self._read(preview.artifact, config.limits.max_raster_artifact_bytes)
        inventory = {component.id: component for component in page.components}
        try:
            foreground = _raster.foreground(payload, preview, options)
        except _raster.UnknownBackdrop:
            bbox = combined(tuple(component.bbox for component in components))
            ids = tuple(component.id for component in components)
            return _result(
                page,
                (
                    _candidate(
                        page,
                        ids,
                        _shared(inventory, ids, background, bbox),
                        bbox,
                        _RASTER,
                        review=True,
                    ),
                ),
            )
        regions = _raster.regions(foreground, options.max_atoms, deadline)
        shapes = tuple(
            Shape(
                _raster.page_box(region.bounds, preview),
                region.pixel_count < pixel_count * options.min_component_area,
            )
            for region in regions
        )
        frame = (
            _raster.framed_indices(regions, foreground.size, deadline)
            if page.native_units == "pixel"
            else ()
        )
        groups = (
            (Group(frame, False),)
            if frame
            else group_shapes(shapes, page.width, page.height, options, deadline)
        )
        if len(groups) * len(components) > options.max_pairs:
            raise DetectionLimit(ErrorCode.LIMIT_EXCEEDED)
        bboxes = tuple(
            combined(tuple(shapes[index].bbox for index in group.indices))
            for group in groups
        )
        memberships = tuple(
            tuple(
                component.id
                for component in components
                if overlaps(component.bbox, bbox)
            )
            for bbox in bboxes
        )
        use = Counter(key for ids in memberships for key in ids)
        artifacts: dict[ArtifactRef, bytes] = {}
        candidates = []
        for group, bbox, members in zip(groups, bboxes, memberships, strict=True):
            parts = tuple(regions[index] for index in group.indices)
            mask, data = _raster.encode_mask(parts, preview, deadline)
            artifacts[mask.artifact] = data
            exclusive = tuple(key for key in members if use[key] == 1)
            dependencies = set(_shared(inventory, members, background, bbox))
            dependencies.update(key for key in members if use[key] > 1)
            shared = tuple(
                sorted(dependencies, key=lambda key: inventory[key].paint_order)
            )
            # Border-derived contrast cannot settle a nearly page-filling ambiguous foreground.
            review = (
                group.review
                or _composition_uncertain(page)
                or not members
                or area(bbox) >= 0.98
            )
            candidates.append(
                _candidate(
                    page,
                    exclusive,
                    shared,
                    bbox,
                    RASTER_FRAME_METHOD if frame else _RASTER,
                    review=review,
                    mask=mask,
                )
            )
        result = _result(page, tuple(candidates))
        if monotonic() >= deadline:
            raise DetectionLimit(ErrorCode.TIMEOUT)
        if artifacts:
            try:
                store.publish(artifacts)
            except StageError as error:
                raise DetectionLimit(error.issue.code) from None
            except OSError:
                raise DetectionLimit(ErrorCode.INTERNAL_ERROR) from None
        return result
