"""Public, serializable stage diagnostics."""

from enum import StrEnum
from typing import Annotated, Self

from pydantic import Field, model_validator

from ._wire import NonEmpty, WireModel


class ErrorCode(StrEnum):
    INVALID_INPUT = "INVALID_INPUT"
    LIMIT_EXCEEDED = "LIMIT_EXCEEDED"
    UNSUPPORTED_FEATURE = "UNSUPPORTED_FEATURE"
    DETECTION_AMBIGUOUS = "DETECTION_AMBIGUOUS"
    EXTRACTION_FAILED = "EXTRACTION_FAILED"
    QUALITY_GATE_FAILED = "QUALITY_GATE_FAILED"
    TIMEOUT = "TIMEOUT"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class Scope(StrEnum):
    DOCUMENT = "document"
    PAGE = "page"
    INSTANCE = "instance"
    ASSET = "asset"


class Stage(StrEnum):
    INGESTION = "ingestion"
    DETECTION = "detection"
    ISOLATION = "isolation"
    EXTRACTION = "extraction"
    TRACING = "tracing"
    REFINEMENT = "refinement"
    EVALUATION = "evaluation"
    EXPORT = "export"
    PIPELINE = "pipeline"


class Severity(StrEnum):
    WARNING = "warning"
    ERROR = "error"


_PUBLIC_MESSAGES = {
    ErrorCode.INVALID_INPUT: "Invalid input.",
    ErrorCode.LIMIT_EXCEEDED: "Resource limit exceeded.",
    ErrorCode.UNSUPPORTED_FEATURE: "Unsupported feature.",
    ErrorCode.DETECTION_AMBIGUOUS: "Logo boundaries require review.",
    ErrorCode.EXTRACTION_FAILED: "Asset reconstruction failed.",
    ErrorCode.QUALITY_GATE_FAILED: "Required quality gate was not met.",
    ErrorCode.TIMEOUT: "Processing deadline expired.",
    ErrorCode.INTERNAL_ERROR: "Unexpected processing failure.",
}


class Issue(WireModel):
    code: ErrorCode
    scope: Scope
    stage: Stage
    affected_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9:_-]+$")] | None = None
    severity: Severity
    message: NonEmpty

    @model_validator(mode="after")
    def validate_public_message(self) -> Self:
        if self.message != _PUBLIC_MESSAGES[self.code]:
            raise ValueError("message must be the public text for its error code")
        return self

    @classmethod
    def create(
        cls,
        code: ErrorCode,
        scope: Scope,
        stage: Stage,
        affected_id: str | None = None,
        *,
        severity: Severity = Severity.ERROR,
    ) -> Self:
        return cls(
            code=code,
            scope=scope,
            stage=stage,
            affected_id=affected_id,
            severity=severity,
            message=_PUBLIC_MESSAGES[code],
        )


class StageError(Exception):
    """Typed stage failure with a public message safe for serialization."""

    def __init__(self, issue: Issue) -> None:
        self.issue = issue
        super().__init__(issue.message)
