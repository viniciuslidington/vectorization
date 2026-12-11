"""Initial vec_* product schema.

Revision ID: 0001
Revises:
Create Date: 2026-12-11 00:00:00

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SCHEMA = """
CREATE TABLE IF NOT EXISTS vec_session (
    token text PRIMARY KEY, expires timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS vec_workspace (
    token text PRIMARY KEY, id uuid NOT NULL, expires timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS vec_document (
    id uuid PRIMARY KEY, owner text NOT NULL REFERENCES vec_workspace ON DELETE CASCADE,
    document text NOT NULL, detections text NOT NULL, selection text NOT NULL
);
CREATE TABLE IF NOT EXISTS vec_artifact (
    document_id uuid REFERENCES vec_document ON DELETE CASCADE,
    name text, content bytea NOT NULL, PRIMARY KEY(document_id, name)
);
CREATE TABLE IF NOT EXISTS vec_upload (
    id uuid PRIMARY KEY, owner text NOT NULL REFERENCES vec_workspace ON DELETE CASCADE,
    expires timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS vec_chunk (
    upload_id uuid REFERENCES vec_upload ON DELETE CASCADE, part integer,
    content bytea NOT NULL, PRIMARY KEY(upload_id, part)
);
CREATE TABLE IF NOT EXISTS vec_job (
    id uuid PRIMARY KEY, document_id uuid NOT NULL REFERENCES vec_document ON DELETE CASCADE,
    idempotency text NOT NULL, selection text NOT NULL, source_sha256 text NOT NULL,
    total integer NOT NULL, status text NOT NULL DEFAULT 'queued',
    created timestamptz NOT NULL DEFAULT now(), deadline timestamptz,
    UNIQUE(document_id, idempotency)
);
CREATE TABLE IF NOT EXISTS vec_result (
    job_id uuid REFERENCES vec_job ON DELETE CASCADE, position integer,
    region_id uuid NOT NULL, result text NOT NULL, asset bytea, PRIMARY KEY(job_id, position)
)
"""


def upgrade() -> None:
    """Create the initial vec_* tables."""
    op.execute(_SCHEMA)


def downgrade() -> None:
    """Drop the vec_* tables in reverse dependency order."""
    op.execute(
        """
        DROP TABLE IF EXISTS vec_result;
        DROP TABLE IF EXISTS vec_job;
        DROP TABLE IF EXISTS vec_chunk;
        DROP TABLE IF EXISTS vec_upload;
        DROP TABLE IF EXISTS vec_artifact;
        DROP TABLE IF EXISTS vec_document;
        DROP TABLE IF EXISTS vec_workspace;
        DROP TABLE IF EXISTS vec_session;
        """
    )
