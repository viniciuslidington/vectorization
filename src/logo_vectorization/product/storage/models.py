"""BlobStore port, server-generated key helpers, and storage domain types (LIB-01)."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime
from typing import BinaryIO, Literal, Protocol
from uuid import UUID

type BlobKey = str
type Disposition = Literal["inline", "attachment"]

MAX_SIGNED_GET_TTL_SECONDS = 60
DEFAULT_SIGNED_PUT_TTL_SECONDS = 600
MAX_SIGNED_PUT_TTL_SECONDS = 3600

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_SAFE_ARTIFACT_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_FILENAME_CLEAN_RE = re.compile(r"[^A-Za-z0-9._ -]+")


class BlobNotFoundError(FileNotFoundError):
    """Raised when a requested blob key does not exist in storage."""


class BlobIntegrityError(ValueError):
    """Raised when blob bytes do not match their expected SHA-256 digest."""


@dataclass(frozen=True)
class PresignedUpload:
    """Presigned direct-to-storage PUT upload instructions."""

    url: str
    headers: dict[str, str]
    expires_at: datetime


@dataclass(frozen=True)
class BlobMetadata:
    """Metadata stored alongside or retrieved for an object."""

    key: BlobKey
    size_bytes: int
    content_type: str
    sha256: str


class BlobStore(Protocol):
    """Abstract object storage port for documents, previews, artifacts, and SVG assets."""

    def put(
        self,
        key: BlobKey,
        data: bytes | BinaryIO,
        *,
        content_type: str,
        sha256: str,
    ) -> None:
        """Write an entire object after verifying its SHA-256 digest."""
        ...

    def get(self, key: BlobKey) -> bytes:
        """Read an entire object into memory."""
        ...

    def open(self, key: BlobKey) -> BinaryIO:
        """Open a binary stream for reading the object."""
        ...

    def delete_prefix(self, prefix: str) -> int:
        """Delete all objects matching `prefix` and return the count deleted."""
        ...

    def signed_url(
        self,
        key: BlobKey,
        *,
        ttl_s: int = MAX_SIGNED_GET_TTL_SECONDS,
        filename: str | None = None,
        disposition: Disposition = "inline",
        content_type: str | None = None,
    ) -> str:
        """Issue a short-lived signed GET URL (TTL <= 60s) for one object."""
        ...

    def signed_put_url(
        self,
        key: BlobKey,
        *,
        ttl_s: int = DEFAULT_SIGNED_PUT_TTL_SECONDS,
        content_length: int,
        content_type: str = "application/octet-stream",
    ) -> PresignedUpload:
        """Issue a presigned PUT URL enforcing a fixed Content-Length."""
        ...

    def exists(self, key: BlobKey) -> bool:
        """Return True if the object exists in storage."""
        ...

    def list_prefix(self, prefix: str) -> tuple[BlobKey, ...]:
        """List all object keys starting with `prefix`."""
        ...

    def ping(self) -> None:
        """Verify storage backend connectivity/readiness."""
        ...


def validate_blob_key(key: str) -> BlobKey:
    """Validate that a blob key is relative, normalized, and free of path traversal."""
    if not key or "\x00" in key or "\\" in key:
        raise ValueError(f"Invalid blob key: {key!r}")
    if key.startswith("/") or key.endswith("/"):
        raise ValueError(f"Invalid blob key boundaries: {key!r}")
    parts = key.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError(f"Invalid blob key segment: {key!r}")
    return key


def validate_blob_prefix(prefix: str) -> str:
    """Validate that a blob prefix is safe and non-empty."""
    if not prefix or "\x00" in prefix or "\\" in prefix or prefix.startswith("/"):
        raise ValueError(f"Invalid blob prefix: {prefix!r}")
    parts = [part for part in prefix.split("/") if part != ""]
    if not parts or any(part in {".", ".."} for part in parts):
        raise ValueError(f"Invalid blob prefix segment: {prefix!r}")
    return prefix


def read_and_verify_bytes(data: bytes | BinaryIO, expected_sha256: str) -> bytes:
    """Read `data` into bytes and verify its SHA-256 matches `expected_sha256`."""
    normalized_expected = expected_sha256.strip().lower()
    if _SHA256_RE.fullmatch(normalized_expected) is None:
        raise BlobIntegrityError("Invalid SHA-256 digest format.")
    if isinstance(data, (bytes, bytearray, memoryview)):
        raw = bytes(data)
    else:
        raw = data.read()
    actual = hashlib.sha256(raw).hexdigest()
    if actual != normalized_expected:
        raise BlobIntegrityError(
            f"SHA-256 mismatch: expected {normalized_expected}, got {actual}."
        )
    return raw


def validate_get_ttl(ttl_s: int) -> int:
    """Enforce LIB-01 short-lived signed GET TTL (1..60 seconds)."""
    if ttl_s < 1 or ttl_s > MAX_SIGNED_GET_TTL_SECONDS:
        raise ValueError(
            f"Signed GET URL TTL must be between 1 and {MAX_SIGNED_GET_TTL_SECONDS} seconds."
        )
    return ttl_s


def validate_put_ttl(ttl_s: int) -> int:
    """Enforce presigned PUT TTL bounds."""
    if ttl_s < 1 or ttl_s > MAX_SIGNED_PUT_TTL_SECONDS:
        raise ValueError(
            f"Signed PUT URL TTL must be between 1 and {MAX_SIGNED_PUT_TTL_SECONDS} seconds."
        )
    return ttl_s


def sanitize_download_filename(
    filename: str | None, *, default: str = "arquivo"
) -> str:
    """Sanitize a user-facing filename for Content-Disposition headers."""
    if not filename:
        return default
    base = filename.replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = _FILENAME_CLEAN_RE.sub("-", base).strip(" .-")
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return default
    return cleaned[:120]


def format_content_disposition(disposition: Disposition, filename: str | None) -> str:
    """Build a safe Content-Disposition header value."""
    if disposition == "inline" and filename is None:
        return "inline"
    safe = sanitize_download_filename(filename, default="arquivo")
    if disposition == "inline":
        return f'inline; filename="{safe}"'
    return f'attachment; filename="{safe}"'


def document_source_key(user_id: UUID, document_id: UUID) -> BlobKey:
    """Return the server-generated blob key for a document's original source."""
    return f"u/{user_id}/d/{document_id}/source"


