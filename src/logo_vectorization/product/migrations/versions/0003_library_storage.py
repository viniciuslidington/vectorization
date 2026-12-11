"""Library, object-storage references, selection history, assets, plans, and usage schema.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-11 15:30:00

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UPGRADE_SQL = """
CREATE TABLE user_plans (
    user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    plan text NOT NULL DEFAULT 'free',
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE usage_events (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind text NOT NULL CHECK (
        kind IN (
            'document_uploaded',
            'region_processed',
            'region_approved',
            'export_generated',
            'storage_delta'
        )
    ),
    quantity bigint NOT NULL,
    ref_id uuid NULL,
    at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_usage_events_user_at ON usage_events (user_id, at DESC);

CREATE TABLE usage_counters (
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    period text NOT NULL CHECK (period ~ '^[0-9]{6}$'),
    kind text NOT NULL CHECK (
        kind IN (
            'document_uploaded',
            'region_processed',
            'region_approved',
            'export_generated',
            'storage_delta'
        )
    ),
    total bigint NOT NULL DEFAULT 0,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, period, kind)
);

CREATE TABLE projects (
    id uuid PRIMARY KEY,
    owner_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz NULL
);
CREATE INDEX ix_projects_owner_updated
    ON projects (owner_id, updated_at DESC)
    WHERE deleted_at IS NULL;
CREATE INDEX ix_projects_deleted_at
    ON projects (deleted_at)
    WHERE deleted_at IS NOT NULL;

CREATE TABLE uploads (
    id uuid PRIMARY KEY,
    owner_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    blob_key text NOT NULL,
    filename_display text NOT NULL,
    expected_size_bytes bigint NOT NULL CHECK (expected_size_bytes > 0),
    expected_sha256 text NOT NULL,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'completed', 'expired')),
    document_id uuid NULL,
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz NULL
);
CREATE INDEX ix_uploads_owner_created ON uploads (owner_id, created_at DESC);
CREATE INDEX ix_uploads_expires
    ON uploads (expires_at)
    WHERE status = 'pending';

CREATE TABLE documents (
    id uuid PRIMARY KEY,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    owner_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    filename_display text NOT NULL,
    source_format text NOT NULL CHECK (source_format IN ('pdf', 'png', 'jpeg', 'webp')),
    size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
    sha256 text NOT NULL,
    status text NOT NULL DEFAULT 'ready'
        CHECK (status IN ('inspecting', 'ready', 'archived', 'failed')),
    page_count integer NOT NULL DEFAULT 0 CHECK (page_count >= 0),
    document_json jsonb NULL,
    detections_json jsonb NULL,
    source_blob_key text NULL,
    preview_blob_keys jsonb NOT NULL DEFAULT '{}'::jsonb,
    artifact_blob_keys jsonb NOT NULL DEFAULT '{}'::jsonb,
    last_accessed_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz NULL
);
CREATE INDEX ix_documents_owner_updated
    ON documents (owner_id, updated_at DESC)
    WHERE deleted_at IS NULL;
CREATE INDEX ix_documents_project_created
    ON documents (project_id, created_at DESC)
    WHERE deleted_at IS NULL;
CREATE INDEX ix_documents_deleted_at
    ON documents (deleted_at)
    WHERE deleted_at IS NOT NULL;
CREATE INDEX ix_documents_retention
    ON documents (last_accessed_at)
    WHERE deleted_at IS NULL AND status = 'ready';

CREATE TABLE selection_revisions (
    document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    revision integer NOT NULL CHECK (revision >= 0),
    payload jsonb NOT NULL,
    actor_id uuid NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (document_id, revision)
);
CREATE INDEX ix_selection_revisions_doc_rev
    ON selection_revisions (document_id, revision DESC);

CREATE TABLE assets (
    id uuid PRIMARY KEY,
    owner_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id uuid NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    document_id uuid NULL REFERENCES documents(id) ON DELETE SET NULL,
    job_id uuid NULL,
    region_id uuid NULL,
    name text NOT NULL,
    sha256 text NOT NULL,
    size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
    view_box jsonb NOT NULL DEFAULT '{}'::jsonb,
    strategy text NOT NULL,
    quality jsonb NOT NULL DEFAULT '{}'::jsonb,
    blob_key text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz NULL
);
CREATE INDEX ix_assets_owner_created
    ON assets (owner_id, created_at DESC)
    WHERE deleted_at IS NULL;
CREATE INDEX ix_assets_project_created
    ON assets (project_id, created_at DESC)
    WHERE deleted_at IS NULL;
CREATE INDEX ix_assets_deleted_at
    ON assets (deleted_at)
    WHERE deleted_at IS NOT NULL;
"""

_DOWNGRADE_SQL = """
DROP TABLE IF EXISTS assets;
DROP TABLE IF EXISTS selection_revisions;
DROP TABLE IF EXISTS documents;
DROP TABLE IF EXISTS uploads;
DROP TABLE IF EXISTS projects;
DROP TABLE IF EXISTS usage_counters;
DROP TABLE IF EXISTS usage_events;
DROP TABLE IF EXISTS user_plans;
"""


def upgrade() -> None:
    """Create F2 library, storage-reference, plan, and usage metering tables."""
    op.execute(_UPGRADE_SQL)


def downgrade() -> None:
    """Drop F2 library, storage-reference, plan, and usage metering tables."""
    op.execute(_DOWNGRADE_SQL)
