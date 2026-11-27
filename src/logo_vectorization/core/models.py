"""Validated source, instance, reconstruction and reference contracts."""

import json
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from ._wire import (
    SHA256,
    Index,
    NonEmpty,
    PositiveFloat,
    PositiveInt,
    UnitFloat,
    WireModel,
)
from .config import Option
from .coordinates import BBox, Bounds, Frame, Rotation, Transform
from .errors import Issue
from .identity import asset_id, component_id, digest_bytes, document_id, page_id

_KEY_SEGMENT = r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*"
type ArtifactKey = Annotated[
    str, Field(pattern=rf"^{_KEY_SEGMENT}(?:/{_KEY_SEGMENT})*$")
]


class SourceFormat(StrEnum):
    PDF = "pdf"
    PNG = "png"
    JPEG = "jpeg"
    WEBP = "webp"


class ContentType(StrEnum):
    VECTOR = "vector"
    RASTER = "raster"
    HYBRID = "hybrid"
    EMPTY = "empty"
    UNSUPPORTED = "unsupported"


class ComponentKind(StrEnum):
    PATH = "path"
    IMAGE = "image"
    TEXT = "text"
    OTHER = "other"


class Support(StrEnum):
    SUPPORTED = "supported"
    UNSUPPORTED = "unsupported"
    UNKNOWN = "unknown"


class BackgroundPolicy(StrEnum):
    PRESERVE = "preserve"
    TRANSPARENT = "transparent"
    NEEDS_REVIEW = "needs_review"


class Strategy(StrEnum):
    NATIVE_EXTRACTION = "native_extraction"
    RASTER_TRACING = "raster_tracing"
    HYBRID = "hybrid"


class Route(StrEnum):
    NATIVE_EXTRACTION = "native_extraction"
    RASTER_TRACING = "raster_tracing"
    HYBRID = "hybrid"
    NEEDS_REVIEW = "needs_review"


class ArtifactRef(WireModel):
    key: ArtifactKey
    content_type: Annotated[str, Field(pattern=r"^[a-z0-9.+-]+/[a-z0-9.+-]+$")]
    sha256: SHA256
    size_bytes: Index | None = None

    def verifies(self, content: bytes) -> bool:
        return (
            self.size_bytes is None or self.size_bytes == len(content)
        ) and self.sha256 == digest_bytes(content)


class SourceInput(WireModel):
    artifact: ArtifactRef
    declared_format: SourceFormat | None = None


class Producer(WireModel):
    name: NonEmpty
    version: NonEmpty


class SourceSelector(WireModel):
    artifact: ArtifactRef
    page_index: Index
    adapter: Producer
    object_key: NonEmpty


class RasterRef(WireModel):
    artifact: ArtifactRef
    width: PositiveInt
    height: PositiveInt
    to_page: Transform

    @model_validator(mode="after")
    def validate_mapping(self) -> Self:
        raster_frames = {
            Frame.SOURCE_PIXELS,
            Frame.DISPLAY_PIXELS,
            Frame.PREVIEW_PIXELS,
            Frame.CROP_PIXELS,
        }
        if (
            self.to_page.source not in raster_frames
            or self.to_page.target != Frame.PAGE_NORMALIZED
        ):
            raise ValueError("raster mapping must map a pixel frame to the page")
        return self


class BackgroundEvidence(WireModel):
    bbox: BBox
    coverage: UnitFloat
    paint_order: Index | None = None
    srgb: tuple[UnitFloat, UnitFloat, UnitFloat] | None = None
    alpha: UnitFloat | None = None


class VisualComponent(WireModel):
    id: NonEmpty
    page_id: NonEmpty
    bbox: BBox
    native_bbox: Bounds
    native_frame: Frame
    kind: ComponentKind
    source_ref: SourceSelector
    paint_order: Index
    support: Support
    dependency_ids: tuple[NonEmpty, ...] = ()
    metadata: tuple[Option, ...] = ()

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        if self.id != component_id(self.page_id, self.paint_order):
            raise ValueError("component ID must derive from page and paint order")
        if self.id in self.dependency_ids or len(set(self.dependency_ids)) != len(
            self.dependency_ids
        ):
            raise ValueError("component dependencies must be unique and exclude self")
        return self


