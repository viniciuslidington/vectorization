"""Processing domain service: job submission, status/ETag, cancellation, export/inspect queuing, and metrics."""

from __future__ import annotations

from collections.abc import Sequence
from re import fullmatch
from typing import Any, Literal
from uuid import UUID

import psycopg

from ...core import Config
from ..entitlements.models import Action
from ..entitlements.service import StaticEntitlements
from ..identity.models import User
from ..library.service import LibraryService
from ..platform.clock import Clock, SystemClock
from ..platform.db import DatabasePool
from ..platform.errors import AppError
from ..platform.ids import IdGenerator, Uuid7Generator
from ..platform.observability import ProductMetrics
from .models import (
    JobDetailView,
    JobRegionView,
    JobSummaryView,
    PaginatedJobs,
)
from .printing import (
    OutlineStyle,
)
from .printing import (
    render_asset_export as _render_asset_export,
)
from .printing import (
    render_batch_pdf as _render_batch_pdf,
)
from .repository import (
    DEFAULT_MAX_ATTEMPTS,
    MAX_QUEUED_JOBS_PER_USER,
    JobRegionRow,
    JobRow,
    ProcessingRepository,
)
from .runner import product_config

_IDEMPOTENCY_RE = r"[A-Za-z0-9_-]{1,128}"
_MAX_ENABLED_REGIONS = 64


def validate_idempotency_key(key: str | None) -> str:
    """Validate the required `Idempotency-Key` header."""
    if not key or fullmatch(_IDEMPOTENCY_RE, key) is None:
        raise AppError(
            422,
            "INVALID_IDEMPOTENCY_KEY",
            "Um cabeçalho Idempotency-Key válido é obrigatório.",
        )
    return key


