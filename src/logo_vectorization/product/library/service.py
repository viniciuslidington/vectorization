"""Library domain service: projects, uploads, documents, selections, assets, purge, export."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any
from uuid import UUID

import psycopg
from pydantic import TypeAdapter

from ...core import DetectionResult, Document, digest_bytes
from ...ingestion import MemoryArtifactStore
from ..entitlements.models import Action
from ..entitlements.service import StaticEntitlements
from ..identity.models import User
from ..platform.clock import Clock, SystemClock
from ..platform.db import DatabasePool
from ..platform.errors import AppError
from ..platform.ids import IdGenerator, Uuid7Generator
from ..platform.observability import get_product_logger, log_structured
from ..settings import ProductSettings
from ..storage.models import (
    MAX_SIGNED_GET_TTL_SECONDS,
    BlobNotFoundError,
    BlobStore,
    asset_svg_key,
    document_artifact_key,
    document_blob_prefix,
    document_preview_key,
    document_source_key,
    sanitize_download_filename,
    upload_blob_key,
    user_blob_prefix,
    user_upload_prefix,
)
from .inspection import (
    MAX_DIRECT_UPLOAD_BYTES,
    MAX_SELECTION_HISTORY,
    build_page_views,
    inspect_document_bytes,
    sanitize_filename_display,
    validate_and_build_selection,
)
from .models import (
    AssetDetail,
    AssetSummary,
    DocumentDetailView,
    DocumentSummary,
    PaginatedAssets,
    PaginatedProjects,
    ProjectDetail,
    ProjectSummary,
    PurgeStats,
    RegionV2,
    SelectionHistoryEntry,
    SelectionHistoryView,
    SelectionV2,
    SelectionWriteV2,
    UploadCreateResponse,
)
from .repository import (
    AssetRow,
    DocumentRow,
    LibraryRepository,
    ProjectRow,
)

_DETECTIONS_ADAPTER = TypeAdapter(tuple[DetectionResult, ...])
_REGIONS_ADAPTER = TypeAdapter(tuple[RegionV2, ...])

SOFT_DELETE_GRACE = timedelta(hours=24)
UNVERIFIED_SOURCE_RETENTION = timedelta(hours=24)
MAX_PROJECT_JOBS = 50
DIRECT_UPLOAD_PRESIGN_TTL_SECONDS = 600
PENDING_UPLOAD_PURGE_GRACE = timedelta(hours=24)


class _UploadAlreadyCompleted(Exception):
    """Another request created the document for this upload first."""

    def __init__(self, document_id: UUID) -> None:
        super().__init__(document_id)
        self.document_id = document_id


class LibraryService:
    """Coordinates library persistence, object storage, quotas, and retention."""

    def __init__(
        self,
        *,
        db: DatabasePool,
        blob_store: BlobStore,
        entitlements: StaticEntitlements,
        settings: ProductSettings,
        clock: Clock | None = None,
        id_gen: IdGenerator | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self._db = db
        self._blobs = blob_store
        self._entitlements = entitlements
        self._settings = settings
        self._clock = clock or SystemClock()
        self._ids = id_gen or Uuid7Generator(self._clock)
        self._repo = LibraryRepository()
        self._logger = logger or get_product_logger()

    # ---- Projects (LIB-02) ----

    def create_project(self, *, user: User, name: str) -> ProjectSummary:
        clean_name = " ".join(name.split()).strip()[:160]
        if not clean_name:
            raise AppError(
                422, "INVALID_REQUEST", "O nome do projeto não pode ficar vazio."
            )
        now = self._clock.now()
        project_id = self._ids.new_id()
        with self._db.transaction() as conn:
            if self._settings.auth.mode == "local":
                self._repo.ensure_local_dev_user(conn, user.id, now)
            row = self._repo.create_project(
                conn,
                project_id=project_id,
                owner_id=user.id,
                name=clean_name,
                now=now,
            )
        return _to_project_summary(row)

    def list_projects(
        self,
        *,
        user: User,
        cursor: str | None = None,
        limit: int = 24,
        q: str | None = None,
    ) -> PaginatedProjects:
        clamped_limit = max(1, min(limit, 100))
        with self._db.connect() as conn:
            rows, next_cursor = self._repo.list_projects(
                conn,
                owner_id=user.id,
                q=q,
                cursor=cursor,
                limit=clamped_limit,
            )
        return PaginatedProjects(
            items=tuple(_to_project_summary(r) for r in rows),
            next_cursor=next_cursor,
        )

    def get_project(self, *, user: User, project_id: UUID) -> ProjectDetail:
        with self._db.connect() as conn:
            project = self._repo.get_project(
                conn, owner_id=user.id, project_id=project_id
            )
            if project is None:
                raise AppError(404, "NOT_FOUND", "Projeto não encontrado.")
            docs = self._repo.list_documents_for_project(
                conn, owner_id=user.id, project_id=project_id
            )
            assets, _ = self._repo.list_assets(
                conn, owner_id=user.id, project_id=project_id, cursor=None, limit=100
            )
            jobs = self._repo.list_jobs_for_project(
                conn, owner_id=user.id, project_id=project_id, limit=MAX_PROJECT_JOBS
            )
            verified = self._repo.is_user_email_verified(conn, user.id)
        limits = self._entitlements.limits_for(user.id)
        retention_delta = (
            timedelta(days=limits.source_retention_days)
            if verified
            else UNVERIFIED_SOURCE_RETENTION
        )
        return ProjectDetail(
            id=project.id,
            name=project.name,
            document_count=project.document_count,
            asset_count=project.asset_count,
            thumbnail_url=project.thumbnail_url,
            created_at=project.created_at,
            updated_at=project.updated_at,
            documents=tuple(
                _to_document_summary(doc, retention_delta=retention_delta)
                for doc in docs
            ),
            assets=tuple(_to_asset_summary(a) for a in assets),
            jobs=tuple(jobs),
            last_job=jobs[0] if jobs else None,
        )

    def update_project(
        self, *, user: User, project_id: UUID, name: str
    ) -> ProjectSummary:
        clean_name = " ".join(name.split()).strip()[:160]
        if not clean_name:
            raise AppError(
                422, "INVALID_REQUEST", "O nome do projeto não pode ficar vazio."
            )
        now = self._clock.now()
        with self._db.transaction() as conn:
            updated = self._repo.update_project_name(
                conn,
                owner_id=user.id,
                project_id=project_id,
                name=clean_name,
                now=now,
            )
        if updated is None:
            raise AppError(404, "NOT_FOUND", "Projeto não encontrado.")
        return _to_project_summary(updated)

    def delete_project(self, *, user: User, project_id: UUID) -> None:
        now = self._clock.now()
        with self._db.transaction() as conn:
            deleted = self._repo.soft_delete_project(
                conn, owner_id=user.id, project_id=project_id, now=now
            )
        if not deleted:
            raise AppError(404, "NOT_FOUND", "Projeto não encontrado.")

    # ---- Direct & Presigned Uploads / Documents (LIB-03) ----

    def upload_direct_document(
        self,
        *,
        user: User,
        project_id: UUID,
        data: bytes,
        filename: str | None = None,
    ) -> DocumentDetailView:
        """Upload a <= 4 MiB document directly to /v2/projects/{id}/documents."""
        with self._db.connect() as conn:
            project = self._repo.get_project(
                conn, owner_id=user.id, project_id=project_id
            )
        if project is None:
            raise AppError(404, "NOT_FOUND", "Projeto não encontrado.")

        if len(data) > MAX_DIRECT_UPLOAD_BYTES:
            raise AppError(
                413,
                "LIMIT_EXCEEDED",
                "Envio direto limitado a 4 MiB; utilize /v2/uploads para arquivos maiores.",
            )

        self._entitlements.check(user, Action.UPLOAD, file_bytes=len(data))
        return self._inspect_and_persist_document(
            user=user,
            project_id=project_id,
            data=data,
            filename_display=sanitize_filename_display(filename),
        )

    def create_presigned_upload(
        self,
        *,
        user: User,
        project_id: UUID,
        size: int,
        sha256: str,
        filename: str | None = None,
    ) -> UploadCreateResponse:
        """Issue a 10-min presigned PUT URL with fixed Content-Length (LIB-03)."""
        with self._db.connect() as conn:
            project = self._repo.get_project(
                conn, owner_id=user.id, project_id=project_id
            )
        if project is None:
            raise AppError(404, "NOT_FOUND", "Projeto não encontrado.")

        self._entitlements.check(user, Action.UPLOAD, file_bytes=size)
        upload_id = self._ids.new_id()
        blob_key = upload_blob_key(user.id, upload_id)
        clean_filename = sanitize_filename_display(filename)
        presigned = self._blobs.signed_put_url(
            blob_key,
            ttl_s=DIRECT_UPLOAD_PRESIGN_TTL_SECONDS,
            content_length=size,
            content_type="application/octet-stream",
        )
        now = self._clock.now()
        with self._db.transaction() as conn:
            self._repo.create_upload(
                conn,
                upload_id=upload_id,
                owner_id=user.id,
                project_id=project_id,
                blob_key=blob_key,
                filename_display=clean_filename,
                expected_size_bytes=size,
                expected_sha256=sha256.lower(),
                expires_at=presigned.expires_at,
                now=now,
            )
        return UploadCreateResponse(
            upload_id=upload_id,
            url=presigned.url,
            headers=presigned.headers,
            expires_at=presigned.expires_at,
        )

    def complete_presigned_upload(
        self, *, user: User, upload_id: UUID
    ) -> DocumentDetailView:
        """Verify direct-to-storage upload size & sha256, inspect, and create document."""
        now = self._clock.now()
        existing_doc_id: UUID | None = None
        with self._db.transaction() as conn:
            upload_row = self._repo.get_upload_for_update(
                conn, owner_id=user.id, upload_id=upload_id
            )
            if upload_row is None:
                raise AppError(404, "NOT_FOUND", "Envio não encontrado.")
            if upload_row.status == "completed" and upload_row.document_id is not None:
                existing_doc_id = upload_row.document_id
            elif upload_row.status == "expired" or upload_row.expires_at <= now:
                self._repo.mark_upload_expired(conn, upload_id)
                raise AppError(
                    422,
                    "UPLOAD_INCOMPLETE",
                    "A URL de envio expirou antes da conclusão.",
                )

        if existing_doc_id is not None:
            return self.get_document(user=user, document_id=existing_doc_id)

        try:
            data = self._blobs.get(upload_row.blob_key)
        except BlobNotFoundError as exc:
            # Completing the same upload in another request deletes this file.
            with self._db.transaction() as conn:
                latest = self._repo.get_upload_for_update(
                    conn, owner_id=user.id, upload_id=upload_id
                )
            if latest is not None and latest.document_id is not None:
                return self.get_document(user=user, document_id=latest.document_id)
            raise AppError(
                422,
                "UPLOAD_INCOMPLETE",
                "O arquivo ainda não foi enviado para o armazenamento.",
            ) from exc

        actual_sha256 = digest_bytes(data)
        if (
            len(data) != upload_row.expected_size_bytes
            or actual_sha256 != upload_row.expected_sha256.lower()
        ):
            self._blobs.delete_prefix(upload_row.blob_key)
            raise AppError(
                422,
                "UPLOAD_HASH_MISMATCH",
                "Tamanho ou hash do arquivo enviado não confere com o informado.",
            )

        try:
            doc_view = self._inspect_and_persist_document(
                user=user,
                project_id=upload_row.project_id,
                data=data,
                filename_display=upload_row.filename_display,
                completed_upload_id=upload_row.id,
            )
        except _UploadAlreadyCompleted as done:
            return self.get_document(user=user, document_id=done.document_id)
        self._blobs.delete_prefix(upload_row.blob_key)
        return doc_view

    def _inspect_and_persist_document(
        self,
        *,
        user: User,
        project_id: UUID,
        data: bytes,
        filename_display: str,
        completed_upload_id: UUID | None = None,
    ) -> DocumentDetailView:
        limits = self._entitlements.limits_for(user.id)
        doc_id = self._ids.new_id()
        inspected = inspect_document_bytes(
            data,
            document_id=doc_id,
            max_input_bytes=limits.max_file_bytes,
            max_pages=limits.max_pages,
            max_pixels=self._settings.limits.max_pixels,
        )

        # Store source, previews, and inspection artifacts in BlobStore before DB commit.
        source_key = document_source_key(user.id, doc_id)
        preview_keys: dict[str, str] = {}
        artifact_keys: dict[str, str] = {}
        stored_ref_keys: set[str] = {inspected.document.source_ref.key}

        try:
            self._blobs.put(
                source_key,
                data,
                content_type=inspected.document.source_ref.content_type,
                sha256=inspected.document.source_ref.sha256,
            )
            for page in inspected.document.pages:
                if page.preview is None:
                    continue
                ref = page.preview.artifact
                preview_bytes = inspected.artifacts.resolve(ref)
                p_key = document_preview_key(user.id, doc_id, page.index)
                self._blobs.put(
                    p_key,
                    preview_bytes,
                    content_type=ref.content_type,
                    sha256=ref.sha256,
                )
                preview_keys[str(page.index)] = p_key
                stored_ref_keys.add(ref.key)

            for ref_key, content in inspected.artifacts.items():
                if ref_key in stored_ref_keys:
                    continue
                a_key = document_artifact_key(user.id, doc_id, ref_key)
                self._blobs.put(
                    a_key,
                    content,
                    content_type="application/octet-stream",
                    sha256=digest_bytes(content),
                )
                artifact_keys[ref_key] = a_key

            now = self._clock.now()
            document_json = inspected.document.model_dump(mode="json")
            detections_json = [
                det.model_dump(mode="json") for det in inspected.detections
            ]
            regions_payload = [
                reg.model_dump(mode="json") for reg in inspected.initial_regions
            ]

            with self._db.transaction() as conn:
                if completed_upload_id is not None:
                    # Overlapping requests both get here; the first one wins.
                    upload_row = self._repo.get_upload_for_update(
                        conn, owner_id=user.id, upload_id=completed_upload_id
                    )
                    if upload_row is None:
                        raise AppError(404, "NOT_FOUND", "Envio não encontrado.")
                    if upload_row.document_id is not None:
                        raise _UploadAlreadyCompleted(upload_row.document_id)
                doc_row = self._repo.create_document(
                    conn,
                    document_id=doc_id,
                    project_id=project_id,
                    owner_id=user.id,
                    filename_display=filename_display,
                    source_format=inspected.document.source_format.value,
                    size_bytes=len(data),
                    sha256=inspected.document.source_ref.sha256,
                    status="ready",
                    page_count=len(inspected.document.pages),
                    document_json=document_json,
                    detections_json=detections_json,
                    source_blob_key=source_key,
                    preview_blob_keys=preview_keys,
                    artifact_blob_keys=artifact_keys,
                    now=now,
                )
                self._repo.insert_selection_revision(
                    conn,
                    document_id=doc_id,
                    revision=0,
                    regions_payload=regions_payload,
                    actor_id=user.id,
                    now=now,
                )
                self._repo.touch_project(conn, project_id, now)
                if completed_upload_id is not None:
                    self._repo.mark_upload_completed(
                        conn,
                        upload_id=completed_upload_id,
                        document_id=doc_id,
                        now=now,
                    )
                self._entitlements.record_usage(
                    conn,
                    user_id=user.id,
                    kind="document_uploaded",
                    quantity=1,
                    ref_id=doc_id,
                    at=now,
                )
                verified = self._repo.is_user_email_verified(conn, user.id)
        except Exception:
            self._blobs.delete_prefix(document_blob_prefix(user.id, doc_id))
            raise

        retention_delta = (
            timedelta(days=limits.source_retention_days)
            if verified
            else UNVERIFIED_SOURCE_RETENTION
        )
        return _build_document_detail(
            doc_row=doc_row,
            document=inspected.document,
            detections=inspected.detections,
            selection=SelectionV2(
                revision=0, actor=user.id, regions=inspected.initial_regions
            ),
            retention_delta=retention_delta,
        )

    def get_document(self, *, user: User, document_id: UUID) -> DocumentDetailView:
        now = self._clock.now()
        with self._db.transaction() as conn:
            doc_row = self._repo.get_document(
                conn, owner_id=user.id, document_id=document_id
            )
            if doc_row is None:
                raise AppError(404, "NOT_FOUND", "Documento não encontrado.")
            self._repo.touch_document_access(conn, document_id, now)
            rev_row = self._repo.get_latest_selection_revision(conn, document_id)
            verified = self._repo.is_user_email_verified(conn, user.id)

        limits = self._entitlements.limits_for(user.id)
        retention_delta = (
            timedelta(days=limits.source_retention_days)
            if verified
            else UNVERIFIED_SOURCE_RETENTION
        )
        document = Document.model_validate(doc_row.document_json, strict=False)
        detections = _DETECTIONS_ADAPTER.validate_python(
            doc_row.detections_json, strict=False
        )
        regions = (
            _REGIONS_ADAPTER.validate_python(rev_row.payload, strict=False)
            if rev_row is not None
            else ()
        )
        selection = SelectionV2(
            revision=rev_row.revision if rev_row is not None else 0,
            actor=rev_row.actor_id if rev_row is not None else None,
            regions=regions,
        )
        refreshed_row = DocumentRow(
            **{
                **doc_row.__dict__,
                "last_accessed_at": now,
            }
        )
        return _build_document_detail(
            doc_row=refreshed_row,
            document=document,
            detections=detections,
            selection=selection,
            retention_delta=retention_delta,
        )

    def get_document_preview_url(
        self, *, user: User, document_id: UUID, page: int
    ) -> str:
        if page < 0:
            raise AppError(404, "NOT_FOUND", "Prévia não encontrada.")
        now = self._clock.now()
        with self._db.transaction() as conn:
            doc_row = self._repo.get_document(
                conn, owner_id=user.id, document_id=document_id
            )
            if doc_row is None:
                raise AppError(404, "NOT_FOUND", "Documento não encontrado.")
            if doc_row.status == "archived":
                raise AppError(
                    409,
                    "DOCUMENT_ARCHIVED",
                    "O arquivo original expirou e foi arquivado.",
                )
            blob_key = doc_row.preview_blob_keys.get(str(page))
            if not blob_key:
                raise AppError(404, "NOT_FOUND", "Prévia da página não encontrada.")
            self._repo.touch_document_access(conn, document_id, now)

        return self._blobs.signed_url(
            blob_key,
            ttl_s=MAX_SIGNED_GET_TTL_SECONDS,
            filename=f"page-{page}.png",
            disposition="inline",
            content_type="image/png",
        )

    def delete_document(self, *, user: User, document_id: UUID) -> None:
        now = self._clock.now()
        with self._db.transaction() as conn:
            deleted = self._repo.soft_delete_document(
                conn, owner_id=user.id, document_id=document_id, now=now
            )
        if not deleted:
            raise AppError(404, "NOT_FOUND", "Documento não encontrado.")

    # ---- Selections (LIB-04) ----

    def get_selection(self, *, user: User, document_id: UUID) -> SelectionV2:
        with self._db.connect() as conn:
            doc_row = self._repo.get_document(
                conn, owner_id=user.id, document_id=document_id
            )
            if doc_row is None:
                raise AppError(404, "NOT_FOUND", "Documento não encontrado.")
            rev_row = self._repo.get_latest_selection_revision(conn, document_id)
        if rev_row is None:
            return SelectionV2(revision=0, actor=None, regions=())
        return SelectionV2(
            revision=rev_row.revision,
            actor=rev_row.actor_id,
            regions=_REGIONS_ADAPTER.validate_python(rev_row.payload, strict=False),
        )

    def update_selection(
        self, *, user: User, document_id: UUID, request: SelectionWriteV2
    ) -> SelectionV2:
        now = self._clock.now()
        with self._db.transaction() as conn:
            doc_row = self._repo.get_document(
                conn, owner_id=user.id, document_id=document_id, for_update=True
            )
            if doc_row is None:
                raise AppError(404, "NOT_FOUND", "Documento não encontrado.")
            latest = self._repo.get_latest_selection_revision(conn, document_id)
            current_revision = latest.revision if latest is not None else 0
            if current_revision != request.expected_revision:
                raise AppError(
                    409,
                    "REVISION_CONFLICT",
                    "A seleção foi alterada em outra sessão. Recarregue antes de salvar.",
                )
            document = Document.model_validate(doc_row.document_json, strict=False)
            detections = _DETECTIONS_ADAPTER.validate_python(
                doc_row.detections_json, strict=False
            )
            new_selection = validate_and_build_selection(
                document_id=document_id,
                document=document,
                detections=detections,
                actor_id=user.id,
                request=request,
            )
            self._repo.insert_selection_revision(
                conn,
                document_id=document_id,
                revision=new_selection.revision,
                regions_payload=[
                    r.model_dump(mode="json") for r in new_selection.regions
                ],
                actor_id=user.id,
                now=now,
            )
            self._repo.prune_selection_history(
                conn, document_id, keep=MAX_SELECTION_HISTORY
            )
            self._repo.touch_document_access(conn, document_id, now)
            self._repo.touch_project(conn, doc_row.project_id, now)
        return new_selection

    def get_selection_history(
        self, *, user: User, document_id: UUID, limit: int = 20
    ) -> SelectionHistoryView:
        clamped = max(1, min(limit, MAX_SELECTION_HISTORY))
        with self._db.connect() as conn:
            doc_row = self._repo.get_document(
                conn, owner_id=user.id, document_id=document_id
            )
            if doc_row is None:
                raise AppError(404, "NOT_FOUND", "Documento não encontrado.")
            rows = self._repo.list_selection_history(
                conn, document_id=document_id, limit=clamped
            )
        return SelectionHistoryView(
            items=tuple(
                SelectionHistoryEntry(
                    revision=row.revision,
                    actor_id=row.actor_id,
                    created_at=row.created_at,
                    regions=_REGIONS_ADAPTER.validate_python(row.payload, strict=False),
                )
                for row in rows
            )
        )

    # ---- Assets (LIB-05) + F3 integration helpers ----

    def create_asset(
        self,
        *,
        user: User,
        project_id: UUID,
        document_id: UUID | None,
        svg_bytes: bytes,
        strategy: str,
        name: str | None = None,
        job_id: UUID | None = None,
        region_id: UUID | None = None,
        view_box: dict[str, Any] | None = None,
        quality: dict[str, Any] | None = None,
        conn: psycopg.Connection[Any] | None = None,
    ) -> AssetDetail:
        """Persist an approved SVG asset into BlobStore and `assets` (for F3 & library)."""
        now = self._clock.now()
        asset_id = self._ids.new_id()
        blob_key = asset_svg_key(user.id, asset_id)
        sha256 = digest_bytes(svg_bytes)
        size_bytes = len(svg_bytes)

        if conn is not None:
            project = self._repo.get_project(
                conn, owner_id=user.id, project_id=project_id
            )
            if project is None:
                raise AppError(404, "NOT_FOUND", "Projeto não encontrado.")
            self._entitlements.check(
                user, Action.STORAGE, quantity=size_bytes, conn=conn
            )
            existing_count = self._repo.count_project_assets(conn, project_id)
            resolved_name = sanitize_filename_display(
                name, fallback=f"{project.name} – logo {existing_count + 1}"
            )[:160]
            self._blobs.put(
                blob_key,
                svg_bytes,
                content_type="image/svg+xml",
                sha256=sha256,
            )
            try:
                row = self._persist_asset_rows(
                    conn,
                    asset_id=asset_id,
                    user=user,
                    project_id=project_id,
                    document_id=document_id,
                    job_id=job_id,
                    region_id=region_id,
                    resolved_name=resolved_name,
                    sha256=sha256,
                    size_bytes=size_bytes,
                    view_box=view_box,
                    strategy=strategy,
                    quality=quality,
                    blob_key=blob_key,
                    now=now,
                )
            except Exception:
                self._blobs.delete_prefix(blob_key)
                raise
            return _to_asset_detail(row)

        with self._db.connect() as read_conn:
            project = self._repo.get_project(
                read_conn, owner_id=user.id, project_id=project_id
            )
            if project is None:
                raise AppError(404, "NOT_FOUND", "Projeto não encontrado.")
            self._entitlements.check(
                user, Action.STORAGE, quantity=size_bytes, conn=read_conn
            )
            existing_count = self._repo.count_project_assets(read_conn, project_id)

        resolved_name = sanitize_filename_display(
            name, fallback=f"{project.name} – logo {existing_count + 1}"
        )[:160]

        self._blobs.put(
            blob_key,
            svg_bytes,
            content_type="image/svg+xml",
            sha256=sha256,
        )
        try:
            with self._db.transaction() as tx:
                self._entitlements.check(
                    user, Action.STORAGE, quantity=size_bytes, conn=tx
                )
                row = self._persist_asset_rows(
                    tx,
                    asset_id=asset_id,
                    user=user,
                    project_id=project_id,
                    document_id=document_id,
                    job_id=job_id,
                    region_id=region_id,
                    resolved_name=resolved_name,
                    sha256=sha256,
                    size_bytes=size_bytes,
                    view_box=view_box,
                    strategy=strategy,
                    quality=quality,
                    blob_key=blob_key,
                    now=now,
                )
        except Exception:
            self._blobs.delete_prefix(blob_key)
            raise

        return _to_asset_detail(row)

    def _persist_asset_rows(
        self,
        conn: psycopg.Connection[Any],
        *,
        asset_id: UUID,
        user: User,
        project_id: UUID,
        document_id: UUID | None,
        job_id: UUID | None,
        region_id: UUID | None,
        resolved_name: str,
        sha256: str,
        size_bytes: int,
        view_box: dict[str, Any] | None,
        strategy: str,
        quality: dict[str, Any] | None,
        blob_key: str,
        now: Any,
    ) -> AssetRow:
        row = self._repo.create_asset(
            conn,
            asset_id=asset_id,
            owner_id=user.id,
            project_id=project_id,
            document_id=document_id,
            job_id=job_id,
            region_id=region_id,
            name=resolved_name,
            sha256=sha256,
            size_bytes=size_bytes,
            view_box=view_box or {},
            strategy=strategy,
            quality=quality or {},
            blob_key=blob_key,
            now=now,
        )
        self._repo.touch_project(conn, project_id, now)
        self._entitlements.record_usage(
            conn,
            user_id=user.id,
            kind="region_approved",
            quantity=1,
            ref_id=asset_id,
            at=now,
        )
        self._entitlements.record_usage(
            conn,
            user_id=user.id,
            kind="storage_delta",
            quantity=size_bytes,
            ref_id=asset_id,
            at=now,
        )
        return row

    def list_assets(
        self,
        *,
        user: User,
        project_id: UUID | None = None,
        cursor: str | None = None,
        limit: int = 24,
    ) -> PaginatedAssets:
        clamped_limit = max(1, min(limit, 100))
        with self._db.connect() as conn:
            if project_id is not None:
                project = self._repo.get_project(
                    conn, owner_id=user.id, project_id=project_id
                )
                if project is None:
                    raise AppError(404, "NOT_FOUND", "Projeto não encontrado.")
            rows, next_cursor = self._repo.list_assets(
                conn,
                owner_id=user.id,
                project_id=project_id,
                cursor=cursor,
                limit=clamped_limit,
            )
        return PaginatedAssets(
            items=tuple(_to_asset_summary(r) for r in rows),
            next_cursor=next_cursor,
        )

    def get_asset(self, *, user: User, asset_id: UUID) -> AssetDetail:
        with self._db.connect() as conn:
            row = self._repo.get_asset(conn, owner_id=user.id, asset_id=asset_id)
        if row is None:
            raise AppError(404, "NOT_FOUND", "Logo não encontrado.")
        return _to_asset_detail(row)

    def update_asset(self, *, user: User, asset_id: UUID, name: str) -> AssetDetail:
        clean_name = " ".join(name.split()).strip()[:160]
        if not clean_name:
            raise AppError(
                422, "INVALID_REQUEST", "O nome do logo não pode ficar vazio."
            )
        with self._db.transaction() as conn:
            row = self._repo.update_asset_name(
                conn, owner_id=user.id, asset_id=asset_id, name=clean_name
            )
        if row is None:
            raise AppError(404, "NOT_FOUND", "Logo não encontrado.")
        return _to_asset_detail(row)

    def delete_asset(self, *, user: User, asset_id: UUID) -> None:
        now = self._clock.now()
        with self._db.transaction() as conn:
            row = self._repo.soft_delete_asset(
                conn, owner_id=user.id, asset_id=asset_id, now=now
            )
            if row is None:
                raise AppError(404, "NOT_FOUND", "Logo não encontrado.")
            self._entitlements.record_usage(
                conn,
                user_id=user.id,
                kind="storage_delta",
                quantity=-row.size_bytes,
                ref_id=row.id,
                at=now,
            )

    def get_asset_svg_url(self, *, user: User, asset_id: UUID) -> str:
        with self._db.connect() as conn:
            row = self._repo.get_asset(conn, owner_id=user.id, asset_id=asset_id)
        if row is None:
            raise AppError(404, "NOT_FOUND", "Logo não encontrado.")
        safe = sanitize_download_filename(row.name, default="logo")
        filename = safe if safe.lower().endswith(".svg") else f"{safe}.svg"
        return self._blobs.signed_url(
            row.blob_key,
            ttl_s=MAX_SIGNED_GET_TTL_SECONDS,
            filename=filename,
            disposition="attachment",
            content_type="image/svg+xml",
        )

    def get_asset_preview_url(self, *, user: User, asset_id: UUID) -> str:
        with self._db.connect() as conn:
            row = self._repo.get_asset(conn, owner_id=user.id, asset_id=asset_id)
        if row is None:
            raise AppError(404, "NOT_FOUND", "Logo não encontrado.")
        return self._blobs.signed_url(
            row.blob_key,
            ttl_s=MAX_SIGNED_GET_TTL_SECONDS,
            filename=None,
            disposition="inline",
            content_type="image/svg+xml",
        )

    def get_asset_bytes(
        self, *, user: User, asset_id: UUID
    ) -> tuple[AssetDetail, bytes]:
        """Read an approved SVG asset's bytes for delivery/export (for F3 & LCH-03)."""
        with self._db.connect() as conn:
            row = self._repo.get_asset(conn, owner_id=user.id, asset_id=asset_id)
        if row is None:
            raise AppError(404, "NOT_FOUND", "Logo não encontrado.")
        try:
            content = self._blobs.get(row.blob_key)
        except BlobNotFoundError as exc:
            raise AppError(404, "NOT_FOUND", "Arquivo do logo não encontrado.") from exc
        return _to_asset_detail(row), content

    def get_document_selection_state(
        self,
        *,
        owner_id: UUID,
        document_id: UUID,
        conn: psycopg.Connection[Any] | None = None,
    ) -> tuple[UUID, str, SelectionV2]:
        """Return `(project_id, document_status, latest_selection)` for job creation."""
        if conn is not None:
            doc_row = self._repo.get_document(
                conn, owner_id=owner_id, document_id=document_id
            )
            if doc_row is None:
                raise AppError(404, "NOT_FOUND", "Documento não encontrado.")
            rev_row = self._repo.get_latest_selection_revision(conn, document_id)
        else:
            with self._db.connect() as read_conn:
                doc_row = self._repo.get_document(
                    read_conn, owner_id=owner_id, document_id=document_id
                )
                if doc_row is None:
                    raise AppError(404, "NOT_FOUND", "Documento não encontrado.")
                rev_row = self._repo.get_latest_selection_revision(
                    read_conn, document_id
                )
        selection = SelectionV2(
            revision=rev_row.revision if rev_row is not None else 0,
            actor=rev_row.actor_id if rev_row is not None else None,
            regions=(
                _REGIONS_ADAPTER.validate_python(rev_row.payload, strict=False)
                if rev_row is not None
                else ()
            ),
        )
        return doc_row.project_id, doc_row.status, selection

    def get_document_project_id(self, *, owner_id: UUID, document_id: UUID) -> UUID:
        """Return the owning project_id for `document_id` or raise 404."""
        with self._db.connect() as conn:
            doc_row = self._repo.get_document(
                conn, owner_id=owner_id, document_id=document_id
            )
        if doc_row is None:
            raise AppError(404, "NOT_FOUND", "Documento não encontrado.")
        return doc_row.project_id

    def load_document_for_processing(
        self, *, owner_id: UUID, document_id: UUID
    ) -> tuple[Document, tuple[DetectionResult, ...], SelectionV2, MemoryArtifactStore]:
        """Load document metadata, current selection, and blobs into an ArtifactStore (for F3)."""
        with self._db.connect() as conn:
            doc_row = self._repo.get_document(
                conn, owner_id=owner_id, document_id=document_id
            )
            if doc_row is None:
                raise AppError(404, "NOT_FOUND", "Documento não encontrado.")
            if doc_row.status == "archived" or not doc_row.source_blob_key:
                raise AppError(
                    409,
                    "DOCUMENT_ARCHIVED",
                    "O arquivo original expirou e foi arquivado; envie novamente para reprocessar.",
                )
            rev_row = self._repo.get_latest_selection_revision(conn, document_id)

        document = Document.model_validate(doc_row.document_json, strict=False)
        detections = _DETECTIONS_ADAPTER.validate_python(
            doc_row.detections_json, strict=False
        )
        items: list[tuple[str, bytes]] = []
        items.append(
            (document.source_ref.key, self._blobs.get(doc_row.source_blob_key))
        )
        for page in document.pages:
            if page.preview is not None:
                p_key = doc_row.preview_blob_keys.get(str(page.index))
                if p_key:
                    items.append((page.preview.artifact.key, self._blobs.get(p_key)))
        for ref_key, b_key in doc_row.artifact_blob_keys.items():
            items.append((ref_key, self._blobs.get(b_key)))

        selection = SelectionV2(
            revision=rev_row.revision if rev_row is not None else 0,
            actor=rev_row.actor_id if rev_row is not None else None,
            regions=(
                _REGIONS_ADAPTER.validate_python(rev_row.payload, strict=False)
                if rev_row is not None
                else ()
            ),
        )
        return (
            document,
            detections,
            selection,
            MemoryArtifactStore.from_items(items),
        )

    # ---- Export (LCH-03) ----

    def collect_user_export(self, user_id: UUID) -> dict[str, Any]:
        """Collect projects, documents metadata, SVG assets, and usage history for LCH-03."""
        with self._db.connect() as conn:
            projects = self._repo.list_projects_for_export(conn, user_id)
            assets = self._repo.list_assets_for_export(conn, user_id)

        asset_entries: list[dict[str, Any]] = []
        asset_files: dict[str, bytes] = {}
        for asset in assets:
            file_rel = f"assets/{asset.id}.svg"
            try:
                svg_bytes = self._blobs.get(asset.blob_key)
                asset_files[file_rel] = svg_bytes
            except BlobNotFoundError:
                pass
            asset_entries.append(
                {
                    "id": str(asset.id),
                    "project_id": str(asset.project_id),
                    "document_id": str(asset.document_id)
                    if asset.document_id
                    else None,
                    "name": asset.name,
                    "sha256": asset.sha256,
                    "size_bytes": asset.size_bytes,
                    "strategy": asset.strategy,
                    "created_at": asset.created_at.isoformat(),
                    "file": file_rel if file_rel in asset_files else None,
                }
            )

        usage_data = self._entitlements.collect_usage_export(user_id)
        return {
            "projects": projects,
            "assets": asset_entries,
            "asset_files": asset_files,
            "usage": usage_data,
        }

    # ---- Retention & Purge (LIB-07, LIB-08) ----

    def run_purge_cycle(self, *, include_orphan_scan: bool = False) -> PurgeStats:
        """Execute one idempotent retention & physical purge pass with row locks."""
        now = self._clock.now()
        soft_delete_cutoff = now - SOFT_DELETE_GRACE
        unverified_cutoff = now - UNVERIFIED_SOURCE_RETENTION
        # Use free plan's source retention days as baseline; check per-owner limits below.
        default_retention_days = self._entitlements.limits_for(
            UUID("00000000-0000-0000-0000-000000000000")
        ).source_retention_days
        verified_cutoff = now - timedelta(days=default_retention_days)
        upload_cutoff = now - PENDING_UPLOAD_PURGE_GRACE

        assets_purged = 0
        docs_purged = 0
        projects_purged = 0
        uploads_purged = 0
        sources_archived = 0
        users_purged = 0
        bytes_purged = 0
        orphan_blobs = 0

        # 1. Expired pending uploads
        with self._db.transaction() as conn:
            expired_uploads = self._repo.lock_expired_uploads_for_purge(
                conn, upload_cutoff
            )
            for upload_id, blob_key in expired_uploads:
                self._blobs.delete_prefix(blob_key)
                self._repo.delete_upload_row(conn, upload_id)
                uploads_purged += 1

        # 2. Soft-deleted assets > 24h
        with self._db.transaction() as conn:
            deleted_assets = self._repo.lock_soft_deleted_assets_for_purge(
                conn, soft_delete_cutoff
            )
            for asset_id, blob_key, size_bytes in deleted_assets:
                self._blobs.delete_prefix(blob_key)
                self._repo.hard_delete_asset(conn, asset_id)
                assets_purged += 1
                bytes_purged += size_bytes

        # 3. Soft-deleted documents > 24h
        with self._db.transaction() as conn:
            deleted_docs = self._repo.lock_soft_deleted_documents_for_purge(
                conn, soft_delete_cutoff
            )
            for doc_id, owner_id, size_bytes in deleted_docs:
                self._blobs.delete_prefix(document_blob_prefix(owner_id, doc_id))
                self._repo.hard_delete_document(conn, doc_id)
                docs_purged += 1
                bytes_purged += size_bytes

        # 4. Soft-deleted projects > 24h
        with self._db.transaction() as conn:
            deleted_projects = self._repo.lock_soft_deleted_projects_for_purge(
                conn, soft_delete_cutoff
            )
            for proj_id, owner_id in deleted_projects:
                asset_keys, doc_ids = self._repo.list_project_blob_keys_for_purge(
                    conn, proj_id
                )
                for a_key in asset_keys:
                    self._blobs.delete_prefix(a_key)
                for d_id in doc_ids:
                    self._blobs.delete_prefix(document_blob_prefix(owner_id, d_id))
                self._repo.hard_delete_project(conn, proj_id)
                projects_purged += 1

        # 5. Expired source originals -> status = 'archived' (LIB-07)
        with self._db.transaction() as conn:
            expired_docs = self._repo.lock_expired_source_documents(
                conn,
                verified_cutoff=verified_cutoff,
                unverified_cutoff=unverified_cutoff,
            )
            for doc_id, owner_id, size_bytes in expired_docs:
                self._blobs.delete_prefix(document_blob_prefix(owner_id, doc_id))
                self._repo.archive_document_source(conn, doc_id, now)
                sources_archived += 1
                bytes_purged += size_bytes

        # 6. Pending deletion users (LIB-08)
        with self._db.transaction() as conn:
            pending_users = self._repo.lock_pending_deletion_users(conn, now)
            for user_id in pending_users:
                self._blobs.delete_prefix(user_blob_prefix(user_id))
                self._blobs.delete_prefix(user_upload_prefix(user_id))
                self._repo.anonymize_and_delete_user(conn, user_id)
                users_purged += 1

        # 7. Daily orphan blob scan
        if include_orphan_scan:
            orphan_blobs = self.run_orphan_scan()

        stats = PurgeStats(
            projects_purged=projects_purged,
            documents_purged=docs_purged,
            assets_purged=assets_purged,
            uploads_purged=uploads_purged,
            sources_archived=sources_archived,
            users_purged=users_purged,
            orphan_blobs_deleted=orphan_blobs,
            bytes_purged=bytes_purged,
        )
        log_structured(
            self._logger,
            logging.INFO,
            "library.purge_completed",
            projects_purged=stats.projects_purged,
            documents_purged=stats.documents_purged,
            assets_purged=stats.assets_purged,
            uploads_purged=stats.uploads_purged,
            sources_archived=stats.sources_archived,
            users_purged=stats.users_purged,
            orphan_blobs_deleted=stats.orphan_blobs_deleted,
            bytes_purged=stats.bytes_purged,
        )
        return stats

    def run_orphan_scan(self) -> int:
        """Scan BlobStore prefixes (`u/`, `uploads/`) and delete blobs with no DB row."""
        with self._db.connect() as conn:
            referenced = self._repo.list_all_referenced_blob_keys(conn)

        deleted = 0
        for prefix in ("u/", "uploads/"):
            for key in self._blobs.list_prefix(prefix):
                if key not in referenced:
                    deleted += self._blobs.delete_prefix(key)
        return deleted


