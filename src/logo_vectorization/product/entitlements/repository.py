"""Explicit SQL repository for user plans, usage events, and monthly counters."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg

from ..platform.db import fetch_all_dicts, fetch_one_dict
from .models import UsageEventView, UsageKind


class EntitlementsRepository:
    """SQL persistence for `user_plans`, `usage_events`, and `usage_counters`."""

    def get_user_plan(self, conn: psycopg.Connection[Any], user_id: UUID) -> str:
        row = conn.execute(
            "SELECT plan FROM user_plans WHERE user_id = %s",
            (user_id,),
        ).fetchone()
        if row is None or not row[0]:
            return "free"
        return str(row[0])

    def set_user_plan(
        self,
        conn: psycopg.Connection[Any],
        *,
        user_id: UUID,
        plan: str,
        now: datetime,
    ) -> None:
        conn.execute(
            """
            INSERT INTO user_plans (user_id, plan, updated_at)
            VALUES (%s, %s, %s)
            ON CONFLICT (user_id) DO UPDATE SET
                plan = EXCLUDED.plan,
                updated_at = EXCLUDED.updated_at
            """,
            (user_id, plan, now),
        )

    def lock_user_for_quota(self, conn: psycopg.Connection[Any], user_id: UUID) -> bool:
        row = conn.execute(
            "SELECT id FROM users WHERE id = %s FOR UPDATE",
            (user_id,),
        ).fetchone()
        return row is not None

    def get_usage_counter(
        self,
        conn: psycopg.Connection[Any],
        *,
        user_id: UUID,
        period: str,
        kind: UsageKind,
    ) -> int:
        row = conn.execute(
            """
            SELECT total
            FROM usage_counters
            WHERE user_id = %s AND period = %s AND kind = %s
            """,
            (user_id, period, kind),
        ).fetchone()
        return int(row[0]) if row is not None else 0

    def get_active_storage_bytes(
        self, conn: psycopg.Connection[Any], user_id: UUID
    ) -> int:
        row = conn.execute(
            """
            SELECT COALESCE(SUM(size_bytes), 0)
            FROM assets
            WHERE owner_id = %s AND deleted_at IS NULL
            """,
            (user_id,),
        ).fetchone()
        return int(row[0]) if row is not None else 0

    def record_usage_event(
        self,
        conn: psycopg.Connection[Any],
        *,
        event_id: UUID,
        user_id: UUID,
        kind: UsageKind,
        quantity: int,
        ref_id: UUID | None,
        at: datetime,
        period: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO usage_events (id, user_id, kind, quantity, ref_id, at)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (event_id, user_id, kind, quantity, ref_id, at),
        )
        conn.execute(
            """
            INSERT INTO usage_counters (user_id, period, kind, total, updated_at)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (user_id, period, kind) DO UPDATE SET
                total = usage_counters.total + EXCLUDED.total,
                updated_at = EXCLUDED.updated_at
            """,
            (user_id, period, kind, quantity, at),
        )

    def list_usage_events(
        self,
        conn: psycopg.Connection[Any],
        user_id: UUID,
        *,
        limit: int = 1000,
    ) -> list[UsageEventView]:
        rows = fetch_all_dicts(
            conn,
            """
            SELECT id, kind, quantity, ref_id, at
            FROM usage_events
            WHERE user_id = %s
            ORDER BY at DESC, id DESC
            LIMIT %s
            """,
            (user_id, limit),
        )
        return [
            UsageEventView(
                id=row["id"],
                kind=row["kind"],
                quantity=int(row["quantity"]),
                ref_id=row["ref_id"],
                at=row["at"],
            )
            for row in rows
        ]

    def list_usage_counters(
        self, conn: psycopg.Connection[Any], user_id: UUID
    ) -> list[dict[str, Any]]:
        rows = fetch_all_dicts(
            conn,
            """
            SELECT period, kind, total, updated_at
            FROM usage_counters
            WHERE user_id = %s
            ORDER BY period DESC, kind ASC
            """,
            (user_id,),
        )
        return [
            {
                "period": row["period"],
                "kind": row["kind"],
                "total": int(row["total"]),
                "updated_at": row["updated_at"].isoformat(),
            }
            for row in rows
        ]

    def get_period_summary(
        self, conn: psycopg.Connection[Any], *, user_id: UUID, period: str
    ) -> dict[str, int]:
        row = fetch_one_dict(
            conn,
            """
            SELECT
                COALESCE(MAX(total) FILTER (WHERE kind = 'region_processed'), 0) AS regions_used,
                COALESCE(MAX(total) FILTER (WHERE kind = 'document_uploaded'), 0) AS documents_uploaded,
                COALESCE(MAX(total) FILTER (WHERE kind = 'region_approved'), 0) AS regions_approved,
                COALESCE(MAX(total) FILTER (WHERE kind = 'export_generated'), 0) AS exports_generated
            FROM usage_counters
            WHERE user_id = %s AND period = %s
            """,
            (user_id, period),
        )
        if row is None:
            return {
                "regions_used": 0,
                "documents_uploaded": 0,
                "regions_approved": 0,
                "exports_generated": 0,
            }
        return {k: int(v) for k, v in row.items()}
