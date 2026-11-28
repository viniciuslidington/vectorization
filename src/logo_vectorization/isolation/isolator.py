"""Isolate one detected mark while preserving the original paint and pixels."""

from math import isclose

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from logo_vectorization.core import (
    BackgroundPolicy,
    BBox,
    Bounds,
    ComponentKind,
    Config,
    ContentType,
    DetectionResult,
    ErrorCode,
    Frame,
    InstanceStatus,
    IsolatedLogo,
    Issue,
    LogoInstance,
    Page,
    Route,
    Scope,
    Severity,
    Stage,
    StageError,
    Support,
    Transform,
    VisualComponent,
    local_to_page,
    pixel_bounds,
)
from logo_vectorization.detection import RASTER_FRAME_METHOD

from ._crop import Crop, CropError, CropRequest, IsolationArtifacts, create_crop
from ._selection import PaintRole, make_selector

_PAGE = BBox((0, 0, 1, 1))
_INVENTORY = TypeAdapter(tuple[VisualComponent, ...])
_LOCAL_TYPES = {
    ContentType.VECTOR: Route.NATIVE_EXTRACTION,
    ContentType.RASTER: Route.RASTER_TRACING,
    ContentType.HYBRID: Route.HYBRID,
}


class _Options(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    margin: float = Field(0.04, ge=0, le=1)
    background: BackgroundPolicy = BackgroundPolicy.PRESERVE

    @classmethod
    def from_config(cls, config: Config) -> "_Options":
        options = {
            option.key.removeprefix("isolation."): option.value
            for option in config.options
            if option.key.startswith("isolation.")
        }
        if "background" in options:
            value = options["background"]
            if not isinstance(value, str):
                raise ValueError("background policy must be a string")
            options["background"] = BackgroundPolicy(value)
        return cls.model_validate(options)


def _issue(logo: LogoInstance, code: ErrorCode, *, review: bool = False) -> Issue:
    return Issue.create(
        code,
        Scope.INSTANCE,
        Stage.ISOLATION,
        logo.id,
        severity=Severity.WARNING if review else Severity.ERROR,
    )


def _overlap(first: BBox, second: BBox) -> bool:
    a, b = first.root, second.root
    return (
        min(a[2], b[2]) - max(a[0], b[0]) > 1e-12
        and min(a[3], b[3]) - max(a[1], b[1]) > 1e-12
    )


def _contains(outer: BBox, inner: BBox) -> bool:
    a, b = outer.root, inner.root
    return (
        a[0] <= b[0] + 1e-12
        and a[1] <= b[1] + 1e-12
        and a[2] + 1e-12 >= b[2]
        and a[3] + 1e-12 >= b[3]
    )


def _intersection(a: BBox, b: BBox) -> BBox:
    x0, y0, x1, y1 = a.root
    left, top, right, bottom = b.root
    return BBox((max(x0, left), max(y0, top), min(x1, right), min(y1, bottom)))


def _union(boxes: tuple[BBox, ...]) -> BBox:
    return BBox(
        (
            min(box.root[0] for box in boxes),
            min(box.root[1] for box in boxes),
            max(box.root[2] for box in boxes),
            max(box.root[3] for box in boxes),
        )
    )


def _page_box(transform: Transform, bounds: Bounds) -> BBox:
    x0, y0, x1, y1 = transform.bounds(bounds).root
    if x0 < -1e-8 or y0 < -1e-8 or x1 > 1 + 1e-8 or y1 > 1 + 1e-8:
        raise ValueError("mapped bounds extend outside the page")
    return BBox((max(0, x0), max(0, y0), min(1, x1), min(1, y1)))


def _margin(
    box: BBox, neighbors: tuple[BBox, ...], requested: float
) -> tuple[BBox, tuple[str, ...]]:
    x0, y0, x1, y1 = box.root
    dx, dy = (x1 - x0) * requested, (y1 - y0) * requested

    def padded(factor: float) -> BBox:
        return BBox(
            (
                max(0, x0 - dx * factor),
                max(0, y0 - dy * factor),
                min(1, x1 + dx * factor),
                min(1, y1 + dy * factor),
            )
        )

    evidence = []
    if x0 < dx or y0 < dy or 1 - x1 < dx or 1 - y1 < dy:
        evidence.append("margin_clipped_to_page")
    target = padded(1)
    if any(_overlap(target, neighbor) for neighbor in neighbors):
        lower, upper = 0.0, 1.0
        for _ in range(24):
            trial = (lower + upper) / 2
            if any(_overlap(padded(trial), neighbor) for neighbor in neighbors):
                upper = trial
            else:
                lower = trial
        target = padded(lower)
        evidence.append("margin_reduced_for_neighbor")
    return target, tuple(evidence)


def _backdrops(page: Page, primary: set[str]) -> set[str]:
    ordinals = {
        background.paint_order
        for background in page.backgrounds
        if background.paint_order is not None
        and background.alpha == 1
        and background.coverage >= 0.95
    }
    return {
        component.id
        for component in page.components
        if component.paint_order in ordinals
        and component.kind == ComponentKind.PATH
        and component.id not in primary
    }


def _closure(inventory: dict[str, VisualComponent], selected: set[str]) -> set[str]:
    known = set(selected)
    pending = list(selected)
    while pending:
        component = inventory[pending.pop()]
        for key in component.dependency_ids:
            if key not in known:
                known.add(key)
                pending.append(key)
    return known


def _local_type(parts: tuple[VisualComponent, ...]) -> ContentType:
    kinds = {part.kind for part in parts}
    if ComponentKind.OTHER in kinds or not kinds:
        return ContentType.UNSUPPORTED
    if ComponentKind.IMAGE not in kinds:
        return ContentType.VECTOR
    if len(kinds) == 1:
        return ContentType.RASTER
    return ContentType.HYBRID


def _pixel_candidate(
    page: Page, part: VisualComponent
) -> tuple[int, int, BBox, int | None]:
    if page.native_units == "pixel":
        if part.source_ref.adapter.name != "pillow" or (
            int(page.width),
            int(page.height),
        ) != (page.width, page.height):
            raise CropError(ErrorCode.UNSUPPORTED_FEATURE)
        return int(page.width), int(page.height), _PAGE, None
    options = {item.key: item.value for item in part.metadata}
    width, height, number = (
        options.get(f"pdf.{name}") for name in ("width", "height", "number")
    )
    a, b, c, d = (options.get(f"pdf.image_transform_{index}") for index in range(4))
    if (
        part.source_ref.adapter.name != "pymupdf"
        or page.rotation
        or type(width) is not int
        or type(height) is not int
        or type(number) is not int
        or not isinstance(a, (float, int))
        or not isinstance(d, (float, int))
        or b != 0
        or c != 0
        or a <= 0
        or d <= 0
    ):
        raise CropError(ErrorCode.UNSUPPORTED_FEATURE)
    if not all(
        isclose(raw, visible, abs_tol=1e-7, rel_tol=0)
        for raw, visible in zip(
            page.native_to_page.bounds(part.native_bbox).root,
            part.bbox.root,
            strict=True,
        )
    ):
        raise CropError(ErrorCode.UNSUPPORTED_FEATURE)
    return width, height, part.bbox, number


class BaselineIsolator:
    """Produce v1 isolation inputs for extraction and tracing."""

    def __init__(self, artifacts: IsolationArtifacts | None = None) -> None:
        self._artifacts = artifacts

    def isolate_page(
        self, page: Page, result: DetectionResult, config: Config
    ) -> tuple[IsolatedLogo, ...]:
        """Use peer instance boxes when isolating an entire page."""
        if result.page_id != page.id:
            raise StageError(
                Issue.create(
                    ErrorCode.INVALID_INPUT, Scope.PAGE, Stage.ISOLATION, page.id
                )
            )
        page = self._inventory(page, config)
        return tuple(
            self._isolate(
                page,
                logo,
                config,
                tuple(other.bbox for other in result.instances if other.id != logo.id),
            )
            for logo in result.instances
        )

    def _inventory(self, page: Page, config: Config) -> Page:
        if page.inventory_ref is None:
            return page
        try:
            store = self._artifacts
            if store is None:
                raise CropError(ErrorCode.UNSUPPORTED_FEATURE)
            ref = page.inventory_ref
            limit = config.limits.max_inventory_artifact_bytes
            if ref.size_bytes is not None and ref.size_bytes > limit:
                raise CropError(ErrorCode.LIMIT_EXCEEDED)
            data = store.read(ref, max_bytes=limit)
            if len(data) > limit:
                raise CropError(ErrorCode.LIMIT_EXCEEDED)
            if not ref.verifies(data):
                raise CropError(ErrorCode.INVALID_INPUT)
            components = _INVENTORY.validate_json(data)
            return Page.model_validate(
                page.model_dump(exclude={"components", "inventory_ref"})
                | {"components": components}
            )
        except (OSError, ValidationError):
            code = ErrorCode.INVALID_INPUT
        except CropError as error:
            code = error.code
        except StageError as error:
            code = error.issue.code
        raise StageError(
            Issue.create(code, Scope.PAGE, Stage.ISOLATION, page.id)
        ) from None

    def isolate_logo(
        self,
        page: Page,
        logo: LogoInstance,
        config: Config,
        *,
        peers: tuple[BBox, ...] | None = None,
    ) -> IsolatedLogo:
        return self._isolate(self._inventory(page, config), logo, config, peers)

    def _crop(
        self,
        config: Config,
        page: Page,
        image: VisualComponent,
        bounds: BBox,
        content: BBox,
        neighbors: tuple[BBox, ...],
    ) -> tuple[Crop, BBox, bool]:
        store = self._artifacts
        if store is None:
            raise CropError(ErrorCode.UNSUPPORTED_FEATURE)
        width, height, placement, number = _pixel_candidate(page, image)
        if width <= 0 or height <= 0:
            raise CropError(ErrorCode.INVALID_INPUT)
        display = local_to_page(
            Frame.DISPLAY_PIXELS, Bounds((0, 0, width, height)), placement
        )
        reduced = False
        for box in (bounds, content):
            pixels = display.inverse().bounds(_intersection(placement, box)).root
            rounded = tuple(
                float(round(value))
                if isclose(value, round(value), abs_tol=1e-8, rel_tol=0)
                else value
                for value in pixels
            )
            pixel_crop = pixel_bounds(
                Bounds((rounded[0], rounded[1], rounded[2], rounded[3])),
                width,
                height,
                clip=True,
            ).bounds
            mapped = _page_box(display, Bounds(pixel_crop.root))
            if not any(_overlap(mapped, neighbor) for neighbor in neighbors):
                crop = create_crop(
                    store,
                    image.source_ref.artifact,
                    CropRequest(
                        width=width,
                        height=height,
                        bounds=pixel_crop,
                        config=config,
                        page_index=page.index if number is not None else None,
                        image_number=number,
                    ),
                    display,
                )
                return crop, mapped, reduced
            reduced = True
        raise CropError(ErrorCode.DETECTION_AMBIGUOUS)

    def _isolate(
        self,
        page: Page,
        logo: LogoInstance,
        config: Config,
        peers: tuple[BBox, ...] | None,
    ) -> IsolatedLogo:
        try:
            policy = _Options.from_config(config)
            return self._build(page, logo, config, peers, policy)
        except (ValueError, KeyError, TypeError):
            raise StageError(_issue(logo, ErrorCode.INVALID_INPUT)) from None

    def _build(
        self,
        page: Page,
        logo: LogoInstance,
        config: Config,
        peers: tuple[BBox, ...] | None,
        options: _Options,
    ) -> IsolatedLogo:
        if logo.page_id != page.id:
            raise ValueError("instance belongs to another page")
        inventory = {component.id: component for component in page.components}
        primary = set(logo.component_ids)
        backdrops = _backdrops(page, primary)
        selected = _closure(
            inventory, primary | set(logo.shared_dependency_ids) | backdrops
        )
        if not selected:
            raise ValueError("instance has no source selection")
        paints = tuple(
            component for component in page.components if component.id in selected
        )
        origin = paints[0].source_ref
        if any(
            part.source_ref.artifact != origin.artifact
            or part.source_ref.page_index != page.index
            for part in paints
        ):
            raise ValueError("selected paints belong to different sources")
        content = (logo.bbox,) + tuple(
            part.bbox
            for part in paints
            if part.id in primary
            and not (logo.mask and part.kind == ComponentKind.IMAGE)
        )
        if logo.mask:
            content += (
                _page_box(
                    logo.mask.to_page, Bounds((0, 0, logo.mask.width, logo.mask.height))
                ),
            )
        core = _union(content)
        neighbors = (peers or ()) + tuple(
            component.bbox
            for component in page.components
            if component.id not in selected
        )
        evidence: list[str] = []
        issues: list[Issue] = []
        margin = options.margin
        if (
            peers is None
            and logo.mask
            and any(
                part.id in logo.shared_dependency_ids
                and part.kind == ComponentKind.IMAGE
                for part in paints
            )
        ):
            margin = 0
            if options.margin:
                evidence.append("margin_disabled_without_raster_peers")
        bounds, margin_evidence = _margin(core, neighbors, margin)
        evidence.extend(margin_evidence)
        if logo.status == InstanceStatus.NEEDS_REVIEW or any(
            _overlap(core, neighbor) for neighbor in neighbors
        ):
            issues.append(_issue(logo, ErrorCode.DETECTION_AMBIGUOUS, review=True))
            evidence.append("unresolved_ownership")
            bounds = core
        if any(
            feature != "pdf.clipped_paint" for feature in page.unsupported_features
        ) or any(
            part.support == Support.UNSUPPORTED
            or part.support == Support.UNKNOWN
            and part.kind != ComponentKind.TEXT
            for part in paints
        ):
            issues.append(_issue(logo, ErrorCode.UNSUPPORTED_FEATURE, review=True))
            evidence.append("unsupported_composition")

        background = options.background
        if background == BackgroundPolicy.NEEDS_REVIEW:
            issues.append(_issue(logo, ErrorCode.DETECTION_AMBIGUOUS, review=True))
            evidence.append("background_review_requested")
        if backdrops and background == BackgroundPolicy.TRANSPARENT and not issues:
            evidence.append("shared_backdrop_omitted")
        elif backdrops:
            evidence.append("shared_backdrop_retained")

        omit = backdrops if "shared_backdrop_omitted" in evidence else set()
        parts = tuple(part for part in paints if part.id not in omit)
        local_type = _local_type(parts)
        images = tuple(part for part in parts if part.kind == ComponentKind.IMAGE)
        crop = None
        if not issues and (
            local_type == ContentType.RASTER or local_type == ContentType.HYBRID
        ):
            try:
                if len(images) != 1:
                    raise CropError(ErrorCode.UNSUPPORTED_FEATURE)
                crop, mapped, reduced = self._crop(
                    config, page, images[0], bounds, core, neighbors
                )
                if reduced:
                    evidence.append("pixel_margin_reduced_for_neighbor")
                if local_type == ContentType.RASTER:
                    # Pixel rounding may widen a crop, but the geometry still includes the original mark.
                    bounds = _union((core, mapped))
                if (
                    background == BackgroundPolicy.TRANSPARENT
                    and not omit
                    and not crop.transparent_border
                ):
                    if logo.method == RASTER_FRAME_METHOD:
                        evidence.append("closed_frame_requires_contour")
                    else:
                        background = BackgroundPolicy.NEEDS_REVIEW
                        evidence.append("baked_background_requires_review")
                        issues.append(
                            _issue(logo, ErrorCode.DETECTION_AMBIGUOUS, review=True)
                        )
            except (CropError, StageError) as error:
                code = error.code if isinstance(error, CropError) else error.issue.code
                evidence.append("original_raster_crop_unavailable")
                issues.append(_issue(logo, code, review=True))
        if background == BackgroundPolicy.TRANSPARENT and issues:
            background = BackgroundPolicy.NEEDS_REVIEW
            if omit:
                omit.clear()
                evidence.remove("shared_backdrop_omitted")
                evidence.append("shared_backdrop_retained")
                local_type = _local_type(paints)
        if local_type not in _LOCAL_TYPES and not issues:
            issues.append(_issue(logo, ErrorCode.UNSUPPORTED_FEATURE, review=True))

        roles = tuple(
            (
                part,
                (
                    PaintRole.PRIMARY
                    if part.id in primary
                    else PaintRole.REMOVED_BACKDROP
                    if part.id in omit
                    else PaintRole.BACKDROP
                    if part.id in backdrops
                    else PaintRole.SHARED
                ),
            )
            for part in paints
        )
        x0, y0, x1, y1 = bounds.root
        local = Bounds((0, 0, page.width * (x1 - x0), page.height * (y1 - y0)))
        if crop and self._artifacts:
            try:
                self._artifacts.publish({crop.ref.artifact: crop.data})
            except StageError as error:
                raise StageError(_issue(logo, error.issue.code)) from None
            except OSError:
                raise StageError(_issue(logo, ErrorCode.INTERNAL_ERROR)) from None
        return IsolatedLogo(
            logo_id=logo.id,
            source_ref=make_selector(roles),
            bbox=bounds,
            local_to_page=local_to_page(Frame.SVG_LOCAL, local, bounds),
            local_type=local_type,
            background=background,
            route=Route.NEEDS_REVIEW if issues else _LOCAL_TYPES[local_type],
            composition_evidence=tuple(evidence),
            issues=tuple(issues),
            crop=crop.ref if crop else None,
            mask=logo.mask,
        )
