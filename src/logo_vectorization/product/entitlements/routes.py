"""FastAPI router for /v2/me/usage (SPEC-15 LIB-10)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from ..identity.models import User
from ..identity.service import require_user
from ..platform.errors import ErrorEnvelopeModel
from .models import UsageSummaryView
from .service import StaticEntitlements


def build_entitlements_router(entitlements: StaticEntitlements) -> APIRouter:
    """Build the /v2/me/usage router."""
    router = APIRouter(
        prefix="/v2",
        responses={
            401: {"model": ErrorEnvelopeModel},
            402: {"model": ErrorEnvelopeModel},
            403: {"model": ErrorEnvelopeModel},
        },
    )

    @router.get("/me/usage", response_model=UsageSummaryView, tags=["me"])
    def get_my_usage(
        user: Annotated[User, Depends(require_user)],
    ) -> UsageSummaryView:
        return entitlements.get_usage_summary(user.id)

    return router
