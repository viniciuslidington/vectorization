"""Identity, session, audit, rate-limit, and outbox schema.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-11 12:00:00

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UPGRADE_SQL = """
CREATE EXTENSION IF NOT EXISTS citext;

CREATE TABLE users (
    id uuid PRIMARY KEY,
    email citext NOT NULL UNIQUE,
    email_verified_at timestamptz NULL,
    password_hash text NULL,
    display_name text NOT NULL DEFAULT '',
    status text NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'disabled', 'pending_deletion')),
    token_version integer NOT NULL DEFAULT 0,
    terms_version text NULL,
    accepted_at timestamptz NULL,
    mfa_enabled boolean NOT NULL DEFAULT false,
    deletion_requested_at timestamptz NULL,
    deletion_scheduled_for timestamptz NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    last_login_at timestamptz NULL
);

CREATE TABLE oauth_accounts (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider text NOT NULL,
    subject text NOT NULL,
    email_at_link citext NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider, subject),
    UNIQUE (user_id, provider)
);
CREATE INDEX ix_oauth_accounts_user_id ON oauth_accounts (user_id);

CREATE TABLE auth_sessions (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    family_id uuid NOT NULL,
    refresh_hash bytea NOT NULL UNIQUE,
    previous_hash bytea NULL,
    rotated_at timestamptz NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    last_used_at timestamptz NOT NULL DEFAULT now(),
    idle_expires_at timestamptz NOT NULL,
    absolute_expires_at timestamptz NOT NULL,
    revoked_at timestamptz NULL,
    revoked_reason text NULL,
    user_agent text NOT NULL DEFAULT '',
    ip_prefix inet NULL
);
CREATE INDEX ix_auth_sessions_user_active
    ON auth_sessions (user_id, revoked_at);
CREATE INDEX ix_auth_sessions_family_id
    ON auth_sessions (family_id);
CREATE INDEX ix_auth_sessions_previous_hash
    ON auth_sessions (previous_hash)
    WHERE previous_hash IS NOT NULL;

CREATE TABLE auth_tokens (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    purpose text NOT NULL CHECK (purpose IN ('verify_email', 'reset_password')),
    token_hash bytea NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL,
    used_at timestamptz NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_auth_tokens_user_purpose ON auth_tokens (user_id, purpose);

CREATE TABLE auth_attempts (
    key text PRIMARY KEY,
    window_start timestamptz NOT NULL,
    count integer NOT NULL DEFAULT 1
);
CREATE INDEX ix_auth_attempts_window_start ON auth_attempts (window_start);

CREATE TABLE audit_events (
    id uuid PRIMARY KEY,
    user_id uuid NULL REFERENCES users(id) ON DELETE SET NULL,
    action text NOT NULL,
    at timestamptz NOT NULL DEFAULT now(),
    ip_prefix inet NULL,
    meta jsonb NOT NULL DEFAULT '{}'::jsonb
);
CREATE INDEX ix_audit_events_user_at ON audit_events (user_id, at DESC);

CREATE TABLE outbox (
    id uuid PRIMARY KEY,
    topic text NOT NULL,
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'processing', 'sent', 'failed')),
    attempts integer NOT NULL DEFAULT 0,
    max_attempts integer NOT NULL DEFAULT 5,
    available_at timestamptz NOT NULL DEFAULT now(),
    locked_at timestamptz NULL,
    processed_at timestamptz NULL,
    last_error text NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_outbox_pending_available
    ON outbox (status, available_at)
    WHERE status = 'pending';
"""

_DOWNGRADE_SQL = """
DROP TABLE IF EXISTS outbox;
DROP TABLE IF EXISTS audit_events;
DROP TABLE IF EXISTS auth_attempts;
DROP TABLE IF EXISTS auth_tokens;
DROP TABLE IF EXISTS auth_sessions;
DROP TABLE IF EXISTS oauth_accounts;
DROP TABLE IF EXISTS users;
"""


def upgrade() -> None:
    """Create identity, session, audit, rate-limit, and outbox tables."""
    op.execute(_UPGRADE_SQL)


def downgrade() -> None:
    """Drop identity, session, audit, rate-limit, and outbox tables."""
    op.execute(_DOWNGRADE_SQL)