def document_preview_key(user_id: UUID, document_id: UUID, page: int) -> BlobKey:
    """Return the server-generated blob key for a document page preview."""
    if page < 0:
        raise ValueError("Page index must be non-negative.")
    return f"u/{user_id}/d/{document_id}/preview/{page}.png"


def document_artifact_key(user_id: UUID, document_id: UUID, name: str) -> BlobKey:
    """Return the server-generated blob key for an internal inspection artifact."""
    if _SAFE_ARTIFACT_NAME_RE.fullmatch(name) is None or name in {".", ".."}:
        safe_name = hashlib.sha256(name.encode("utf-8")).hexdigest()[:32]
    else:
        safe_name = name
    return f"u/{user_id}/d/{document_id}/artifact/{safe_name}"


def asset_svg_key(user_id: UUID, asset_id: UUID) -> BlobKey:
    """Return the server-generated blob key for an approved SVG asset."""
    return f"u/{user_id}/a/{asset_id}.svg"


def export_blob_key(user_id: UUID, export_key: str) -> BlobKey:
    """Return the server-generated blob key for a generated export artifact."""
    if _SAFE_ARTIFACT_NAME_RE.fullmatch(export_key) is None or export_key in {
        ".",
        "..",
    }:
        safe_key = hashlib.sha256(export_key.encode("utf-8")).hexdigest()[:32]
    else:
        safe_key = export_key
    return f"u/{user_id}/x/{safe_key}"


def upload_blob_key(user_id: UUID, upload_id: UUID) -> BlobKey:
    """Return the server-generated blob key for a pending direct upload."""
    return f"uploads/{user_id}/{upload_id}"


def user_blob_prefix(user_id: UUID) -> str:
    """Return the root blob prefix for a user's persistent assets and documents."""
    return f"u/{user_id}/"


def user_upload_prefix(user_id: UUID) -> str:
    """Return the root blob prefix for a user's pending direct uploads."""
    return f"uploads/{user_id}/"


def document_blob_prefix(user_id: UUID, document_id: UUID) -> str:
    """Return the root blob prefix for all blobs of one document."""
    return f"u/{user_id}/d/{document_id}/"
