"""Delivery domain service: sync/async exports, per-owner 7-day cache, and deduplication."""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from datetime import timedelta
from time import monotonic
from typing import Any
from uuid import UUID

from ..._local_worker import (
    CancellationHandle,
    WorkerCancelledError,
    cancellation_scope,
)
from ..entitlements.models import Action
from ..entitlements.service import StaticEntitlements, next_period_reset
from ..identity.models import User
from ..library.service import LibraryService
from ..platform.clock import Clock, SystemClock
from ..platform.db import DatabasePool
from ..platform.errors import AppError
from ..platform.ids import IdGenerator, Uuid7Generator
from ..platform.observability import ProductMetrics
from ..processing.models import ExportJobTask
from ..processing.service import ProcessingService, validate_idempotency_key
from ..storage.models import (
    MAX_SIGNED_GET_TTL_SECONDS,
    BlobStore,
    export_blob_key,
    sanitize_download_filename,
)
from .cache import compute_export_key
from .models import (
    CONTENT_TYPES,
    DEFAULT_SYNC_EXPORT_BUDGET_SECONDS,
    EXPORT_CACHE_TTL_DAYS,
    MAX_PRINT_AREA_PX,
    MAX_PRINT_SIDE_PX,
    OUTLINE_SUFFIX,
    STANDARD_PRINT_PIXELS,
    ExportCreateRequest,
    ExportFormat,
    ExportLayout,
    ExportView,
    PrintDpi,
    PrintRenderer,
)
from .repository import DeliveryRepository, ExportRow


