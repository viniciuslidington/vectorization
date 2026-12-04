"""Shared, expiring state for the hosted FastAPI deployment."""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from functools import partial
from secrets import token_urlsafe
from uuid import UUID, uuid4

import psycopg
from anyio.to_thread import run_sync
from pydantic import TypeAdapter

from ...core import DetectionResult, Document, digest_bytes
from ...ingestion import MemoryArtifactStore
from ..application.document_state import Inspected, StoredDocument
from ..application.errors import ApiError, _missing, _unauthorized
from ..contracts import DocumentView, Selection, SelectionWrite, WorkspaceAccess
from .connection import Database

CHUNK_BYTES = 4 * 1024**2
_DETECTIONS = TypeAdapter(tuple[DetectionResult, ...])


def lock_admission(db: psycopg.Connection) -> None:
    # Serialize capacity checks and insertion across API replicas.
    db.execute("SELECT pg_advisory_xact_lock(438190, 1)")
    db.execute("DELETE FROM vec_workspace WHERE expires <= now()")
    db.execute("DELETE FROM vec_upload WHERE expires <= now()")


def workspace_owner(db: psycopg.Connection, key: str) -> UUID:
    row = db.execute(
        "SELECT id FROM vec_workspace WHERE token=%s AND expires > clock_timestamp()",
        (key,),
    ).fetchone()
    if row is None:
        raise _unauthorized()
    return UUID(str(row[0]))


