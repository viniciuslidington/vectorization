"""Local filesystem BlobStore adapter for development (SPEC-15 LIB-01)."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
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


class FsBlobStore:
    """Filesystem-backed BlobStore with atomic writes and sidecar metadata."""

    def __init__(
        self,
        root: Path,
        *,
        clock: Clock | None = None,
        signing_secret: bytes | None = None,
        signed_base_url: str = "/_dev/storage",
    ) -> None:
        self._root = root.resolve()
        self._root.mkdir(parents=True, exist_ok=True)
        self._clock = clock or SystemClock()
        self._signer = LocalUrlSigner(
            clock=self._clock, secret=signing_secret, base_url=signed_base_url
        )

    @property
    def root(self) -> Path:
        return self._root

    def _blob_path(self, key: BlobKey) -> Path:
        clean_key = validate_blob_key(key)
        candidate = (self._root / clean_key).resolve()
        if not candidate.is_relative_to(self._root):
            raise ValueError(f"Blob key escapes root directory: {key!r}")
        return candidate

    def _meta_path(self, blob_path: Path) -> Path:
        return blob_path.with_name(f"{blob_path.name}.meta.json")

    def _write_atomic(self, target: Path, data: bytes) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, target)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    def put(
        self,
        key: BlobKey,
        data: bytes | BinaryIO,
        *,
        content_type: str,
        sha256: str,
    ) -> None:
        blob_path = self._blob_path(key)
        raw = read_and_verify_bytes(data, sha256)
        meta = {
            "key": key,
            "size_bytes": len(raw),
            "content_type": content_type,
            "sha256": sha256.strip().lower(),
        }
        self._write_atomic(blob_path, raw)
        self._write_atomic(
            self._meta_path(blob_path),
            json.dumps(meta, separators=(",", ":")).encode("utf-8"),
        )

    def put_raw(
        self,
        key: BlobKey,
        data: bytes,
        *,
        content_type: str = "application/octet-stream",
    ) -> None:
        """Store bytes from a presigned direct PUT (hash verified at completion)."""
        blob_path = self._blob_path(key)
        digest = hashlib.sha256(data).hexdigest()
        meta = {
            "key": key,
            "size_bytes": len(data),
            "content_type": content_type,
            "sha256": digest,
        }
        self._write_atomic(blob_path, data)
        self._write_atomic(
            self._meta_path(blob_path),
            json.dumps(meta, separators=(",", ":")).encode("utf-8"),
        )

    def get(self, key: BlobKey) -> bytes:
        blob_path = self._blob_path(key)
        try:
            return blob_path.read_bytes()
        except FileNotFoundError as exc:
            raise BlobNotFoundError(key) from exc

    def get_with_metadata(self, key: BlobKey) -> tuple[bytes, BlobMetadata]:
        blob_path = self._blob_path(key)
        data = self.get(key)
        meta_path = self._meta_path(blob_path)
        content_type = "application/octet-stream"
        sha256 = hashlib.sha256(data).hexdigest()
        if meta_path.is_file():
            parsed = json.loads(meta_path.read_text(encoding="utf-8"))
            content_type = str(parsed.get("content_type") or content_type)
            sha256 = str(parsed.get("sha256") or sha256)
        return data, BlobMetadata(
            key=key,
            size_bytes=len(data),
            content_type=content_type,
            sha256=sha256,
        )

    def open(self, key: BlobKey) -> BinaryIO:
        blob_path = self._blob_path(key)
        try:
            return blob_path.open("rb")
        except FileNotFoundError as exc:
            raise BlobNotFoundError(key) from exc

    def delete_prefix(self, prefix: str) -> int:
        keys = self.list_prefix(prefix)
        deleted = 0
        for key in keys:
            blob_path = self._blob_path(key)
            meta_path = self._meta_path(blob_path)
            if blob_path.exists():
                blob_path.unlink(missing_ok=True)
                deleted += 1
            meta_path.unlink(missing_ok=True)
            self._prune_empty_parents(blob_path.parent)
        return deleted

    def _prune_empty_parents(self, directory: Path) -> None:
        current = directory
        while current != self._root and current.is_relative_to(self._root):
            try:
                current.rmdir()
            except OSError:
                break
            current = current.parent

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
        effective_ct = content_type
        if effective_ct is None:
            meta_path = self._meta_path(self._blob_path(clean_key))
            if meta_path.is_file():
                parsed = json.loads(meta_path.read_text(encoding="utf-8"))
                effective_ct = str(parsed.get("content_type") or "") or None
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
        return self._blob_path(key).is_file()

    def list_prefix(self, prefix: str) -> tuple[BlobKey, ...]:
        clean_prefix = validate_blob_prefix(prefix)
        results: list[str] = []
        for path in self._root.rglob("*"):
            if not path.is_file() or path.name.endswith(".meta.json"):
                continue
            rel = path.relative_to(self._root).as_posix()
            if rel.startswith(clean_prefix):
                results.append(rel)
        return tuple(sorted(results))

    def ping(self) -> None:
        if not self._root.is_dir():
            raise OSError(f"Storage root directory missing: {self._root}")
        fd, probe_name = tempfile.mkstemp(dir=self._root, prefix=".readyz-")
        os.close(fd)
        os.unlink(probe_name)
