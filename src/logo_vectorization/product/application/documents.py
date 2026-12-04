"""Coordinate document admission, inspection and publication."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

from anyio.to_thread import run_sync

from ..contracts import DocumentView
from .ports import ChunkStore, DocumentStore, InspectDocument


@dataclass(frozen=True)
class UploadDocument:
    store: DocumentStore
    inspect: InspectDocument

    async def __call__(
        self, key: str, read_photo: Callable[[], Awaitable[bytes]]
    ) -> DocumentView:
        async with self.store.open_upload(key) as save:
            data = await read_photo()
            inspected = await run_sync(self.inspect, data)
            return await run_sync(save, inspected)

    def complete(
        self, chunks: ChunkStore, key: str, identifier: UUID, parts: int
    ) -> DocumentView:
        return chunks.complete_upload(key, identifier, parts, self.inspect)