class DbRegistry:
    ttl_seconds = 3600

    def __init__(self, database: Database) -> None:
        self.database = database

    def purge_expired(self) -> None:
        with self.database.connect() as db:
            db.execute("DELETE FROM vec_workspace WHERE expires <= now()")
            db.execute("DELETE FROM vec_upload WHERE expires <= now()")
            db.execute("DELETE FROM vec_session WHERE expires <= now()")

    def create(self) -> WorkspaceAccess:
        token = token_urlsafe(32)
        identifier = uuid4()
        with self.database.connect() as db:
            lock_admission(db)
            full = db.execute(
                "SELECT 1 FROM vec_workspace OFFSET 31 LIMIT 1"
            ).fetchone()
            if full:
                raise ApiError(429, "CAPACITY", "Workspace capacity reached.")
            db.execute(
                "INSERT INTO vec_workspace VALUES (%s, %s, now() + make_interval(secs => %s))",
                (digest_bytes(token.encode()), identifier, self.ttl_seconds),
            )
        return WorkspaceAccess(
            workspace_id=identifier, token=token, expires_in=self.ttl_seconds
        )

    def authenticate(self, token: str) -> str:
        if len(token) != 43 or not token.isascii():
            raise _unauthorized()
        key = digest_bytes(token.encode())
        with self.database.connect() as db:
            workspace_owner(db, key)
        return key

    def revoke(self, key: str) -> None:
        with self.database.connect() as db:
            db.execute("DELETE FROM vec_workspace WHERE token=%s", (key,))

    def reserve_upload(self, key: str) -> UUID:
        identifier = uuid4()
        with self.database.connect() as db:
            lock_admission(db)
            workspace_owner(db, key)
            counts = db.execute(
                """
                SELECT (SELECT count(*) FROM vec_upload),
                    count(*), count(*) FILTER (WHERE owner=%s)
                FROM (SELECT owner FROM vec_document UNION ALL SELECT owner FROM vec_upload) slots
            """,
                (key,),
            ).fetchone()
            assert counts is not None
            if counts[0] >= 2 or counts[1] >= 6 or counts[2] >= 3:
                raise ApiError(429, "CAPACITY", "Document or upload capacity reached.")
            db.execute(
                "INSERT INTO vec_upload VALUES (%s,%s,now() + interval '15 minutes')",
                (identifier, key),
            )
        return identifier

    def discard_upload(self, key: str, identifier: UUID) -> None:
        with self.database.connect() as db:
            db.execute(
                "DELETE FROM vec_upload WHERE id=%s AND owner=%s", (identifier, key)
            )

    @asynccontextmanager
    async def open_upload(
        self, key: str
    ) -> AsyncIterator[Callable[[Inspected], DocumentView]]:
        slot = await run_sync(self.reserve_upload, key)
        try:
            yield partial(self.add, key, upload_id=slot)
        finally:
            await run_sync(self.discard_upload, key, slot)

    def add(self, key: str, inspected: Inspected, *, upload_id: UUID) -> DocumentView:
        with self.database.connect() as db:
            return self._publish(db, key, upload_id, inspected)

    def _publish(
        self, db: psycopg.Connection, key: str, identifier: UUID, inspected: Inspected
    ) -> DocumentView:
        workspace_owner(db, key)
        if not db.execute(
            "DELETE FROM vec_upload WHERE id=%s AND owner=%s AND expires > clock_timestamp() RETURNING id",
            (identifier, key),
        ).fetchone():
            raise _missing()
        stored = StoredDocument.create(inspected, identifier)
        db.execute(
            "INSERT INTO vec_document VALUES (%s,%s,%s,%s,%s)",
            (
                stored.id,
                key,
                inspected.document.model_dump_json(),
                _DETECTIONS.dump_json(inspected.detections).decode(),
                stored.selection.model_dump_json(),
            ),
        )
        with db.cursor() as cur:
            cur.executemany(
                "INSERT INTO vec_artifact VALUES (%s,%s,%s)",
                (
                    (stored.id, name, content)
                    for name, content in inspected.store.items()
                ),
            )
        return stored.view()

    def load_document(
        self,
        db: psycopg.Connection,
        key: str,
        identifier: UUID,
        *,
        lock: bool = False,
        artifacts: bool = False,
    ) -> StoredDocument:
        workspace_owner(db, key)
        row = db.execute(
            "SELECT document,detections,selection FROM vec_document WHERE id=%s AND owner=%s FOR UPDATE"
            if lock
            else "SELECT document,detections,selection FROM vec_document WHERE id=%s AND owner=%s",
            (identifier, key),
        ).fetchone()
        if row is None:
            raise _missing()
        store = MemoryArtifactStore.from_items(
            db.execute(
                "SELECT name,content FROM vec_artifact WHERE document_id=%s",
                (identifier,),
            )
            if artifacts
            else ()
        )
        inspected = Inspected(
            Document.model_validate_json(row[0]),
            _DETECTIONS.validate_json(row[1]),
            store,
        )
        return StoredDocument(
            identifier, inspected, Selection.model_validate_json(row[2])
        )

    def document(self, key: str, identifier: UUID) -> DocumentView:
        with self.database.connect() as db:
            return self.load_document(db, key, identifier).view()

    def edit(self, key: str, identifier: UUID, request: SelectionWrite) -> Selection:
        with self.database.connect() as db:
            stored = self.load_document(db, key, identifier, lock=True)
            selection = stored.edit(workspace_owner(db, key), request)
            db.execute(
                "UPDATE vec_document SET selection=%s WHERE id=%s",
                (selection.model_dump_json(), identifier),
            )
            return selection

    def preview(self, key: str, identifier: UUID, index: int) -> bytes:
        with self.database.connect() as db:
            pages = self.load_document(db, key, identifier).inspected.document.pages
            preview = pages[index].preview if 0 <= index < len(pages) else None
            if preview is None:
                raise _missing()
            row = db.execute(
                "SELECT content FROM vec_artifact WHERE document_id=%s AND name=%s",
                (identifier, preview.artifact.key),
            ).fetchone()
            if not row or not preview.artifact.verifies(row[0]):
                raise _missing()
            return bytes(row[0])

    def delete(self, key: str, identifier: UUID) -> None:
        with self.database.connect() as db:
            if not db.execute(
                "DELETE FROM vec_document WHERE id=%s AND owner=%s RETURNING id",
                (identifier, key),
            ).fetchone():
                raise _missing()

    def put_chunk(
        self, key: str, identifier: UUID, index: int, data: bytes, limit: int
    ) -> None:
        with self.database.connect() as db:
            if not db.execute(
                "SELECT id FROM vec_upload WHERE id=%s AND owner=%s AND expires > now() FOR UPDATE",
                (identifier, key),
            ).fetchone():
                raise _missing()
            max_size = min(CHUNK_BYTES, limit - index * CHUNK_BYTES)
            if index < 0 or not 0 < len(data) <= max_size:
                raise ApiError(413, "LIMIT_EXCEEDED", "Upload exceeds its byte budget.")
            existing = db.execute(
                "SELECT content FROM vec_chunk WHERE upload_id=%s AND part=%s",
                (identifier, index),
            ).fetchone()
            if existing:
                if existing[0] != data:
                    raise ApiError(
                        409, "INVALID_REQUEST", "Part already contains different bytes."
                    )
                return
            db.execute(
                "INSERT INTO vec_chunk VALUES (%s,%s,%s)", (identifier, index, data)
            )

    def complete_upload(
        self,
        key: str,
        identifier: UUID,
        parts: int,
        inspect: Callable[[bytes], Inspected],
    ) -> DocumentView:
        with self.database.connect() as db:
            if not db.execute(
                "SELECT id FROM vec_upload WHERE id=%s AND owner=%s AND expires > now() FOR UPDATE",
                (identifier, key),
            ).fetchone():
                # A retry after a committed response resolves to the same document.
                return self.load_document(db, key, identifier).view()
            chunks = db.execute(
                "SELECT part,content FROM vec_chunk WHERE upload_id=%s ORDER BY part",
                (identifier,),
            ).fetchall()
            if len(chunks) != parts or any(
                n != index or (n + 1 < parts and len(data) != CHUNK_BYTES)
                for index, (n, data) in enumerate(chunks)
            ):
                raise ApiError(
                    422, "INVALID_REQUEST", "Upload has missing or incomplete parts."
                )
            inspected = inspect(b"".join(data for _, data in chunks))
            return self._publish(db, key, identifier, inspected)
