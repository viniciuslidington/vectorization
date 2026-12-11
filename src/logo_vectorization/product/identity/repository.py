"""Explicit SQL repository for identity, sessions, tokens, OAuth links, and audit events."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

import psycopg
from psycopg.errors import UniqueViolation

from ..platform.db import fetch_all_dicts, fetch_one_dict
from .models import UserStatus


@dataclass(frozen=True)
class UserRow:
    id: UUID
    email: str
    email_verified_at: datetime | None
    password_hash: str | None
    display_name: str
    status: UserStatus
    token_version: int
    terms_version: str | None
    accepted_at: datetime | None
    mfa_enabled: bool
    created_at: datetime
    updated_at: datetime
    last_login_at: datetime | None


@dataclass(frozen=True)
class UserAuthState:
    token_version: int
    email_verified: bool
    status: UserStatus


@dataclass(frozen=True)
class SessionRow:
    id: UUID
    user_id: UUID
    family_id: UUID
    refresh_hash: bytes
    previous_hash: bytes | None
    rotated_at: datetime | None
    created_at: datetime
    last_used_at: datetime
    idle_expires_at: datetime
    absolute_expires_at: datetime
    revoked_at: datetime | None
    revoked_reason: str | None
    user_agent: str
    ip_prefix: str | None


def _to_user_row(row: dict[str, Any]) -> UserRow:
    return UserRow(
        id=row["id"],
        email=str(row["email"]),
        email_verified_at=row["email_verified_at"],
        password_hash=row["password_hash"],
        display_name=row["display_name"],
        status=row["status"],
        token_version=int(row["token_version"]),
        terms_version=row["terms_version"],
        accepted_at=row["accepted_at"],
        mfa_enabled=bool(row["mfa_enabled"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        last_login_at=row["last_login_at"],
    )


def _to_session_row(row: dict[str, Any]) -> SessionRow:
    return SessionRow(
        id=row["id"],
        user_id=row["user_id"],
        family_id=row["family_id"],
        refresh_hash=bytes(row["refresh_hash"]),
        previous_hash=bytes(row["previous_hash"])
        if row["previous_hash"] is not None
        else None,
        rotated_at=row["rotated_at"],
        created_at=row["created_at"],
        last_used_at=row["last_used_at"],
        idle_expires_at=row["idle_expires_at"],
        absolute_expires_at=row["absolute_expires_at"],
        revoked_at=row["revoked_at"],
        revoked_reason=row["revoked_reason"],
        user_agent=row["user_agent"],
        ip_prefix=str(row["ip_prefix"]) if row["ip_prefix"] is not None else None,
    )


class EmailAlreadyExistsError(Exception):
    """Raised when creating a user violates the unique email constraint."""


class IdentityRepository:
    """SQL persistence operations for the identity domain."""

    def get_user_by_id(
        self, conn: psycopg.Connection[Any], user_id: UUID
    ) -> UserRow | None:
        row = fetch_one_dict(
            conn,
            """
            SELECT id, email, email_verified_at, password_hash, display_name,
                   status, token_version, terms_version, accepted_at, mfa_enabled,
                   created_at, updated_at, last_login_at
            FROM users
            WHERE id = %s
            """,
            (user_id,),
        )
        return _to_user_row(row) if row is not None else None

    def get_user_by_email(
        self, conn: psycopg.Connection[Any], email: str
    ) -> UserRow | None:
        row = fetch_one_dict(
            conn,
            """
            SELECT id, email, email_verified_at, password_hash, display_name,
                   status, token_version, terms_version, accepted_at, mfa_enabled,
                   created_at, updated_at, last_login_at
            FROM users
            WHERE email = %s
            """,
            (email,),
        )
        return _to_user_row(row) if row is not None else None

    def get_user_auth_state(
        self, conn: psycopg.Connection[Any], user_id: UUID
    ) -> UserAuthState | None:
        row = fetch_one_dict(
            conn,
            """
            SELECT token_version, (email_verified_at IS NOT NULL) AS email_verified, status
            FROM users
            WHERE id = %s
            """,
            (user_id,),
        )
        if row is None:
            return None
        return UserAuthState(
            token_version=int(row["token_version"]),
            email_verified=bool(row["email_verified"]),
            status=row["status"],
        )

    def create_user(
        self,
        conn: psycopg.Connection[Any],
        *,
        user_id: UUID,
        email: str,
        password_hash: str | None,
        display_name: str,
        email_verified_at: datetime | None,
        terms_version: str,
        accepted_at: datetime,
        now: datetime,
        last_login_at: datetime | None = None,
    ) -> UserRow:
        try:
            row = fetch_one_dict(
                conn,
                """
                INSERT INTO users (
                    id, email, email_verified_at, password_hash, display_name,
                    status, token_version, terms_version, accepted_at,
                    created_at, updated_at, last_login_at
                )
                VALUES (%s, %s, %s, %s, %s, 'active', 0, %s, %s, %s, %s, %s)
                RETURNING id, email, email_verified_at, password_hash, display_name,
                          status, token_version, terms_version, accepted_at, mfa_enabled,
                          created_at, updated_at, last_login_at
                """,
                (
                    user_id,
                    email,
                    email_verified_at,
                    password_hash,
                    display_name,
                    terms_version,
                    accepted_at,
                    now,
                    now,
                    last_login_at,
                ),
            )
        except UniqueViolation as exc:
            raise EmailAlreadyExistsError from exc
        assert row is not None
        return _to_user_row(row)

    def update_last_login(
        self, conn: psycopg.Connection[Any], user_id: UUID, now: datetime
    ) -> None:
        conn.execute(
            "UPDATE users SET last_login_at = %s, updated_at = %s WHERE id = %s",
            (now, now, user_id),
        )

    def update_display_name(
        self,
        conn: psycopg.Connection[Any],
        user_id: UUID,
        display_name: str,
        now: datetime,
    ) -> UserRow | None:
        row = fetch_one_dict(
            conn,
            """
            UPDATE users
            SET display_name = %s, updated_at = %s
            WHERE id = %s
            RETURNING id, email, email_verified_at, password_hash, display_name,
                      status, token_version, terms_version, accepted_at, mfa_enabled,
                      created_at, updated_at, last_login_at
            """,
            (display_name, now, user_id),
        )
        return _to_user_row(row) if row is not None else None

    def update_password_hash(
        self,
        conn: psycopg.Connection[Any],
        user_id: UUID,
        password_hash: str,
        now: datetime,
    ) -> None:
        conn.execute(
            "UPDATE users SET password_hash = %s, updated_at = %s WHERE id = %s",
            (password_hash, now, user_id),
        )

    def mark_email_verified(
        self, conn: psycopg.Connection[Any], user_id: UUID, now: datetime
    ) -> None:
        conn.execute(
            """
            UPDATE users
            SET email_verified_at = COALESCE(email_verified_at, %s),
                updated_at = %s
            WHERE id = %s
            """,
            (now, now, user_id),
        )

    def bump_token_version(
        self, conn: psycopg.Connection[Any], user_id: UUID, now: datetime
    ) -> int:
        row = conn.execute(
            """
            UPDATE users
            SET token_version = token_version + 1,
                updated_at = %s
            WHERE id = %s
            RETURNING token_version
            """,
            (now, user_id),
        ).fetchone()
        assert row is not None
        return int(row[0])

    def set_password_and_verify_and_bump(
        self,
        conn: psycopg.Connection[Any],
        user_id: UUID,
        password_hash: str,
        now: datetime,
    ) -> int:
        row = conn.execute(
            """
            UPDATE users
            SET password_hash = %s,
                email_verified_at = COALESCE(email_verified_at, %s),
                token_version = token_version + 1,
                updated_at = %s
            WHERE id = %s
            RETURNING token_version
            """,
            (password_hash, now, now, user_id),
        ).fetchone()
        assert row is not None
        return int(row[0])

    def clear_password_and_verify_and_bump(
        self, conn: psycopg.Connection[Any], user_id: UUID, now: datetime
    ) -> int:
        row = conn.execute(
            """
            UPDATE users
            SET password_hash = NULL,
                email_verified_at = COALESCE(email_verified_at, %s),
                token_version = token_version + 1,
                updated_at = %s
            WHERE id = %s
            RETURNING token_version
            """,
            (now, now, user_id),
        ).fetchone()
        assert row is not None
        return int(row[0])

    def set_user_disabled(
        self, conn: psycopg.Connection[Any], user_id: UUID, now: datetime
    ) -> int:
        row = conn.execute(
            """
            UPDATE users
            SET status = 'disabled',
                token_version = token_version + 1,
                updated_at = %s
            WHERE id = %s
            RETURNING token_version
            """,
            (now, user_id),
        ).fetchone()
        assert row is not None
        return int(row[0])

    def mark_user_pending_deletion(
        self,
        conn: psycopg.Connection[Any],
        user_id: UUID,
        *,
        now: datetime,
        scheduled_for: datetime,
    ) -> int:
        row = conn.execute(
            """
            UPDATE users
            SET status = 'pending_deletion',
                deletion_requested_at = %s,
                deletion_scheduled_for = %s,
                token_version = token_version + 1,
                updated_at = %s
            WHERE id = %s
            RETURNING token_version
            """,
            (now, scheduled_for, now, user_id),
        ).fetchone()
        assert row is not None
        return int(row[0])

    def get_oauth_account(
        self, conn: psycopg.Connection[Any], provider: str, subject: str
    ) -> UUID | None:
        row = conn.execute(
            "SELECT user_id FROM oauth_accounts WHERE provider = %s AND subject = %s",
            (provider, subject),
        ).fetchone()
        return row[0] if row is not None else None

    def list_user_providers(
        self, conn: psycopg.Connection[Any], user_id: UUID
    ) -> tuple[str, ...]:
        rows = conn.execute(
            "SELECT provider FROM oauth_accounts WHERE user_id = %s ORDER BY provider ASC",
            (user_id,),
        ).fetchall()
        return tuple(str(r[0]) for r in rows)

    def create_oauth_account(
        self,
        conn: psycopg.Connection[Any],
        *,
        oauth_id: UUID,
        user_id: UUID,
        provider: str,
        subject: str,
        email_at_link: str,
        now: datetime,
    ) -> None:
        conn.execute(
            """
            INSERT INTO oauth_accounts (id, user_id, provider, subject, email_at_link, created_at)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (oauth_id, user_id, provider, subject, email_at_link, now),
        )

    def delete_oauth_account(
        self, conn: psycopg.Connection[Any], user_id: UUID, provider: str
    ) -> bool:
        cur = conn.execute(
            "DELETE FROM oauth_accounts WHERE user_id = %s AND provider = %s",
            (user_id, provider),
        )
        return cur.rowcount > 0

    def create_session(
        self,
        conn: psycopg.Connection[Any],
        *,
        sid: UUID,
        user_id: UUID,
        family_id: UUID,
        refresh_hash: bytes,
        now: datetime,
        idle_expires_at: datetime,
        absolute_expires_at: datetime,
        user_agent: str,
        ip_prefix: str | None,
    ) -> SessionRow:
        row = fetch_one_dict(
            conn,
            """
            INSERT INTO auth_sessions (
                id, user_id, family_id, refresh_hash, previous_hash, rotated_at,
                created_at, last_used_at, idle_expires_at, absolute_expires_at,
                user_agent, ip_prefix
            )
            VALUES (%s, %s, %s, %s, NULL, NULL, %s, %s, %s, %s, %s, %s::inet)
            RETURNING id, user_id, family_id, refresh_hash, previous_hash, rotated_at,
                      created_at, last_used_at, idle_expires_at, absolute_expires_at,
                      revoked_at, revoked_reason, user_agent, host(ip_prefix) AS ip_prefix
            """,
            (
                sid,
                user_id,
                family_id,
                refresh_hash,
                now,
                now,
                idle_expires_at,
                absolute_expires_at,
                user_agent[:256],
                ip_prefix,
            ),
        )
        assert row is not None
        return _to_session_row(row)

    def get_session_by_id(
        self, conn: psycopg.Connection[Any], sid: UUID
    ) -> SessionRow | None:
        row = fetch_one_dict(
            conn,
            """
            SELECT id, user_id, family_id, refresh_hash, previous_hash, rotated_at,
                   created_at, last_used_at, idle_expires_at, absolute_expires_at,
                   revoked_at, revoked_reason, user_agent,
                   CASE WHEN ip_prefix IS NULL THEN NULL ELSE text(ip_prefix) END AS ip_prefix
            FROM auth_sessions
            WHERE id = %s
            """,
            (sid,),
        )
        return _to_session_row(row) if row is not None else None

    def get_session_for_update_by_refresh_hash(
        self, conn: psycopg.Connection[Any], refresh_hash: bytes
    ) -> SessionRow | None:
        row = fetch_one_dict(
            conn,
            """
            SELECT id, user_id, family_id, refresh_hash, previous_hash, rotated_at,
                   created_at, last_used_at, idle_expires_at, absolute_expires_at,
                   revoked_at, revoked_reason, user_agent,
                   CASE WHEN ip_prefix IS NULL THEN NULL ELSE text(ip_prefix) END AS ip_prefix
            FROM auth_sessions
            WHERE refresh_hash = %s
            FOR UPDATE
            """,
            (refresh_hash,),
        )
        return _to_session_row(row) if row is not None else None

    def get_session_for_update_by_previous_hash(
        self, conn: psycopg.Connection[Any], previous_hash: bytes
    ) -> SessionRow | None:
        row = fetch_one_dict(
            conn,
            """
            SELECT id, user_id, family_id, refresh_hash, previous_hash, rotated_at,
                   created_at, last_used_at, idle_expires_at, absolute_expires_at,
                   revoked_at, revoked_reason, user_agent,
                   CASE WHEN ip_prefix IS NULL THEN NULL ELSE text(ip_prefix) END AS ip_prefix
            FROM auth_sessions
            WHERE previous_hash = %s
            FOR UPDATE
            """,
            (previous_hash,),
        )
        return _to_session_row(row) if row is not None else None

    def rotate_session_refresh(
        self,
        conn: psycopg.Connection[Any],
        *,
        sid: UUID,
        old_refresh_hash: bytes,
        new_refresh_hash: bytes,
        now: datetime,
        new_idle_expires_at: datetime,
    ) -> None:
        conn.execute(
            """
            UPDATE auth_sessions
            SET previous_hash = %s,
                refresh_hash = %s,
                rotated_at = %s,
                last_used_at = %s,
                idle_expires_at = %s
            WHERE id = %s
            """,
            (
                old_refresh_hash,
                new_refresh_hash,
                now,
                now,
                new_idle_expires_at,
                sid,
            ),
        )

    def touch_session_last_used(
        self, conn: psycopg.Connection[Any], sid: UUID, now: datetime
    ) -> None:
        conn.execute(
            "UPDATE auth_sessions SET last_used_at = %s WHERE id = %s",
            (now, sid),
        )

    def revoke_session_by_id(
        self,
        conn: psycopg.Connection[Any],
        sid: UUID,
        *,
        now: datetime,
        reason: str,
    ) -> bool:
        cur = conn.execute(
            """
            UPDATE auth_sessions
            SET revoked_at = COALESCE(revoked_at, %s),
                revoked_reason = COALESCE(revoked_reason, %s)
            WHERE id = %s AND revoked_at IS NULL
            """,
            (now, reason, sid),
        )
        return cur.rowcount > 0

    def revoke_session_by_refresh_or_previous_hash(
        self,
        conn: psycopg.Connection[Any],
        token_hash: bytes,
        *,
        now: datetime,
        reason: str,
    ) -> UUID | None:
        row = conn.execute(
            """
            UPDATE auth_sessions
            SET revoked_at = COALESCE(revoked_at, %s),
                revoked_reason = COALESCE(revoked_reason, %s)
            WHERE (refresh_hash = %s OR previous_hash = %s)
              AND revoked_at IS NULL
            RETURNING user_id
            """,
            (now, reason, token_hash, token_hash),
        ).fetchone()
        return row[0] if row is not None else None

    def revoke_family(
        self,
        conn: psycopg.Connection[Any],
        family_id: UUID,
        *,
        now: datetime,
        reason: str,
    ) -> None:
        conn.execute(
            """
            UPDATE auth_sessions
            SET revoked_at = COALESCE(revoked_at, %s),
                revoked_reason = COALESCE(revoked_reason, %s)
            WHERE family_id = %s AND revoked_at IS NULL
            """,
            (now, reason, family_id),
        )

    def revoke_all_user_sessions(
        self,
        conn: psycopg.Connection[Any],
        user_id: UUID,
        *,
        now: datetime,
        reason: str,
        except_sid: UUID | None = None,
    ) -> None:
        if except_sid is None:
            conn.execute(
                """
                UPDATE auth_sessions
                SET revoked_at = COALESCE(revoked_at, %s),
                    revoked_reason = COALESCE(revoked_reason, %s)
                WHERE user_id = %s AND revoked_at IS NULL
                """,
                (now, reason, user_id),
            )
        else:
            conn.execute(
                """
                UPDATE auth_sessions
                SET revoked_at = COALESCE(revoked_at, %s),
                    revoked_reason = COALESCE(revoked_reason, %s)
                WHERE user_id = %s AND id <> %s AND revoked_at IS NULL
                """,
                (now, reason, user_id, except_sid),
            )

    def list_active_sessions(
        self, conn: psycopg.Connection[Any], user_id: UUID, now: datetime
    ) -> list[SessionRow]:
        rows = fetch_all_dicts(
            conn,
            """
            SELECT id, user_id, family_id, refresh_hash, previous_hash, rotated_at,
                   created_at, last_used_at, idle_expires_at, absolute_expires_at,
                   revoked_at, revoked_reason, user_agent,
                   CASE WHEN ip_prefix IS NULL THEN NULL ELSE text(ip_prefix) END AS ip_prefix
            FROM auth_sessions
            WHERE user_id = %s
              AND revoked_at IS NULL
              AND idle_expires_at > %s
              AND absolute_expires_at > %s
            ORDER BY last_used_at DESC
            """,
            (user_id, now, now),
        )
        return [_to_session_row(row) for row in rows]

    def create_auth_token(
        self,
        conn: psycopg.Connection[Any],
        *,
        token_id: UUID,
        user_id: UUID,
        purpose: str,
        token_hash: bytes,
        expires_at: datetime,
        now: datetime,
    ) -> None:
        conn.execute(
            """
            INSERT INTO auth_tokens (id, user_id, purpose, token_hash, expires_at, created_at)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (token_id, user_id, purpose, token_hash, expires_at, now),
        )

    def consume_auth_token(
        self,
        conn: psycopg.Connection[Any],
        *,
        purpose: str,
        token_hash: bytes,
        now: datetime,
    ) -> UUID | None:
        row = conn.execute(
            """
            UPDATE auth_tokens
            SET used_at = %s
            WHERE token_hash = %s
              AND purpose = %s
              AND used_at IS NULL
              AND expires_at > %s
            RETURNING user_id
            """,
            (now, token_hash, purpose, now),
        ).fetchone()
        return row[0] if row is not None else None

    def record_audit_event(
        self,
        conn: psycopg.Connection[Any],
        *,
        event_id: UUID,
        user_id: UUID | None,
        action: str,
        at: datetime,
        ip_prefix: str | None,
        meta: Mapping[str, Any] | None = None,
    ) -> None:
        conn.execute(
            """
            INSERT INTO audit_events (id, user_id, action, at, ip_prefix, meta)
            VALUES (%s, %s, %s, %s, %s::inet, %s::jsonb)
            """,
            (
                event_id,
                user_id,
                action,
                at,
                ip_prefix,
                json.dumps(dict(meta or {})),
            ),
        )

    def list_audit_events_for_user(
        self, conn: psycopg.Connection[Any], user_id: UUID
    ) -> list[dict[str, Any]]:
        return fetch_all_dicts(
            conn,
            """
            SELECT id, action, at,
                   CASE WHEN ip_prefix IS NULL THEN NULL ELSE text(ip_prefix) END AS ip_prefix,
                   meta
            FROM audit_events
            WHERE user_id = %s
            ORDER BY at DESC
            LIMIT 1000
            """,
            (user_id,),
        )