def _hash_request(request: ExportCreateRequest) -> str:
    payload = request.model_dump(mode="json")
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _export_bytes_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class DeliveryService:
    """Coordinates /v2/exports creation, caching, deduplication, and async rendering."""

    def __init__(
        self,
        *,
        db: DatabasePool,
        blob_store: BlobStore,
        library: LibraryService,
        processing: ProcessingService,
        entitlements: StaticEntitlements,
        renderer: PrintRenderer,
        metrics: ProductMetrics | None = None,
        clock: Clock | None = None,
        id_gen: IdGenerator | None = None,
        sync_budget_seconds: float = DEFAULT_SYNC_EXPORT_BUDGET_SECONDS,
    ) -> None:
        self._db = db
        self._blobs = blob_store
        self._library = library
        self._processing = processing
        self._entitlements = entitlements
        self._renderer = renderer
        self._metrics = metrics or processing.metrics
        self._clock = clock or SystemClock()
        self._ids = id_gen or Uuid7Generator(self._clock)
        self._sync_budget_seconds = max(0.0, sync_budget_seconds)
        self._repo = DeliveryRepository()

    def create_export(
        self,
        *,
        user: User,
        request: ExportCreateRequest,
        idempotency_key: str | None,
    ) -> tuple[ExportView, bool]:
        """Create or deduplicate an export. Returns `(ExportView, is_completed_sync)`."""
        started_mono = monotonic()
        clean_key = validate_idempotency_key(idempotency_key)
        request_hash = _hash_request(request)
        now = self._clock.now()

        # 1. Exact Idempotency-Key check
        with self._db.connect() as conn:
            existing = self._find_repeated(conn, user.id, clean_key, request_hash)
        if existing is not None:
            return self._view_for_row(existing), existing.status == "completed"

        # 2. Enforce email verification & plan DPI/pixel limits (DLV-04)
        self._entitlements.check(user, Action.EXPORT)
        limits = self._entitlements.limits_for(user.id)
        layout = request.layout
        fmt = request.format
        effective_dpi: PrintDpi | None = (
            layout.dpi if layout.dpi is not None else (300 if fmt == "png" else None)
        )
        if effective_dpi is not None and effective_dpi > limits.max_print_dpi:
            raise AppError(
                402,
                "QUOTA_EXCEEDED",
                f"DPI máximo permitido no plano é {limits.max_print_dpi}.",
                details={
                    "limit": limits.max_print_dpi,
                    "used": effective_dpi,
                    "resets_at": next_period_reset(now).isoformat(),
                },
            )
        if fmt == "png":
            assert effective_dpi is not None
            px_w = round(layout.width_mm * effective_dpi / 25.4)
            px_h = round(layout.height_mm * effective_dpi / 25.4)
            side_limit, area_limit = (
                (MAX_PRINT_SIDE_PX, MAX_PRINT_AREA_PX)
                if effective_dpi == 600
                else (8192, STANDARD_PRINT_PIXELS)
            )
            if max(px_w, px_h) > side_limit or px_w * px_h > area_limit:
                raise AppError(
                    422,
                    "LIMIT_EXCEEDED",
                    "Dimensões em pixels excedem o limite máximo de impressão.",
                )

        # 3. Ownership check & target asset resolution (LIB-06: 404 on foreign/missing)
        asset_ids, asset_sha256s, svgs, base_name = self._resolve_targets(
            user=user, request=request
        )
        filename = (
            f"{base_name}-{layout.width_mm}x{layout.height_mm}mm"
            f"{OUTLINE_SUFFIX[layout.outline]}.{fmt}"
        )
        content_type = CONTENT_TYPES[fmt]
        export_key = compute_export_key(
            asset_sha256s=asset_sha256s,
            fmt=fmt,
            layout=layout,
            effective_dpi=effective_dpi,
        )
        always_async = (request.job_id is not None) or (
            fmt == "png" and effective_dpi is not None and effective_dpi >= 300
        )

        # 4. Cache lookup & in-flight deduplication under per-owner+export_key advisory lock
        with self._db.transaction() as conn:
            self._repo.lock_owner_request(
                conn, user.id, idempotency_key=clean_key, export_key=export_key
            )

            existing = self._find_repeated(conn, user.id, clean_key, request_hash)
            if existing is not None:
                return self._view_for_row(existing), existing.status == "completed"

            cache_hit = self._repo.get_valid_cache_entry(
                conn, owner_id=user.id, export_key=export_key, now=now
            )
            if cache_hit is not None and self._blobs.exists(cache_hit.blob_key):
                export_id = self._ids.new_id()
                row = self._repo.create_export(
                    conn,
                    export_id=export_id,
                    owner_id=user.id,
                    asset_id=request.asset_id,
                    job_id=request.job_id,
                    queue_job_id=None,
                    idempotency_key=clean_key,
                    request_hash=request_hash,
                    export_key=export_key,
                    fmt=fmt,
                    layout=layout.model_dump(mode="json"),
                    filename=filename,
                    content_type=content_type,
                    status="completed",
                    blob_key=cache_hit.blob_key,
                    size_bytes=cache_hit.size_bytes,
                    now=now,
                    finished_at=now,
                )
                self._entitlements.record_usage(
                    conn,
                    user_id=user.id,
                    kind="export_generated",
                    quantity=1,
                    ref_id=export_id,
                    at=now,
                )
                self._metrics.observe_export(
                    fmt,
                    effective_dpi,
                    cache_hit=True,
                    seconds=monotonic() - started_mono,
                )
                return self._view_for_row(row), True

            inflight = self._repo.get_inflight_by_key(
                conn, owner_id=user.id, export_key=export_key
            )
            if inflight is not None:
                return self._view_for_row(inflight), False

            if always_async:
                row = self._enqueue_async_export_tx(
                    conn,
                    user=user,
                    request=request,
                    asset_ids=asset_ids,
                    clean_key=clean_key,
                    request_hash=request_hash,
                    export_key=export_key,
                    filename=filename,
                    content_type=content_type,
                    effective_dpi=effective_dpi,
                    now=now,
                )
                return self._view_for_row(row), False

        # 5. Cheap export cache miss: attempt sync render within budget (default 2s)
        rendered_bytes: bytes | None = None
        if self._sync_budget_seconds > 0:
            executor = ThreadPoolExecutor(max_workers=1)
            future = executor.submit(
                self._render_bytes,
                svgs=svgs,
                fmt=fmt,
                layout=layout,
                dpi=effective_dpi or 300,
                is_batch=request.job_id is not None and len(svgs) > 1,
            )
            try:
                rendered_bytes = future.result(timeout=self._sync_budget_seconds)
                executor.shutdown(wait=True)
            except FuturesTimeoutError:
                executor.shutdown(wait=False)
                rendered_bytes = None
            except Exception:
                executor.shutdown(wait=True)
                raise

        if rendered_bytes is None:
            # Exceeded sync budget -> fall back to async queue (202)
            with self._db.transaction() as conn:
                self._repo.lock_owner_request(
                    conn, user.id, idempotency_key=clean_key, export_key=export_key
                )
                # The same request may have finished while this one was rendering.
                existing = self._find_repeated(conn, user.id, clean_key, request_hash)
                if existing is not None:
                    return self._view_for_row(existing), existing.status == "completed"
                inflight = self._repo.get_inflight_by_key(
                    conn, owner_id=user.id, export_key=export_key
                )
                if inflight is not None:
                    return self._view_for_row(inflight), False
                row = self._enqueue_async_export_tx(
                    conn,
                    user=user,
                    request=request,
                    asset_ids=asset_ids,
                    clean_key=clean_key,
                    request_hash=request_hash,
                    export_key=export_key,
                    filename=filename,
                    content_type=content_type,
                    effective_dpi=effective_dpi,
                    now=self._clock.now(),
                )
            return self._view_for_row(row), False

        # Sync render succeeded within budget -> store blob, cache, record usage, return 200
        blob_key = export_blob_key(user.id, export_key)
        self._blobs.put(
            blob_key,
            rendered_bytes,
            content_type=content_type,
            sha256=_export_bytes_sha256(rendered_bytes),
        )
        done_now = self._clock.now()
        expires_at = done_now + timedelta(days=EXPORT_CACHE_TTL_DAYS)
        with self._db.transaction() as conn:
            self._repo.lock_owner_request(
                conn, user.id, idempotency_key=clean_key, export_key=export_key
            )
            existing = self._find_repeated(conn, user.id, clean_key, request_hash)
            if existing is not None:
                return self._view_for_row(existing), existing.status == "completed"
            self._repo.upsert_cache_entry(
                conn,
                owner_id=user.id,
                export_key=export_key,
                blob_key=blob_key,
                content_type=content_type,
                size_bytes=len(rendered_bytes),
                now=done_now,
                expires_at=expires_at,
            )
            export_id = self._ids.new_id()
            row = self._repo.create_export(
                conn,
                export_id=export_id,
                owner_id=user.id,
                asset_id=request.asset_id,
                job_id=request.job_id,
                queue_job_id=None,
                idempotency_key=clean_key,
                request_hash=request_hash,
                export_key=export_key,
                fmt=fmt,
                layout=layout.model_dump(mode="json"),
                filename=filename,
                content_type=content_type,
                status="completed",
                blob_key=blob_key,
                size_bytes=len(rendered_bytes),
                now=done_now,
                finished_at=done_now,
            )
            self._entitlements.record_usage(
                conn,
                user_id=user.id,
                kind="export_generated",
                quantity=1,
                ref_id=export_id,
                at=done_now,
            )

        self._metrics.observe_export(
            fmt,
            effective_dpi,
            cache_hit=False,
            seconds=monotonic() - started_mono,
        )
        return self._view_for_row(row), True

    def _find_repeated(
        self, conn: Any, owner_id: UUID, idempotency_key: str, request_hash: str
    ) -> ExportRow | None:
        """Return the export this key already created.

        A key used for another request, or whose file has expired, is rejected.
        """
        existing = self._repo.get_by_idempotency(
            conn, owner_id=owner_id, idempotency_key=idempotency_key
        )
        if existing is not None and existing.request_hash != request_hash:
            raise AppError(
                409,
                "IDEMPOTENCY_CONFLICT",
                "Esta chave de idempotência pertence a outra requisição de exportação.",
            )
        if existing is not None:
            self._require_file(existing)
        return existing

    def _require_file(self, row: ExportRow) -> None:
        """Export records outlive their file, which the cache purge deletes."""
        if (
            row.status == "completed"
            and row.blob_key
            and not self._blobs.exists(row.blob_key)
        ):
            raise AppError(
                410,
                "EXPORT_EXPIRED",
                "O arquivo desta exportação expirou. Exporte novamente.",
            )

    def get_export(self, *, user: User, export_id: UUID) -> ExportView:
        """Return export status and fresh <=60s signed attachment URL after ownership check."""
        with self._db.connect() as conn:
            row = self._repo.get_export(conn, owner_id=user.id, export_id=export_id)
        if row is None:
            raise AppError(404, "NOT_FOUND", "Exportação não encontrada.")
        self._require_file(row)
        return self._view_for_row(row)

    def run_export_job(
        self, task: ExportJobTask, cancel_handle: CancellationHandle
    ) -> None:
        """Worker handler executing a queued `kind='export'` job inside cancellation_scope."""
        started_mono = monotonic()
        export_id = UUID(str(task.payload["export_id"]))
        user = User(
            id=task.owner_id,
            email_verified=True,
            token_version=0,
            status="active",
        )

        with cancellation_scope(cancel_handle):
            cancel_handle.check_cancelled()
            with self._db.transaction() as conn:
                row = self._repo.get_export(
                    conn, owner_id=task.owner_id, export_id=export_id, for_update=True
                )
                if row is None or row.status in {"completed", "failed", "cancelled"}:
                    return
                self._repo.mark_running(
                    conn,
                    owner_id=task.owner_id,
                    export_id=export_id,
                    now=self._clock.now(),
                )

            try:
                layout = ExportLayout.model_validate(row.layout)
                effective_dpi: PrintDpi | None = (
                    layout.dpi
                    if layout.dpi is not None
                    else (300 if row.format == "png" else None)
                )
                asset_ids = [UUID(aid) for aid in task.payload.get("asset_ids", [])]
                svgs = tuple(
                    self._library.get_asset_bytes(user=user, asset_id=aid)[1]
                    for aid in asset_ids
                )
                cancel_handle.check_cancelled()

                rendered_bytes = self._render_bytes(
                    svgs=svgs,
                    fmt=row.format,
                    layout=layout,
                    dpi=effective_dpi or 300,
                    is_batch=(row.job_id is not None and len(svgs) > 1),
                )
                cancel_handle.check_cancelled()

                blob_key = export_blob_key(task.owner_id, row.export_key)
                self._blobs.put(
                    blob_key,
                    rendered_bytes,
                    content_type=row.content_type,
                    sha256=_export_bytes_sha256(rendered_bytes),
                )
                done_now = self._clock.now()
                expires_at = done_now + timedelta(days=EXPORT_CACHE_TTL_DAYS)
                with self._db.transaction() as conn:
                    self._repo.lock_owner_export_key(
                        conn, task.owner_id, row.export_key
                    )
                    self._repo.upsert_cache_entry(
                        conn,
                        owner_id=task.owner_id,
                        export_key=row.export_key,
                        blob_key=blob_key,
                        content_type=row.content_type,
                        size_bytes=len(rendered_bytes),
                        now=done_now,
                        expires_at=expires_at,
                    )
                    completed = self._repo.mark_completed(
                        conn,
                        owner_id=task.owner_id,
                        export_id=export_id,
                        blob_key=blob_key,
                        size_bytes=len(rendered_bytes),
                        now=done_now,
                    )
                    if completed is not None:
                        self._entitlements.record_usage(
                            conn,
                            user_id=task.owner_id,
                            kind="export_generated",
                            quantity=1,
                            ref_id=export_id,
                            at=done_now,
                        )
                self._metrics.observe_export(
                    row.format,
                    effective_dpi,
                    cache_hit=False,
                    seconds=monotonic() - started_mono,
                )
            except WorkerCancelledError:
                with self._db.transaction() as conn:
                    self._repo.mark_cancelled(
                        conn,
                        owner_id=task.owner_id,
                        export_id=export_id,
                        now=self._clock.now(),
                    )
                raise
            except AppError as exc:
                with self._db.transaction() as conn:
                    self._repo.mark_failed(
                        conn,
                        owner_id=task.owner_id,
                        export_id=export_id,
                        error_code=exc.code,
                        error_message=exc.message,
                        now=self._clock.now(),
                    )

    def settle_ended_exports(self, conn: Any) -> None:
        """Worker hook: close exports whose queue job ended without completing them."""
        self._repo.settle_ended_queue_jobs(conn, now=self._clock.now())

    def purge_expired_cache(self) -> int:
        """Delete expired `exports_cache` entries (7-day TTL) and their blobs."""
        now = self._clock.now()
        purged = 0
        with self._db.transaction() as conn:
            expired = self._repo.lock_expired_cache_entries(conn, now=now)
            for owner_id, export_key, blob_key in expired:
                self._blobs.delete_prefix(blob_key)
                self._repo.delete_cache_entry(
                    conn, owner_id=owner_id, export_key=export_key
                )
                purged += 1
        return purged

    def _resolve_targets(
        self, *, user: User, request: ExportCreateRequest
    ) -> tuple[tuple[UUID, ...], tuple[str, ...], tuple[bytes, ...], str]:
        if request.asset_id is not None:
            asset, svg = self._library.get_asset_bytes(
                user=user, asset_id=request.asset_id
            )
            base_name = sanitize_download_filename(asset.name, default="logo")
            return (asset.id,), (asset.sha256,), (svg,), base_name

        assert request.job_id is not None
        asset_ids = self._processing.get_job_approved_asset_ids(
            user=user, job_id=request.job_id
        )
        if len(asset_ids) > 1 and request.format != "pdf":
            raise AppError(
                422,
                "INVALID_REQUEST",
                "Múltiplos logos exigem exportação em formato PDF.",
            )
        shas: list[str] = []
        svgs: list[bytes] = []
        for aid in asset_ids:
            asset, svg = self._library.get_asset_bytes(user=user, asset_id=aid)
            shas.append(asset.sha256)
            svgs.append(svg)
        return asset_ids, tuple(shas), tuple(svgs), f"logos-{request.job_id}"

    def _enqueue_async_export_tx(
        self,
        conn: Any,
        *,
        user: User,
        request: ExportCreateRequest,
        asset_ids: tuple[UUID, ...],
        clean_key: str,
        request_hash: str,
        export_key: str,
        filename: str,
        content_type: str,
        effective_dpi: PrintDpi | None,
        now: Any,
    ) -> ExportRow:
        export_id = self._ids.new_id()
        row = self._repo.create_export(
            conn,
            export_id=export_id,
            owner_id=user.id,
            asset_id=request.asset_id,
            job_id=request.job_id,
            queue_job_id=None,
            idempotency_key=clean_key,
            request_hash=request_hash,
            export_key=export_key,
            fmt=request.format,
            layout=request.layout.model_dump(mode="json"),
            filename=filename,
            content_type=content_type,
            status="queued",
            blob_key=None,
            size_bytes=None,
            now=now,
        )
        queue_job_id = self._processing.enqueue_export_job(
            conn,
            owner_id=user.id,
            export_id=export_id,
            payload={
                "export_id": str(export_id),
                "asset_ids": [str(aid) for aid in asset_ids],
                "dpi": effective_dpi,
            },
        )
        self._repo.set_queue_job_id(
            conn, export_id=export_id, queue_job_id=queue_job_id
        )
        return row

    def _render_bytes(
        self,
        *,
        svgs: tuple[bytes, ...],
        fmt: ExportFormat,
        layout: ExportLayout,
        dpi: PrintDpi,
        is_batch: bool,
    ) -> bytes:
        if is_batch or (len(svgs) > 1 and fmt == "pdf"):
            return self._renderer.render_batch_pdf(
                svgs,
                width_mm=layout.width_mm,
                height_mm=layout.height_mm,
                margin_mm=layout.margin_mm,
                outline=layout.outline,
            )
        return self._renderer.render_asset_export(
            svgs[0],
            fmt=fmt,
            width_mm=layout.width_mm,
            height_mm=layout.height_mm,
            margin_mm=layout.margin_mm,
            dpi=dpi,
            outline=layout.outline,
        )

    def _view_for_row(self, row: ExportRow) -> ExportView:
        download_url: str | None = None
        if row.status == "completed" and row.blob_key:
            download_url = self._blobs.signed_url(
                row.blob_key,
                ttl_s=MAX_SIGNED_GET_TTL_SECONDS,
                filename=row.filename,
                disposition="attachment",
                content_type=row.content_type,
            )
        return ExportView(
            export_id=row.id,
            status=row.status,
            format=row.format,
            filename=row.filename,
            size_bytes=row.size_bytes,
            download_url=download_url,
            error_code=row.error_code,
            error_message=row.error_message,
            created_at=row.created_at,
            finished_at=row.finished_at,
        )


__all__ = ["DeliveryService"]