class ProcessingService:
    """Public application service for /v2/jobs and queue coordination (PROC-01..08)."""

    def __init__(
        self,
        *,
        db: DatabasePool,
        library: LibraryService,
        entitlements: StaticEntitlements,
        metrics: ProductMetrics | None = None,
        clock: Clock | None = None,
        id_gen: IdGenerator | None = None,
        max_queued_per_user: int = MAX_QUEUED_JOBS_PER_USER,
        config: Config | None = None,
    ) -> None:
        self._db = db
        self._library = library
        self._entitlements = entitlements
        self._metrics = metrics or ProductMetrics()
        self._clock = clock or SystemClock()
        self._ids = id_gen or Uuid7Generator(self._clock)
        self._max_queued_per_user = max(1, max_queued_per_user)
        self._config = config or product_config()
        self._repo = ProcessingRepository()

    @property
    def metrics(self) -> ProductMetrics:
        return self._metrics

    def create_job(
        self,
        *,
        user: User,
        document_id: UUID,
        revision: int | None,
        idempotency_key: str | None,
    ) -> JobDetailView:
        """Validate quotas/selection/queue depth and enqueue a durable `process` job."""
        clean_key = validate_idempotency_key(idempotency_key)
        now = self._clock.now()

        with self._db.transaction() as conn:
            self._repo.lock_owner_queue(conn, user.id)

            existing = self._repo.get_job_by_idempotency(
                conn,
                owner_id=user.id,
                document_id=document_id,
                idempotency_key=clean_key,
            )
            if existing is not None:
                if revision is not None and revision != existing.selection_revision:
                    raise AppError(
                        409,
                        "IDEMPOTENCY_CONFLICT",
                        "Esta chave de idempotência pertence a outra revisão.",
                    )
                regions = self._repo.list_job_regions(conn, existing.id)
                return _to_job_detail(existing, regions)

            _, doc_status, selection = self._library.get_document_selection_state(
                owner_id=user.id, document_id=document_id, conn=conn
            )
            if doc_status == "archived":
                raise AppError(
                    409,
                    "DOCUMENT_ARCHIVED",
                    "O arquivo original expirou e foi arquivado; envie novamente para reprocessar.",
                )
            if doc_status != "ready":
                raise AppError(
                    409,
                    "INVALID_REQUEST",
                    "O documento ainda não está pronto para processamento.",
                )
            if revision is not None and revision != selection.revision:
                raise AppError(
                    409,
                    "REVISION_CONFLICT",
                    "A seleção foi alterada; recarregue antes de processar.",
                )

            enabled_count = sum(1 for reg in selection.regions if reg.enabled)
            if not 1 <= enabled_count <= _MAX_ENABLED_REGIONS:
                raise AppError(
                    422,
                    "INVALID_SELECTION",
                    "Habilite entre 1 e 64 regiões para processar.",
                )

            queued_count = self._repo.count_queued_for_owner(conn, user.id)
            if queued_count >= self._max_queued_per_user:
                raise AppError(
                    429,
                    "QUEUE_FULL",
                    f"Limite de {self._max_queued_per_user} jobs na fila atingido.",
                )

            # Read before the usage counter: a region that commits in between is then
            # counted twice, never missed.
            pending_regions = self._repo.count_pending_regions_for_owner(conn, user.id)
            self._entitlements.check(
                user,
                Action.CREATE_JOB,
                quantity=enabled_count,
                reserved=pending_regions,
                conn=conn,
            )

            job_id = self._ids.new_id()
            row = self._repo.create_job(
                conn,
                job_id=job_id,
                owner_id=user.id,
                document_id=document_id,
                kind="process",
                selection_revision=selection.revision,
                selection_payload=selection.model_dump(mode="json"),
                idempotency_key=clean_key,
                total=enabled_count,
                max_attempts=DEFAULT_MAX_ATTEMPTS,
                priority=0,
                now=now,
            )
        return _to_job_detail(row, ())

    def list_jobs(
        self,
        *,
        user: User,
        document_id: UUID | None = None,
        cursor: str | None = None,
        limit: int = 24,
    ) -> PaginatedJobs:
        clamped = max(1, min(limit, 100))
        with self._db.connect() as conn:
            rows, next_cursor = self._repo.list_jobs(
                conn,
                owner_id=user.id,
                document_id=document_id,
                cursor=cursor,
                limit=clamped,
            )
        return PaginatedJobs(
            items=tuple(_to_job_summary(r) for r in rows),
            next_cursor=next_cursor,
        )

    def get_job(self, *, user: User, job_id: UUID) -> JobDetailView:
        with self._db.connect() as conn:
            row = self._repo.get_job(conn, owner_id=user.id, job_id=job_id)
            if row is None:
                raise AppError(404, "NOT_FOUND", "Job não encontrado.")
            regions = self._repo.list_job_regions(conn, row.id)
        return _to_job_detail(row, regions)

    def get_job_approved_asset_ids(
        self, *, user: User, job_id: UUID
    ) -> tuple[UUID, ...]:
        """Return ordered approved `asset_id`s for a completed/partial job (for delivery)."""
        with self._db.connect() as conn:
            row = self._repo.get_job(conn, owner_id=user.id, job_id=job_id)
            if row is None:
                raise AppError(404, "NOT_FOUND", "Job não encontrado.")
            if row.status not in {"completed", "partial"}:
                raise AppError(
                    409,
                    "INVALID_REQUEST",
                    "O job ainda não possui logos aprovados para exportação.",
                )
            regions = self._repo.list_job_regions(conn, row.id)
        asset_ids = tuple(
            r.asset_id
            for r in regions
            if r.status == "approved" and r.asset_id is not None
        )
        if not asset_ids:
            raise AppError(
                409,
                "INVALID_REQUEST",
                "Nenhum logo aprovado disponível neste job.",
            )
        return asset_ids

    def cancel_job(self, *, user: User, job_id: UUID) -> JobDetailView:
        now = self._clock.now()
        with self._db.transaction() as conn:
            row = self._repo.cancel_job(conn, owner_id=user.id, job_id=job_id, now=now)
            if row is None:
                raise AppError(404, "NOT_FOUND", "Job não encontrado.")
            regions = self._repo.list_job_regions(conn, row.id)
        return _to_job_detail(row, regions)

    def enqueue_export_job(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        export_id: UUID,
        payload: dict[str, Any],
    ) -> UUID:
        """Enqueue a `kind='export'` job inside the caller's DB transaction."""
        now = self._clock.now()
        job_id = self._ids.new_id()
        self._repo.create_job(
            conn,
            job_id=job_id,
            owner_id=owner_id,
            document_id=None,
            kind="export",
            selection_revision=0,
            selection_payload=payload,
            idempotency_key=f"export:{export_id}",
            total=1,
            max_attempts=DEFAULT_MAX_ATTEMPTS,
            priority=0,
            now=now,
        )
        return job_id

    def enqueue_inspect_job(
        self,
        conn: psycopg.Connection[Any],
        *,
        owner_id: UUID,
        document_id: UUID,
        idempotency_key: str,
    ) -> UUID:
        """Enqueue a higher-priority `kind='inspect'` job inside the caller's DB transaction."""
        now = self._clock.now()
        job_id = self._ids.new_id()
        self._repo.create_job(
            conn,
            job_id=job_id,
            owner_id=owner_id,
            document_id=document_id,
            kind="inspect",
            selection_revision=0,
            selection_payload={},
            idempotency_key=idempotency_key,
            total=1,
            max_attempts=DEFAULT_MAX_ATTEMPTS,
            priority=10,
            now=now,
        )
        return job_id

    def render_prometheus_metrics(self) -> str:
        """Render low-cardinality Prometheus metrics enriched with live DB queue counts."""
        with self._db.connect() as conn:
            queued = self._repo.count_queued_by_kind(conn)
            running = self._repo.count_running_jobs(conn)
        return self._metrics.render_prometheus(
            queued_override=queued,
            busy_override=running,
        )

    def render_asset_export(
        self,
        svg: bytes,
        *,
        fmt: Literal["svg", "png", "pdf"],
        width_mm: int,
        height_mm: int,
        margin_mm: int,
        dpi: Literal[150, 300, 600],
        outline: OutlineStyle,
    ) -> bytes:
        """Render one approved SVG export inside the sandboxed print worker."""
        return _render_asset_export(
            svg,
            fmt=fmt,
            width_mm=width_mm,
            height_mm=height_mm,
            margin_mm=margin_mm,
            dpi=dpi,
            outline=outline,
            config=self._config,
        )

    def render_batch_pdf(
        self,
        svgs: tuple[bytes, ...],
        *,
        width_mm: int,
        height_mm: int,
        margin_mm: int,
        outline: OutlineStyle,
    ) -> bytes:
        """Render a multi-page PDF from approved SVGs inside the sandboxed print worker."""
        return _render_batch_pdf(
            svgs,
            width_mm=width_mm,
            height_mm=height_mm,
            margin_mm=margin_mm,
            outline=outline,
            config=self._config,
        )


