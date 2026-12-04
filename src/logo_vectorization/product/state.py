"""In-memory storage adapter for workspaces and documents."""

from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from functools import partial
from secrets import token_urlsafe
from threading import RLock
from time import monotonic
from uuid import UUID, uuid4

from ..core import digest_bytes
from .application.document_state import Inspected as Inspected
from .application.document_state import StoredDocument as StoredDocument
from .application.errors import ApiError as ApiError
from .application.errors import _missing as _missing
from .application.errors import _unauthorized as _unauthorized
from .contracts import DocumentView, Selection, SelectionWrite, WorkspaceAccess


@dataclass
class Workspace:
    id: UUID
    expires: float
    documents: dict[UUID, StoredDocument] = field(default_factory=dict)
    pending_uploads: int = 0


class Registry:
    def __init__(
        self,
        *,
        ttl_seconds: int = 3600,
        clock: Callable[[], float] = monotonic,
        max_workspaces: int = 32,
        max_documents: int = 6,
        max_per_workspace: int = 3,
    ) -> None:
        if min(ttl_seconds, max_workspaces, max_documents, max_per_workspace) < 1:
            raise ValueError("workspace limits must be positive")
        self.ttl_seconds = ttl_seconds
        self._clock = clock
        self._max_workspaces = max_workspaces
        self._max_documents = max_documents
        self._max_per_workspace = max_per_workspace
        self._workspaces: dict[str, Workspace] = {}
        self._pending_uploads = 0
        self._lock = RLock()

    def _expire(self) -> None:
        now = self._clock()
        for key in tuple(self._workspaces):
            if self._workspaces[key].expires <= now:
                self._workspaces.pop(key).documents.clear()

    def purge_expired(self) -> None:
        with self._lock:
            self._expire()

    def _lookup(self, key: str) -> Workspace:
        self._expire()
        workspace = self._workspaces.get(key)
        if workspace is None:
            raise _unauthorized()
        return workspace

    def create(self) -> WorkspaceAccess:
        with self._lock:
            self._expire()
            if len(self._workspaces) >= self._max_workspaces:
                raise ApiError(429, "CAPACITY", "Workspace capacity reached.")
            token = token_urlsafe(32)
            key = digest_bytes(token.encode("ascii"))
            workspace = Workspace(uuid4(), self._clock() + self.ttl_seconds)
            self._workspaces[key] = workspace
            return WorkspaceAccess(
                workspace_id=workspace.id, token=token, expires_in=self.ttl_seconds
            )

    def authenticate(self, token: str) -> str:
        if len(token) != 43 or not token.isascii():
            raise _unauthorized()
        key = digest_bytes(token.encode("ascii"))
        with self._lock:
            self._lookup(key)
        return key

    def revoke(self, key: str) -> None:
        with self._lock:
            self._lookup(key)
            self._workspaces.pop(key).documents.clear()

    @contextmanager
    def upload_slot(self, key: str) -> Iterator[None]:
        with self._lock:
            workspace = self._lookup(key)
            stored = sum(len(item.documents) for item in self._workspaces.values())
            if (
                self._pending_uploads >= 2
                or stored + self._pending_uploads >= self._max_documents
                or len(workspace.documents) + workspace.pending_uploads
                >= self._max_per_workspace
            ):
                raise ApiError(429, "CAPACITY", "Document or upload capacity reached.")
            workspace.pending_uploads += 1
            self._pending_uploads += 1
        try:
            yield
        finally:
            with self._lock:
                workspace.pending_uploads -= 1
                self._pending_uploads -= 1

    @asynccontextmanager
    async def open_upload(
        self, key: str
    ) -> AsyncIterator[Callable[[Inspected], DocumentView]]:
        with self.upload_slot(key):
            yield partial(self.add, key)

    def add(self, key: str, inspected: Inspected) -> DocumentView:
        with self._lock:
            workspace = self._lookup(key)
            stored = StoredDocument.create(inspected)
            view = stored.view()
            workspace.documents[stored.id] = stored
            return view

    def _document(self, key: str, identifier: UUID) -> StoredDocument:
        stored = self._lookup(key).documents.get(identifier)
        if stored is None:
            raise _missing()
        return stored

    def document(self, key: str, identifier: UUID) -> DocumentView:
        with self._lock:
            return self._document(key, identifier).view()

    def delete(self, key: str, identifier: UUID) -> None:
        with self._lock:
            self._document(key, identifier)
            del self._lookup(key).documents[identifier]

    def preview(self, key: str, identifier: UUID, index: int) -> bytes:
        with self._lock:
            inspected = self._document(key, identifier).inspected
            if not 0 <= index < len(inspected.document.pages):
                raise _missing()
            ref = inspected.document.pages[index].preview
            if ref is None:
                raise _missing()
            return inspected.store.resolve(ref.artifact)

    def edit(self, key: str, identifier: UUID, request: SelectionWrite) -> Selection:
        with self._lock:
            document = self._document(key, identifier)
            return document.edit(self._lookup(key).id, request)

    def capture(
        self, key: str, identifier: UUID, revision: int
    ) -> tuple[Inspected, Selection]:
        with self._lock:
            document = self._document(key, identifier)
            if document.selection.revision != revision:
                raise ApiError(
                    409, "REVISION_CONFLICT", "The selection revision has changed."
                )
            return document.inspected, document.selection

    def owns_document(self, key: str, identifier: UUID) -> bool:
        with self._lock:
            self._expire()
            owner = self._workspaces.get(key)
            return owner is not None and identifier in owner.documents