def _to_project_summary(row: ProjectRow) -> ProjectSummary:
    return ProjectSummary(
        id=row.id,
        name=row.name,
        document_count=row.document_count,
        asset_count=row.asset_count,
        thumbnail_url=row.thumbnail_url,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_document_summary(
    row: DocumentRow, *, retention_delta: timedelta
) -> DocumentSummary:
    expires_at = (
        row.last_accessed_at + retention_delta if row.status == "ready" else None
    )
    return DocumentSummary(
        id=row.id,
        project_id=row.project_id,
        filename_display=row.filename_display,
        source_format=row.source_format,  # type: ignore[arg-type]
        size_bytes=row.size_bytes,
        status=row.status,
        page_count=row.page_count,
        created_at=row.created_at,
        expires_at=expires_at,
    )


def _to_asset_summary(row: AssetRow) -> AssetSummary:
    return AssetSummary(
        id=row.id,
        project_id=row.project_id,
        document_id=row.document_id,
        name=row.name,
        preview_url=f"/v2/assets/{row.id}/preview",
        svg_url=f"/v2/assets/{row.id}/svg",
        strategy=row.strategy,
        size_bytes=row.size_bytes,
        sha256=row.sha256,
        created_at=row.created_at,
    )


def _to_asset_detail(row: AssetRow) -> AssetDetail:
    return AssetDetail(
        id=row.id,
        project_id=row.project_id,
        document_id=row.document_id,
        name=row.name,
        preview_url=f"/v2/assets/{row.id}/preview",
        svg_url=f"/v2/assets/{row.id}/svg",
        strategy=row.strategy,
        size_bytes=row.size_bytes,
        sha256=row.sha256,
        created_at=row.created_at,
        job_id=row.job_id,
        region_id=row.region_id,
        view_box=row.view_box,
        quality=row.quality,
    )


def _build_document_detail(
    *,
    doc_row: DocumentRow,
    document: Document,
    detections: tuple[DetectionResult, ...],
    selection: SelectionV2,
    retention_delta: timedelta,
) -> DocumentDetailView:
    archived = doc_row.status == "archived"
    pages = build_page_views(
        document_id=doc_row.id,
        document=document,
        detections=detections,
        archived=archived,
    )
    expires_at = (
        doc_row.last_accessed_at + retention_delta
        if doc_row.status == "ready"
        else None
    )
    return DocumentDetailView(
        id=doc_row.id,
        project_id=doc_row.project_id,
        filename_display=doc_row.filename_display,
        source_format=doc_row.source_format,  # type: ignore[arg-type]
        size_bytes=doc_row.size_bytes,
        sha256=doc_row.sha256,
        status=doc_row.status,
        page_count=doc_row.page_count,
        pages=pages,
        candidate_count=sum(len(page.detection.instances) for page in pages),
        selection=selection,
        created_at=doc_row.created_at,
        expires_at=expires_at,
    )
