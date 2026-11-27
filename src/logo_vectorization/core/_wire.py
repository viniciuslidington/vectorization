"""Common validation and deterministic wire serialization."""

import json
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    FiniteFloat,
    RootModel,
)

type SHA256 = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
type NonEmpty = Annotated[str, Field(min_length=1)]
type Index = Annotated[int, Field(ge=0)]
type PositiveInt = Annotated[int, Field(gt=0)]
type PositiveFloat = Annotated[FiniteFloat, Field(gt=0)]
type UnitFloat = Annotated[FiniteFloat, Field(ge=0, le=1)]


def require_integer(value: object) -> int:
    if type(value) is not int:
        raise ValueError("value must be an integer")
    return value


type SchemaVersion = Annotated[Literal[1], BeforeValidator(require_integer)]


class WireModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, strict=True, allow_inf_nan=False
    )


class WireRoot[T](RootModel[T]):
    model_config = ConfigDict(frozen=True, strict=True, allow_inf_nan=False)


def canonical_json(value: BaseModel) -> bytes:
    """Serialize the validated value with all defaults and explicit nulls."""
    return json.dumps(
        value.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
