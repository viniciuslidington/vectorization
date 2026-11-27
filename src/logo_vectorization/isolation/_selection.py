"""A versioned composite source selector stored in the existing v1 contract."""

from enum import StrEnum

from logo_vectorization.core import (
    IsolatedLogo,
    Producer,
    SourceSelector,
    VisualComponent,
)
from logo_vectorization.core._wire import NonEmpty, WireModel, canonical_json

_PRODUCER = Producer(name="isolation_selection", version="1")


class PaintRole(StrEnum):
    PRIMARY = "primary"
    SHARED = "shared"
    BACKDROP = "backdrop"
    REMOVED_BACKDROP = "removed_backdrop"


class SelectedPaint(WireModel):
    component_id: NonEmpty
    adapter: Producer
    object_key: NonEmpty
    role: PaintRole


class PaintSelection(WireModel):
    paints: tuple[SelectedPaint, ...]


def make_selector(
    members: tuple[tuple[VisualComponent, PaintRole], ...],
) -> SourceSelector:
    origin = members[0][0].source_ref
    paints = tuple(
        SelectedPaint(
            component_id=component.id,
            adapter=component.source_ref.adapter,
            object_key=component.source_ref.object_key,
            role=role,
        )
        for component, role in members
    )
    return SourceSelector(
        artifact=origin.artifact,
        page_index=origin.page_index,
        adapter=_PRODUCER,
        object_key=canonical_json(PaintSelection(paints=paints)).decode(),
    )


def read_selection(logo: IsolatedLogo) -> PaintSelection:
    """Decode paint IDs, native selectors and composition roles in paint order."""
    if logo.source_ref.adapter != _PRODUCER:
        raise ValueError("unsupported isolation selection producer")
    return PaintSelection.model_validate_json(logo.source_ref.object_key)
