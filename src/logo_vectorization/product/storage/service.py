"""Factory and public storage service helpers (SPEC-15 LIB-01)."""

from __future__ import annotations

from ..platform.clock import Clock, SystemClock
from ..settings import StorageSettings
from ._signing import LocalSignedPayload, LocalUrlSigner
from .fs import FsBlobStore
from .memory import MemoryBlobStore
from .models import BlobStore
from .s3 import S3BlobStore


def build_blob_store(
    settings: StorageSettings,
    *,
    clock: Clock | None = None,
    signing_secret: bytes | None = None,
) -> BlobStore:
    """Instantiate the configured BlobStore adapter from StorageSettings."""
    effective_clock = clock or SystemClock()
    if settings.backend == "memory":
        return MemoryBlobStore(clock=effective_clock, signing_secret=signing_secret)
    if settings.backend == "fs":
        if settings.fs_root is None:
            raise ValueError("STORAGE_FS_ROOT is required when STORAGE_BACKEND=fs.")
        return FsBlobStore(
            settings.fs_root,
            clock=effective_clock,
            signing_secret=signing_secret,
        )
    if settings.backend == "s3":
        if not settings.bucket:
            raise ValueError("STORAGE_BUCKET is required when STORAGE_BACKEND=s3.")
        endpoint = settings.endpoint or f"https://s3.{settings.region}.amazonaws.com"
        if not settings.access_key or not settings.secret_key:
            raise ValueError(
                "STORAGE_ACCESS_KEY and STORAGE_SECRET_KEY are required when STORAGE_BACKEND=s3."
            )
        return S3BlobStore(
            bucket=settings.bucket,
            endpoint=endpoint,
            access_key=settings.access_key,
            secret_key=settings.secret_key,
            region=settings.region,
            public_endpoint=settings.public_endpoint,
            clock=effective_clock,
        )
    raise ValueError(f"Unsupported storage backend: {settings.backend!r}")


__all__ = [
    "BlobStore",
    "FsBlobStore",
    "LocalSignedPayload",
    "LocalUrlSigner",
    "MemoryBlobStore",
    "S3BlobStore",
    "build_blob_store",
]
