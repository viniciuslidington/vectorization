"""In-memory BlobStore adapter for fast isolated tests (SPEC-15 LIB-01)."""

from __future__ import annotations

import hashlib
import io
import threading
from typing import BinaryIO

from ..platform.clock import Clock, SystemClock
from ._signing import LocalSignedPayload, LocalUrlSigner
from .models import (
    DEFAULT_SIGNED_PUT_TTL_SECONDS,
    MAX_SIGNED_GET_TTL_SECONDS,
    BlobKey,
    BlobMetadata,
    BlobNotFoundError,
    Disposition,
    PresignedUpload,
    read_and_verify_bytes,
    validate_blob_key,
    validate_blob_prefix,
    validate_get_ttl,
    validate_put_ttl,
)


class MemoryBlobStore:
    """Thread-safe in-memory object store implementing BlobStore."""

    def __init__(
        self,
        *,
        clock: Clock | None = None,
        signing_secret: bytes | None = None,
        signed_base_url: str = "/_dev/storage",
    ) -> None:
        self._clock = clock or SystemClock()
        self._signer = LocalUrlSigner(
            clock=self._clock, secret=signing_secret, base_url=signed_base_url
        )
        self._lock = threading.Lock()
        self._objects: dict[BlobKey, tuple[bytes, BlobMetadata]] = {}

    def put(
        self,
        key: BlobKey,
        data: bytes | BinaryIO,
        *,
        content_type: str,
        sha256: str,
    ) -> None:
        clean_key = validate_blob_key(key)
        raw = read_and_verify_bytes(data, sha256)
        meta = BlobMetadata(
            key=clean_key,
            size_bytes=len(raw),
            content_type=content_type,
            sha256=sha256.strip().lower(),
        )
        with self._lock:
            self._objects[clean_key] = (raw, meta)

    def put_raw(
        self,
        key: BlobKey,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
    ) -> None:
        """Store bytes from a presigned direct PUT (hash verified at completion)."""
        clean_key = validate_blob_key(key)
        digest = hashlib.sha256(data).hexdigest()
        meta = BlobMetadata(
            key=clean_key,
            size_bytes=len(data),
            content_type=content_type,
            sha256=digest,
        )
        with self._lock:
            self._objects[clean_key] = (data, meta)

    def get(self, key: BlobKey) -> bytes:
        clean_key = validate_blob_key(key)
        with self._lock:
            entry = self._objects.get(clean_key)
        if entry is None:
            raise BlobNotFoundError(clean_key)
        return entry[0]

    def get_with_metadata(self, key: BlobKey) -> tuple[bytes, BlobMetadata]:
        clean_key = validate_blob_key(key)
        with self._lock:
            entry = self._objects.get(clean_key)
        if entry is None:
            raise BlobNotFoundError(clean_key)
        return entry

    def open(self, key: BlobKey) -> BinaryIO:
        return io.BytesIO(self.get(key))

    def delete_prefix(self, prefix: str) -> int:
        clean_prefix = validate_blob_prefix(prefix)
        with self._lock:
            matching = [k for k in self._objects if k.startswith(clean_prefix)]
            for k in matching:
                del self._objects[k]
        return len(matching)

    def signed_url(
        self,
        key: BlobKey,
        *,
        ttl_s: int = MAX_SIGNED_GET_TTL_SECONDS,
        filename: str | None = None,
        disposition: Disposition = "inline",
        content_type: str | None = None,
    ) -> str:
        clean_key = validate_blob_key(key)
        validate_get_ttl(ttl_s)
        with self._lock:
            entry = self._objects.get(clean_key)
        effective_ct = content_type or (entry[1].content_type if entry else None)
        return self._signer.sign_get(
            clean_key,
            ttl_s=ttl_s,
            filename=filename,
            disposition=disposition,
            content_type=effective_ct,
        )

    def signed_put_url(
        self,
        key: BlobKey,
        *,
        ttl_s: int = DEFAULT_SIGNED_PUT_TTL_SECONDS,
        content_length: int,
        content_type: str = "application/octet-stream",
    ) -> PresignedUpload:
        clean_key = validate_blob_key(key)
        validate_put_ttl(ttl_s)
        if content_length < 1:
            raise ValueError("content_length must be positive.")
        url, expires_at = self._signer.sign_put(
            clean_key,
            ttl_s=ttl_s,
            content_length=content_length,
            content_type=content_type,
        )
        return PresignedUpload(
            url=url,
            headers={
                "Content-Length": str(content_length),
                "Content-Type": content_type,
            },
            expires_at=expires_at,
        )

    def verify_signed_token(self, token: str) -> LocalSignedPayload:
        return self._signer.verify_token(token)

    def exists(self, key: BlobKey) -> bool:
        clean_key = validate_blob_key(key)
        with self._lock:
            return clean_key in self._objects

    def list_prefix(self, prefix: str) -> tuple[BlobKey, ...]:
        clean_prefix = validate_blob_prefix(prefix)
        with self._lock:
            return tuple(sorted(k for k in self._objects if k.startswith(clean_prefix)))

    def ping(self) -> None:
        return None
