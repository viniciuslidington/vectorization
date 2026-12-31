"""Plan limits, actions, Entitlements port, and usage schemas (SPEC-15 LIB-09, LIB-10)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from ..identity.models import User, UserId

type UsageKind = Literal[
    "document_uploaded",
    "region_processed",
    "region_approved",
    "export_generated",
    "storage_delta",
]


class Action(StrEnum):
    """Protected product actions subject to plan limits or quotas."""

    UPLOAD = "upload"
    CREATE_JOB = "create_job"
    PROCESS_REGION = "process_region"
    EXPORT = "export"
    STORAGE = "storage"


@dataclass(frozen=True)
class Limits:
    """Resource and quota limits for a subscription plan (SPEC-15 LIB-09)."""

    max_file_bytes: int = 25 * 1024 * 1024
    max_pages: int = 20
    monthly_regions: int = 50
    max_concurrent_jobs: int = 1
    storage_bytes: int = 200 * 1024 * 1024
    source_retention_days: int = 30
    max_print_dpi: int = 300
    print_exports_require_verified_email: bool = True
    uploads_per_hour: int = 10


FREE_LIMITS = Limits()

PLAN_LIMITS: dict[str, Limits] = {
    "free": FREE_LIMITS,
}


class Entitlements(Protocol):
    """Port for resolving user plan limits and enforcing usage quotas."""

    def limits_for(self, user_id: UserId) -> Limits:
        """Return the effective Limits for `user_id`."""
        ...

    def plan_for(self, user_id: UserId) -> str:
        """Return the active plan identifier for `user_id`."""
        ...

    def check(
        self,
        user: User,
        action: Action,
        *,
        quantity: int = 1,
        reserved: int = 0,
        file_bytes: int = 0,
    ) -> None:
        """Enforce limits/quotas for `action`, raising AppError on denial."""
        ...


class UsageSummaryView(BaseModel):
    """Response contract for GET /v2/me/usage."""

    model_config = ConfigDict(frozen=True)

    plan: str
    period: str
    resets_at: datetime
    regions_used: int
    regions_limit: int
    storage_bytes_used: int
    storage_bytes_limit: int
    max_file_bytes: int
    max_pages: int
    max_print_dpi: int
    print_exports_require_verified_email: bool
    uploads_per_hour: int
    source_retention_days: int


class UsageEventView(BaseModel):
    """Single usage event entry included in account data exports."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    kind: UsageKind
    quantity: int
    ref_id: UUID | None
    at: datetime