class Page(WireModel):
    id: NonEmpty
    index: Index
    width: PositiveFloat
    height: PositiveFloat
    native_units: Literal["pdf_user_unit", "pixel"]
    native_bounds: Bounds
    rotation: Rotation = 0
    content_type: ContentType
    native_to_page: Transform
    components: tuple[VisualComponent, ...] = ()
    inventory_ref: ArtifactRef | None = None
    preview: RasterRef | None = None
    backgrounds: tuple[BackgroundEvidence, ...] = ()
    unsupported_features: tuple[NonEmpty, ...] = ()
    metadata: tuple[Option, ...] = ()

    @model_validator(mode="after")
    def validate_inventory(self) -> Self:
        expected_frame = (
            Frame.PDF_USER
            if self.native_units == "pdf_user_unit"
            else Frame.SOURCE_PIXELS
        )
        if (
            self.native_to_page.source != expected_frame
            or self.native_to_page.target != Frame.PAGE_NORMALIZED
        ):
            raise ValueError(
                "native mapping must map the page's native frame to the page"
            )
        if self.preview and self.preview.to_page.source != Frame.PREVIEW_PIXELS:
            raise ValueError("page preview must use the preview pixel frame")
        if self.components and self.inventory_ref:
            raise ValueError("inventory must be inline or external")
        orders = [component.paint_order for component in self.components]
        if orders != sorted(set(orders)):
            raise ValueError("components must have unique ascending paint orders")
        component_ids = {component.id for component in self.components}
        for component in self.components:
            if (
                component.page_id != self.id
                or component.source_ref.page_index != self.index
            ):
                raise ValueError("component belongs to another page")
            if not component_ids.issuperset(component.dependency_ids):
                raise ValueError("unknown component dependency")
        return self


