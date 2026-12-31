"""StaticEntitlements service and transactional usage metering (LIB-09, LIB-10, LCH-04)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import psycopg

from ..identity.models import User, UserId
from ..platform.clock import Clock, SystemClock
from ..platform.db import DatabasePool
from ..platform.errors import AppError
from ..platform.ids import IdGenerator, Uuid7Generator
from ..platform.ratelimit import RateLimiter
from .models import (
    FREE_LIMITS,
    PLAN_LIMITS,
    Action,
    Limits,
    UsageKind,
    UsageSummaryView,
)
from .repository import EntitlementsRepository


def period_for(dt: datetime) -> str:
    """Format a UTC datetime into the YYYYMM usage counter period key."""
    return dt.astimezone(UTC).strftime("%Y%m")


def next_period_reset(dt: datetime) -> datetime:
    """Return the UTC timestamp when the current monthly quota resets."""
    utc = dt.astimezone(UTC)
    if utc.month == 12:
        return datetime(utc.year + 1, 1, 1, 0, 0, 0, tzinfo=UTC)
    return datetime(utc.year, utc.month + 1, 1, 0, 0, 0, tzinfo=UTC)


class StaticEntitlements:
    """Initial Entitlements implementation backed by `user_plans` and static plan constants."""

    def __init__(
        self,
        *,
        db: DatabasePool,
        rate_limiter: RateLimiter,
        clock: Clock | None = None,
        id_gen: IdGenerator | None = None,
        free_limits: Limits | None = None,
    ) -> None:
        self._db = db
        self._rate_limiter = rate_limiter
        self._clock = clock or SystemClock()
        self._ids = id_gen or Uuid7Generator(self._clock)
        self._repo = EntitlementsRepository()
        self._plan_limits = dict(PLAN_LIMITS)
        if free_limits is not None:
            self._plan_limits["free"] = free_limits

    def plan_for(self, user_id: UserId) -> str:
        with self._db.connect() as conn:
            return self._repo.get_user_plan(conn, user_id)

    def limits_for(
        self, user_id: UserId, *, conn: psycopg.Connection[Any] | None = None
    ) -> Limits:
        if conn is not None:
            _, limits = self._limits_with_conn(conn, user_id)
            return limits
        plan = self.plan_for(user_id)
        return self._plan_limits.get(plan, self._plan_limits.get("free", FREE_LIMITS))

    def _limits_with_conn(
        self, conn: psycopg.Connection[Any], user_id: UserId
    ) -> tuple[str, Limits]:
        plan = self._repo.get_user_plan(conn, user_id)
        return plan, self._plan_limits.get(
            plan, self._plan_limits.get("free", FREE_LIMITS)
        )

    def check(
        self,
        user: User,
        action: Action,
        *,
        quantity: int = 1,
        reserved: int = 0,
        file_bytes: int = 0,
        conn: psycopg.Connection[Any] | None = None,
    ) -> None:
        """Raise unless `quantity` fits next to past usage and `reserved` pending work."""
        if conn is not None:
            self._check_with_conn(
                conn,
                user,
                action,
                quantity=quantity,
                reserved=reserved,
                file_bytes=file_bytes,
            )
            return
        with self._db.connect() as read_conn:
            self._check_with_conn(
                read_conn,
                user,
                action,
                quantity=quantity,
                reserved=reserved,
                file_bytes=file_bytes,
            )

    def _check_with_conn(
        self,
        conn: psycopg.Connection[Any],
        user: User,
        action: Action,
        *,
        quantity: int,
        reserved: int = 0,
        file_bytes: int,
    ) -> None:
        _, limits = self._limits_with_conn(conn, user.id)
        now = self._clock.now()
        period = period_for(now)
        resets_at = next_period_reset(now)

        if action == Action.UPLOAD:
            if file_bytes > limits.max_file_bytes:
                raise AppError(
                    413,
                    "LIMIT_EXCEEDED",
                    f"Arquivo excede o limite de {limits.max_file_bytes} bytes do plano.",
                )
            rl = self._rate_limiter.consume(
                f"upload:user:{user.id}",
                limit=limits.uploads_per_hour,
                window_seconds=3600,
            )
            if not rl.allowed:
                raise AppError(
                    429,
                    "RATE_LIMITED",
                    "Limite de envios por hora atingido. Aguarde antes de enviar novamente.",
                    headers={"Retry-After": str(rl.retry_after_seconds)},
                    details={"retry_after": rl.retry_after_seconds},
                )
            return

        if action in {Action.CREATE_JOB, Action.PROCESS_REGION}:
            used = self._repo.get_usage_counter(
                conn, user_id=user.id, period=period, kind="region_processed"
            )
            used += reserved
            if used + quantity > limits.monthly_regions:
                raise AppError(
                    402,
                    "QUOTA_EXCEEDED",
                    "Cota mensal de regiões processadas excedida.",
                    details={
                        "limit": limits.monthly_regions,
                        "used": used,
                        "resets_at": resets_at.isoformat(),
                    },
                )
            return

        if action == Action.STORAGE:
            used_bytes = self._repo.get_active_storage_bytes(conn, user.id)
            if used_bytes + quantity > limits.storage_bytes:
                raise AppError(
                    402,
                    "QUOTA_EXCEEDED",
                    "Seu espaço de armazenamento de logos foi atingido.",
                    details={
                        "limit": limits.storage_bytes,
                        "used": used_bytes,
                        "resets_at": resets_at.isoformat(),
                    },
                )
            return

        if action == Action.EXPORT:
            if limits.print_exports_require_verified_email and not user.email_verified:
                raise AppError(
                    403,
                    "EMAIL_NOT_VERIFIED",
                    "Verifique seu email para exportar arquivos para impressão.",
                )
            return

    def record_usage(
        self,
        conn: psycopg.Connection[Any],
        *,
        user_id: UserId,
        kind: UsageKind,
        quantity: int,
        ref_id: UUID | None = None,
        at: datetime | None = None,
    ) -> None:
        """Record a usage event and update the period counter inside `conn`."""
        ts = at or self._clock.now()
        self._repo.record_usage_event(
            conn,
            event_id=self._ids.new_id(),
            user_id=user_id,
            kind=kind,
            quantity=quantity,
            ref_id=ref_id,
            at=ts,
            period=period_for(ts),
        )

    def consume_region_quota(
        self,
        user: User,
        *,
        quantity: int = 1,
        ref_id: UUID | None = None,
    ) -> None:
        """Atomically check monthly region quota (with row lock) and record usage."""
        with self._db.transaction() as conn:
            self._repo.lock_user_for_quota(conn, user.id)
            self._check_with_conn(
                conn,
                user,
                Action.PROCESS_REGION,
                quantity=quantity,
                file_bytes=0,
            )
            self.record_usage(
                conn,
                user_id=user.id,
                kind="region_processed",
                quantity=quantity,
                ref_id=ref_id,
            )

    def get_usage_summary(self, user_id: UserId) -> UsageSummaryView:
        now = self._clock.now()
        period = period_for(now)
        resets_at = next_period_reset(now)
        with self._db.connect() as conn:
            plan, limits = self._limits_with_conn(conn, user_id)
            counts = self._repo.get_period_summary(conn, user_id=user_id, period=period)
            storage_used = self._repo.get_active_storage_bytes(conn, user_id)
        return UsageSummaryView(
            plan=plan,
            period=period,
            resets_at=resets_at,
            regions_used=counts["regions_used"],
            regions_limit=limits.monthly_regions,
            storage_bytes_used=storage_used,
            storage_bytes_limit=limits.storage_bytes,
            max_file_bytes=limits.max_file_bytes,
            max_pages=limits.max_pages,
            max_print_dpi=limits.max_print_dpi,
            print_exports_require_verified_email=limits.print_exports_require_verified_email,
            uploads_per_hour=limits.uploads_per_hour,
            source_retention_days=limits.source_retention_days,
        )

    def collect_usage_export(self, user_id: UserId) -> dict[str, Any]:
        """Collect usage counters and history for GET /v2/me/export (LCH-03)."""
        with self._db.connect() as conn:
            plan = self._repo.get_user_plan(conn, user_id)
            counters = self._repo.list_usage_counters(conn, user_id)
            events = self._repo.list_usage_events(conn, user_id)
        return {
            "plan": plan,
            "counters": counters,
            "events": [
                {
                    "id": str(ev.id),
                    "kind": ev.kind,
                    "quantity": ev.quantity,
                    "ref_id": str(ev.ref_id) if ev.ref_id is not None else None,
                    "at": ev.at.isoformat(),
                }
                for ev in events
            ],
        }


__all__ = [
    "StaticEntitlements",
    "next_period_reset",
    "period_for",
]
