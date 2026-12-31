"""Public M01 adapter and a small store for local workflows and tests."""

from collections.abc import ItemsView, Iterable, Mapping
from pathlib import Path
from subprocess import DEVNULL, TimeoutExpired, run
from tempfile import TemporaryDirectory, TemporaryFile
from time import monotonic
from typing import Protocol

from pydantic import ValidationError

from logo_vectorization._local_worker import run_worker_subprocess, worker_command
from logo_vectorization.core import (
    ArtifactRef,
    Config,
    Document,
    ErrorCode,
    SourceInput,
    StageError,
    digest_bytes,
)

from ._common import (
    MAX_RESPONSE_JSON,
    MIME_TYPES,
    Budget,
    Request,
    Response,
    identify,
    ingestion_error,
)


class ArtifactStore(Protocol):
    def read(self, reference: ArtifactRef, *, max_bytes: int) -> bytes:
        """Read at most max_bytes or raise a typed limit error."""
        ...

    def publish(self, artifacts: Mapping[ArtifactRef, bytes]) -> None:
        """Publish verified previews as a batch."""
        ...


class MemoryArtifactStore:
    def __init__(self, *, max_resident_bytes: int | None = None) -> None:
        self._data: dict[str, bytes] = {}
        self._resident_bytes = 0
        self._max_resident_bytes = max_resident_bytes

    def items(self) -> ItemsView[str, bytes]:
        return self._data.items()

    @classmethod
    def from_items(cls, items: Iterable[tuple[str, bytes]]) -> "MemoryArtifactStore":
        store = cls()
        store._data = dict(items)
        store._resident_bytes = sum(map(len, store._data.values()))
        return store

    def add_source(self, data: bytes, *, config: Config) -> SourceInput:
        if len(data) > config.limits.max_input_bytes:
            raise ingestion_error(ErrorCode.LIMIT_EXCEEDED)
        format_ = identify(data)
        digest = digest_bytes(data)
        ref = ArtifactRef(
            key=f"source/{digest}",
            content_type=MIME_TYPES[format_],
            sha256=digest,
            size_bytes=len(data),
        )
        self.publish({ref: data})
        return SourceInput(artifact=ref, declared_format=format_)

    def add_file(self, path: Path, *, config: Config) -> SourceInput:
        try:
            with path.open("rb") as stream:
                data = stream.read(config.limits.max_input_bytes + 1)
        except OSError:
            raise ingestion_error(ErrorCode.INVALID_INPUT) from None
        return self.add_source(data, config=config)

    def read(self, reference: ArtifactRef, *, max_bytes: int) -> bytes:
        data = self._data.get(reference.key)
        if data is None:
            raise ingestion_error(ErrorCode.INVALID_INPUT)
        if len(data) > max_bytes:
            raise ingestion_error(ErrorCode.LIMIT_EXCEEDED)
        return data

    def resolve(self, reference: ArtifactRef) -> bytes:
        data = self._data.get(reference.key)
        if data is None or not reference.verifies(data):
            raise ingestion_error(ErrorCode.INVALID_INPUT)
        return data

    def publish(self, artifacts: Mapping[ArtifactRef, bytes]) -> None:
        if not all(ref.verifies(data) for ref, data in artifacts.items()):
            raise ingestion_error(ErrorCode.INTERNAL_ERROR)
        updates = {ref.key: data for ref, data in artifacts.items()}
        size = self._resident_bytes + sum(
            len(data) - len(self._data.get(key, b"")) for key, data in updates.items()
        )
        if self._max_resident_bytes is not None and size > self._max_resident_bytes:
            raise ingestion_error(ErrorCode.LIMIT_EXCEEDED)
        self._data.update(updates)
        self._resident_bytes = size

    def fork(self, *, max_resident_bytes: int) -> "MemoryArtifactStore":
        """Give a processor its own artifact index over immutable input bytes."""
        if self._resident_bytes > max_resident_bytes:
            raise ingestion_error(ErrorCode.LIMIT_EXCEEDED)
        child = MemoryArtifactStore(max_resident_bytes=max_resident_bytes)
        child._data = self._data.copy()
        child._resident_bytes = self._resident_bytes
        return child


class IngestionParser:
    def __init__(self, store: ArtifactStore) -> None:
        self._store = store

    def parse_document(self, source: SourceInput, config: Config) -> Document:
        deadline = monotonic() + config.limits.max_document_seconds
        limit = config.limits.max_input_bytes
        if (
            source.artifact.size_bytes is not None
            and source.artifact.size_bytes > limit
        ):
            raise ingestion_error(ErrorCode.LIMIT_EXCEEDED)
        try:
            data = self._store.read(source.artifact, max_bytes=limit)
        except (OSError, KeyError):
            raise ingestion_error(ErrorCode.INVALID_INPUT) from None
        if len(data) > limit:
            raise ingestion_error(ErrorCode.LIMIT_EXCEEDED)
        if not source.artifact.verifies(data):
            raise ingestion_error(ErrorCode.INVALID_INPUT)
        format_ = identify(data)
        if (
            source.declared_format is not None
            and source.declared_format != format_
            or source.artifact.content_type
            not in {MIME_TYPES[format_], "application/octet-stream"}
        ):
            raise ingestion_error(ErrorCode.INVALID_INPUT)

        request = (
            Request(source=source, config=config).model_dump_json().encode() + b"\n"
        )
        try:
            with (
                TemporaryDirectory(prefix="logo-ingestion-") as directory,
                TemporaryFile() as output,
            ):
                result = run_worker_subprocess(
                    worker_command("logo_vectorization.ingestion._worker"),
                    input=request + data,
                    stdout=output,
                    stderr=DEVNULL,
                    cwd=directory,
                    env={},
                    timeout=max(0, deadline - monotonic()),
                    fallback_run=run,
                )
                if result.returncode != 0:
                    raise ingestion_error(ErrorCode.INTERNAL_ERROR)
                output.seek(0)
                response = Response.model_validate_json(
                    output.readline(MAX_RESPONSE_JSON + 1)
                )
                if response.issue is not None:
                    raise StageError(response.issue)
                document = response.document
                if (
                    document is None
                    or document.source_ref != source.artifact
                    or document.source_format != format_
                ):
                    raise ingestion_error(ErrorCode.INTERNAL_ERROR)
                artifacts = {}
                remaining = Budget(config).decompressed_bytes
                for page in document.pages:
                    if page.preview is None:
                        continue
                    ref = page.preview.artifact
                    size = ref.size_bytes
                    if size is None or size > remaining:
                        raise ingestion_error(ErrorCode.INTERNAL_ERROR)
                    content = output.read(size)
                    if not ref.verifies(content):
                        raise ingestion_error(ErrorCode.INTERNAL_ERROR)
                    artifacts[ref] = content
                    remaining -= size
                if output.read(1):
                    raise ingestion_error(ErrorCode.INTERNAL_ERROR)
                self._store.publish(artifacts)
                return document
        except TimeoutExpired:
            raise ingestion_error(ErrorCode.TIMEOUT) from None
        except (OSError, ValidationError):
            raise ingestion_error(ErrorCode.INTERNAL_ERROR) from None