def _to_job_summary(row: JobRow) -> JobSummaryView:
    return JobSummaryView(
        id=row.id,
        document_id=row.document_id,
        kind=row.kind,
        selection_revision=row.selection_revision,
        status=row.status,
        stage=row.stage,
        total=row.total,
        finished=row.finished,
        attempt=row.attempt,
        max_attempts=row.max_attempts,
        cancel_requested_at=row.cancel_requested_at,
        error_code=row.error_code,
        error_message=row.error_message,
        created_at=row.created_at,
        started_at=row.started_at,
        updated_at=row.updated_at,
        finished_at=row.finished_at,
    )


def _to_job_region_view(row: JobRegionRow) -> JobRegionView:
    return JobRegionView(
        region_id=row.region_id,
        position=row.position,
        status=row.status,
        outcome=row.outcome,
        asset_id=row.asset_id,
        effective_config_digest=row.effective_config_digest,
        created_at=row.created_at,
    )


def _to_job_detail(row: JobRow, regions: Sequence[JobRegionRow]) -> JobDetailView:
    summary = _to_job_summary(row)
    return JobDetailView(
        **summary.model_dump(),
        regions=tuple(_to_job_region_view(r) for r in regions),
    )


__all__ = [
    "ProcessingService",
    "validate_idempotency_key",
]