class Document(WireModel):
    id: NonEmpty
    sha256: SHA256
    source_format: SourceFormat
    source_ref: ArtifactRef
    pages: Annotated[tuple[Page, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        if self.id != document_id(self.sha256) or self.source_ref.sha256 != self.sha256:
            raise ValueError("document identity must derive from the source digest")
        for index, page in enumerate(self.pages):
            if page.index != index or page.id != page_id(self.id, index):
                raise ValueError(
                    "page identity must match the document and zero-based order"
                )
            if any(
                component.source_ref.artifact != self.source_ref
                for component in page.components
            ):
                raise ValueError("component references another document")
        return self


class ScoreKind(StrEnum):
    HEURISTIC = "heuristic"
    CALIBRATED = "calibrated"


class Score(WireModel):
    value: UnitFloat
    kind: ScoreKind
    method: Producer
    held_out_calibration: ArtifactRef | None = None

    @model_validator(mode="after")
    def validate_calibration(self) -> Self:
        if (self.kind == ScoreKind.CALIBRATED) != (
            self.held_out_calibration is not None
        ):
            raise ValueError(
                "only a calibrated score has a held-out calibration reference"
            )
        return self


class InstanceStatus(StrEnum):
    DETECTED = "detected"
    NEEDS_REVIEW = "needs_review"


class LogoInstance(WireModel):
    id: NonEmpty
    page_id: NonEmpty
    bbox: BBox
    component_ids: tuple[NonEmpty, ...] = ()
    shared_dependency_ids: tuple[NonEmpty, ...] = ()
    mask: RasterRef | None = None
    method: Producer
    score: Score | None = None
    status: InstanceStatus
    issues: tuple[Issue, ...] = ()

    def candidate_key(self) -> str:
        """Return source-derived evidence for ties, independent of assigned IDs."""
        return json.dumps(
            (
                sorted(self.component_ids),
                sorted(self.shared_dependency_ids),
                self.mask.artifact.sha256 if self.mask else None,
                self.method.name,
                self.method.version,
            ),
            separators=(",", ":"),
        )

    @model_validator(mode="after")
    def validate_membership(self) -> Self:
        membership = self.component_ids + self.shared_dependency_ids
        if len(set(membership)) != len(membership):
            raise ValueError(
                "primary and shared membership must be unique and disjoint"
            )
        if self.status == InstanceStatus.NEEDS_REVIEW and not self.issues:
            raise ValueError("review candidate requires issue evidence")
        return self


class IsolatedLogo(WireModel):
    logo_id: NonEmpty
    source_ref: SourceSelector
    bbox: BBox
    crop: RasterRef | None = None
    mask: RasterRef | None = None
    local_to_page: Transform
    local_type: ContentType
    background: BackgroundPolicy
    route: Route
    composition_evidence: tuple[NonEmpty, ...] = ()
    issues: tuple[Issue, ...] = ()

    @model_validator(mode="after")
    def validate_isolation(self) -> Self:
        if (
            self.local_to_page.source != Frame.SVG_LOCAL
            or self.local_to_page.target != Frame.PAGE_NORMALIZED
        ):
            raise ValueError("local mapping must map SVG local to the page")
        if self.crop and self.crop.to_page.source != Frame.CROP_PIXELS:
            raise ValueError("isolation crop must use the crop pixel frame")
        route_types = {
            Route.NATIVE_EXTRACTION: ContentType.VECTOR,
            Route.RASTER_TRACING: ContentType.RASTER,
            Route.HYBRID: ContentType.HYBRID,
        }
        if self.route in route_types and self.local_type != route_types[self.route]:
            raise ValueError("active route must agree with local content")
        if (
            self.background == BackgroundPolicy.NEEDS_REVIEW
            and self.route != Route.NEEDS_REVIEW
            or self.route == Route.NEEDS_REVIEW
            and not self.issues
        ):
            raise ValueError("review routing requires explicit issue evidence")
        return self


class VectorAsset(WireModel):
    id: NonEmpty
    logo_id: NonEmpty
    strategy: Strategy
    svg: ArtifactRef
    view_box: Bounds
    producer: Producer
    source_component_ids: tuple[NonEmpty, ...] = ()
    provenance: tuple[Option, ...] = ()
    issues: tuple[Issue, ...] = ()

    @model_validator(mode="after")
    def validate_asset(self) -> Self:
        if self.id != asset_id(self.logo_id, self.strategy, self.svg.sha256):
            raise ValueError("asset ID must derive from logo, strategy and SVG digest")
        if self.svg.content_type != "image/svg+xml":
            raise ValueError("asset must reference an SVG")
        return self


class ReferenceKind(StrEnum):
    GROUND_TRUTH = "ground_truth"
    PROXY = "proxy"


class EvaluationSettings(WireModel):
    renderer: Producer
    width: PositiveInt
    height: PositiveInt
    backgrounds_srgb: tuple[tuple[UnitFloat, UnitFloat, UnitFloat], ...] = ()


class EvaluationReference(WireModel):
    logo_id: NonEmpty
    source_ref: SourceSelector | None = None
    raster: RasterRef | None = None
    mask: RasterRef | None = None
    bbox: BBox
    local_to_page: Transform
    background: BackgroundPolicy
    kind: ReferenceKind
    settings: EvaluationSettings

    @model_validator(mode="after")
    def validate_reference(self) -> Self:
        if not (self.source_ref or self.raster or self.mask):
            raise ValueError("evaluation reference requires source, raster or mask")
        if (
            self.local_to_page.source != Frame.SVG_LOCAL
            or self.local_to_page.target != Frame.PAGE_NORMALIZED
        ):
            raise ValueError("evaluation canvas must map SVG local to the page")
        return self
