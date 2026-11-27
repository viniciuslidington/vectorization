"""Resolved, versioned configuration shared at stage boundaries."""

from collections.abc import Mapping
from typing import Annotated

from pydantic import Field, FiniteFloat, field_validator

from ._wire import PositiveFloat, PositiveInt, SchemaVersion, WireModel, canonical_json
from .errors import ErrorCode, Issue, Scope, Stage, StageError
from .identity import digest_bytes

type Scalar = str | int | FiniteFloat | bool | None
type NamespacedKey = Annotated[
    str, Field(pattern=r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
]


class Option(WireModel):
    key: NamespacedKey
    value: Scalar


class Limits(WireModel):
    max_input_bytes: PositiveInt = 25 * 1024 * 1024
    max_pages: PositiveInt = 20
    max_decoded_pixels_per_page: PositiveInt = 25_000_000
    max_preview_edge_px: PositiveInt = 2048
    max_instance_seconds: PositiveFloat = 120.0
    max_document_seconds: PositiveFloat = 600.0
    max_components_per_page: PositiveInt | None = None
    max_path_segments_per_page: PositiveInt | None = None
    max_decompressed_bytes_per_document: PositiveInt | None = None
    max_worker_rss_bytes: PositiveInt | None = None

    @property
    def max_raster_artifact_bytes(self) -> int:
        return self.max_decompressed_bytes_per_document or 256 * 1024**2

    @property
    def max_inventory_artifact_bytes(self) -> int:
        return min(self.max_raster_artifact_bytes, 64 * 1024**2)

    @property
    def max_svg_artifact_bytes(self) -> int:
        return min(self.max_raster_artifact_bytes, 8 * 1024**2)


class Config(WireModel):
    schema_version: SchemaVersion
    limits: Limits = Field(default_factory=Limits)
    options: tuple[Option, ...] = ()

    @field_validator("options")
    @classmethod
    def canonical_options(cls, options: tuple[Option, ...]) -> tuple[Option, ...]:
        if len({option.key for option in options}) != len(options):
            raise ValueError("option keys must be unique")
        return tuple(sorted(options, key=lambda option: option.key))

    @property
    def digest(self) -> str:
        return digest_bytes(canonical_json(self))


def resolve_config(*layers: Mapping[str, Scalar]) -> Config:
    """Resolve flat dotted overrides in precedence order, last layer wins.

    Core limits use the 'limits.' namespace. Adapter options use 'options.'
    followed by a stage-specific key such as 'detection.minimum_area'.
    """
    merged: dict[str, Scalar] = {}
    for layer in layers:
        merged.update(layer)
    limits: dict[str, Scalar] = {}
    options: list[dict[str, Scalar]] = []
    try:
        for key, value in merged.items():
            namespace, _, name = key.partition(".")
            if namespace == "limits":
                limits[name] = value
            elif namespace == "options":
                options.append({"key": name, "value": value})
            else:
                raise ValueError("unknown configuration namespace")
        return Config(
            schema_version=1,
            limits=Limits.model_validate(limits),
            options=tuple(Option.model_validate(option) for option in options),
        )
    except ValueError:
        raise StageError(
            Issue.create(ErrorCode.INVALID_INPUT, Scope.DOCUMENT, Stage.PIPELINE)
        ) from None
