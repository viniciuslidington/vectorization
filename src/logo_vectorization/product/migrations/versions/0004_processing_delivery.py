"""Multi-user processing queue, job regions, async exports, and export cache schema.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-11 16:00:00

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UPGRADE_SQL = """
CREATE TABLE jobs (
    id uuid PRIMARY KEY,
    owner_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    document_id uuid NULL REFERENCES documents(id) ON DELETE CASCADE,
    kind text NOT NULL DEFAULT 'process'
        CHECK (kind IN ('process', 'inspect', 'export')),
    selection_revision integer NOT NULL DEFAULT 0 CHECK (selection_revision >= 0),
    selection jsonb NOT NULL DEFAULT '{}'::jsonb,
    status text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'running', 'completed', 'partial', 'failed', 'cancelled')),
    stage text NULL
        CHECK (stage IS NULL OR stage IN ('isolating', 'extracting', 'tracing', 'evaluating')),
    idempotency_key text NOT NULL,
    total integer NOT NULL DEFAULT 0 CHECK (total >= 0),
    finished integer NOT NULL DEFAULT 0 CHECK (finished >= 0),
    attempt integer NOT NULL DEFAULT 0 CHECK (attempt >= 0),
    max_attempts integer NOT NULL DEFAULT 2 CHECK (max_attempts >= 1),
    priority integer NOT NULL DEFAULT 0,
    cancel_requested_at timestamptz NULL,
    lease_owner text NULL,
    lease_until timestamptz NULL,
    heartbeat_at timestamptz NULL,
    error_code text NULL,
    error_message text NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz NULL,
    UNIQUE (owner_id, document_id, idempotency_key)
);
CREATE INDEX ix_jobs_claim
    ON jobs (status, priority DESC, created_at)
    WHERE status = 'queued';
CREATE INDEX ix_jobs_owner_created
    ON jobs (owner_id, created_at DESC, id DESC);
CREATE INDEX ix_jobs_owner_running
    ON jobs (owner_id)
    WHERE status = 'running';
CREATE INDEX ix_jobs_owner_queued
    ON jobs (owner_id)
    WHERE status = 'queued';
CREATE INDEX ix_jobs_lease_running
    ON jobs (lease_until)
    WHERE status = 'running';
CREATE INDEX ix_jobs_document_created
    ON jobs (document_id, created_at DESC)
    WHERE document_id IS NOT NULL;

CREATE TABLE job_regions (
    job_id uuid NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    position integer NOT NULL CHECK (position >= 0),
    region_id uuid NOT NULL,
    status text NOT NULL
        CHECK (status IN ('approved', 'needs_review', 'failed', 'not_processed')),
    outcome jsonb NOT NULL,
    effective_config_digest text NULL,
    asset_id uuid NULL REFERENCES assets(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (job_id, position),
    UNIQUE (job_id, region_id)
);
CREATE INDEX ix_job_regions_asset ON job_regions (asset_id) WHERE asset_id IS NOT NULL;

CREATE TABLE exports_cache (
    owner_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    export_key text NOT NULL,
    blob_key text NOT NULL,
    content_type text NOT NULL,
    size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    PRIMARY KEY (owner_id, export_key)
);
CREATE INDEX ix_exports_cache_expires ON exports_cache (expires_at);

CREATE TABLE exports (
    id uuid PRIMARY KEY,
    owner_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    asset_id uuid NULL REFERENCES assets(id) ON DELETE SET NULL,
    job_id uuid NULL REFERENCES jobs(id) ON DELETE SET NULL,
    queue_job_id uuid NULL REFERENCES jobs(id) ON DELETE SET NULL,
    idempotency_key text NOT NULL,
    request_hash text NOT NULL,
    export_key text NOT NULL,
    format text NOT NULL CHECK (format IN ('svg', 'png', 'pdf')),
    layout jsonb NOT NULL,
    filename text NOT NULL,
    content_type text NOT NULL,
    status text NOT NULL
        CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled')),
    blob_key text NULL,
    size_bytes bigint NULL CHECK (size_bytes IS NULL OR size_bytes >= 0),
    error_code text NULL,
    error_message text NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz NULL,
    UNIQUE (owner_id, idempotency_key)
);
CREATE INDEX ix_exports_owner_created
    ON exports (owner_id, created_at DESC, id DESC);
CREATE INDEX ix_exports_inflight_key
    ON exports (owner_id, export_key)
    WHERE status IN ('queued', 'running');
CREATE INDEX ix_exports_queue_job
    ON exports (queue_job_id)
    WHERE queue_job_id IS NOT NULL;
"""

_DOWNGRADE_SQL = """
DROP TABLE IF EXISTS exports;
DROP TABLE IF EXISTS exports_cache;
DROP TABLE IF EXISTS job_regions;
DROP TABLE IF EXISTS jobs;
"""


def upgrade() -> None:
    """Create F3 multi-user job queue, region outcomes, async exports, and cache tables."""
    op.execute(_UPGRADE_SQL)


def downgrade() -> None:
    """Drop F3 multi-user job queue, region outcomes, async exports, and cache tables."""
    op.execute(_DOWNGRADE_SQL)
