"""Tests for BlobStore adapters (Memory, Fs, S3/Silo), settings, and /readyz storage check."""

from __future__ import annotations

import hashlib
import os
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from logo_vectorization.product.api import create_app
from logo_vectorization.product.migrations import upgrade
from logo_vectorization.product.platform.clock import FrozenClock
from logo_vectorization.product.settings import ProductSettings
from logo_vectorization.product.storage import (
    BlobIntegrityError,
    BlobNotFoundError,
    FsBlobStore,
    MemoryBlobStore,
    S3BlobStore,
    asset_svg_key,
    build_blob_store,
    document_artifact_key,
    document_preview_key,
    document_source_key,
    export_blob_key,
    upload_blob_key,
    validate_blob_key,
)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_server_generated_keys_never_include_filenames_and_reject_traversal() -> None:
    uid = uuid4()
    did = uuid4()
    aid = uuid4()
    upid = uuid4()

    assert document_source_key(uid, did) == f"u/{uid}/d/{did}/source"
    assert document_preview_key(uid, did, 0) == f"u/{uid}/d/{did}/preview/0.png"
    assert document_artifact_key(uid, did, "inventory.json") == (
        f"u/{uid}/d/{did}/artifact/inventory.json"
    )
    assert document_artifact_key(uid, did, "../../etc/passwd") != (
        f"u/{uid}/d/{did}/artifact/../../etc/passwd"
    )
    assert asset_svg_key(uid, aid) == f"u/{uid}/a/{aid}.svg"
    assert export_blob_key(uid, "exp-1.zip") == f"u/{uid}/x/exp-1.zip"
    assert upload_blob_key(uid, upid) == f"uploads/{uid}/{upid}"

    for bad in (
        "",
        "/leading",
        "trailing/",
        "../escape",
        "a/../../b",
        "a\\b",
        "x\x00y",
    ):
        with pytest.raises(ValueError):
            validate_blob_key(bad)


@pytest.mark.parametrize("backend", ["memory", "fs"])
def test_memory_and_fs_blob_stores_contract(backend: str, tmp_path: Path) -> None:
    clock = FrozenClock()
    store: MemoryBlobStore | FsBlobStore
    if backend == "memory":
        store = MemoryBlobStore(clock=clock, signing_secret=b"s" * 32)
    else:
        store = FsBlobStore(tmp_path / "blobs", clock=clock, signing_secret=b"s" * 32)

    uid = uuid4()
    did = uuid4()
    src_key = document_source_key(uid, did)
    prev_key = document_preview_key(uid, did, 0)
    payload = b"%PDF-1.4\nhello"
    digest = _sha256(payload)

    # Rejects mismatched SHA-256 without storing
    with pytest.raises(BlobIntegrityError):
        store.put(src_key, payload, content_type="application/pdf", sha256="0" * 64)
    assert not store.exists(src_key)

    # Accepts matching bytes and BinaryIO
    store.put(src_key, BytesIO(payload), content_type="application/pdf", sha256=digest)
    assert store.exists(src_key)
    assert store.get(src_key) == payload
    with store.open(src_key) as stream:
        assert stream.read() == payload

    prev_bytes = b"\x89PNG\r\n\x1a\npreview"
    store.put(
        prev_key,
        prev_bytes,
        content_type="image/png",
        sha256=_sha256(prev_bytes),
    )

    assert store.list_prefix(f"u/{uid}/d/{did}/") == tuple(sorted([prev_key, src_key]))

    # Signed GET URL enforces TTL <= 60s and expires after TTL
    with pytest.raises(ValueError):
        store.signed_url(src_key, ttl_s=61)

    signed = store.signed_url(
        src_key, ttl_s=60, filename='my "bad"/logo.pdf', disposition="attachment"
    )
    token = parse_qs(urlsplit(signed).query)["token"][0]
    verified = store.verify_signed_token(token)
    assert verified.key == src_key
    assert verified.disposition == "attachment"

    clock.advance(61)
    with pytest.raises(ValueError, match="expired"):
        store.verify_signed_token(token)

    # Presigned PUT encodes fixed Content-Length
    presigned = store.signed_put_url(
        upload_blob_key(uid, uuid4()),
        ttl_s=600,
        content_length=1234,
    )
    assert presigned.headers["Content-Length"] == "1234"

    # delete_prefix removes all matching blobs
    deleted = store.delete_prefix(f"u/{uid}/d/{did}/")
    assert deleted == 2
    assert not store.exists(src_key)
    with pytest.raises(BlobNotFoundError):
        store.get(src_key)
    store.ping()


def test_fs_blob_store_rejects_traversal(tmp_path: Path) -> None:
    store = FsBlobStore(tmp_path / "fs-root")
    with pytest.raises(ValueError):
        store.put("../outside", b"x", content_type="text/plain", sha256=_sha256(b"x"))


def test_settings_build_blob_store_and_readyz_failure(
    test_database_url: str, tmp_path: Path
) -> None:
    # Settings parses s3 and fs storage config
    fs_settings = ProductSettings(
        ENV="dev",
        STORAGE_BACKEND="fs",
        STORAGE_FS_ROOT=str(tmp_path / "dev-blobs"),
    )
    fs_store = build_blob_store(fs_settings.storage)
    assert isinstance(fs_store, FsBlobStore)

    s3_settings = ProductSettings(
        ENV="test",
        STORAGE_BACKEND="s3",
        STORAGE_BUCKET="vectorization-dev",
        STORAGE_ENDPOINT="http://127.0.0.1:9000",
        STORAGE_REGION="us-east-1",
        STORAGE_ACCESS_KEY="vectorization",
        STORAGE_SECRET_KEY="dev-only-secret",
    )
    s3_store = build_blob_store(s3_settings.storage)
    assert isinstance(s3_store, S3BlobStore)
    s3_store.close()

    # /readyz returns 503 when storage ping fails
    db_name = f"vec_f2_st_{uuid4().hex[:14]}"
    with psycopg.connect(test_database_url, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {db_name}")
    parts = urlsplit(test_database_url)
    db_url = f"{parts.scheme}://{parts.netloc}/{db_name}"
    upgrade(db_url)

    class _BrokenStore(MemoryBlobStore):
        def ping(self) -> None:
            raise RuntimeError("storage unreachable")

    try:
        settings = ProductSettings(
            ENV="test",
            DATABASE_URL=db_url,
            AUTH_MODE="accounts",
            APP_ORIGINS="https://vetoriza.app",
        )
        app = create_app(settings=settings, blob_store=_BrokenStore())
        with TestClient(app, base_url="https://api.vetoriza.app") as client:
            resp = client.get("/readyz")
            assert resp.status_code == 503
            assert resp.json() == {
                "status": "not_ready",
                "checks": {
                    "database": "ok",
                    "migrations": "ok",
                    "storage": "error",
                },
            }
    finally:
        with psycopg.connect(test_database_url, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE IF EXISTS {db_name} WITH (FORCE)")


def test_s3_blob_store_against_compose_minio() -> None:
    endpoint = os.environ.get("VECTORIZATION_TEST_S3_ENDPOINT")
    if not endpoint:
        pytest.skip("requires VECTORIZATION_TEST_S3_ENDPOINT")

    bucket = os.environ.get("VECTORIZATION_TEST_S3_BUCKET", "vectorization-dev")
    access_key = os.environ.get("VECTORIZATION_TEST_S3_ACCESS_KEY", "vectorization")
    secret_key = os.environ.get("VECTORIZATION_TEST_S3_SECRET_KEY", "dev-only-secret")
    region = os.environ.get("VECTORIZATION_TEST_S3_REGION", "us-east-1")

    store = S3BlobStore(
        bucket=bucket,
        endpoint=endpoint,
        access_key=access_key,
        secret_key=secret_key,
        region=region,
    )
    uid = uuid4()
    did = uuid4()
    aid = uuid4()
    prefix = f"u/{uid}/"
    try:
        store.ping()

        svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10"/></svg>'
        svg_key = asset_svg_key(uid, aid)
        src_key = document_source_key(uid, did)

        # Bad sha256 rejected before upload
        with pytest.raises(BlobIntegrityError):
            store.put(svg_key, svg, content_type="image/svg+xml", sha256="f" * 64)
        assert not store.exists(svg_key)

        store.put(svg_key, svg, content_type="image/svg+xml", sha256=_sha256(svg))
        assert store.exists(svg_key)
        assert store.get(svg_key) == svg
        with store.open(svg_key) as stream:
            assert stream.read() == svg

        # Short-lived signed GET URL (<= 60s) works directly via HTTP
        with pytest.raises(ValueError):
            store.signed_url(svg_key, ttl_s=61)
        get_url = store.signed_url(
            svg_key,
            ttl_s=60,
            filename="logo-final.svg",
            disposition="attachment",
            content_type="image/svg+xml",
        )
        r_get = httpx.get(get_url, timeout=10.0)
        assert r_get.status_code == 200
        assert r_get.content == svg
        assert "attachment" in r_get.headers.get("content-disposition", "")
        assert "logo-final.svg" in r_get.headers.get("content-disposition", "")

        # Presigned PUT enforces fixed Content-Length
        put_payload = b"hello-s3-presigned-put"
        presigned = store.signed_put_url(
            src_key,
            ttl_s=600,
            content_length=len(put_payload),
            content_type="application/octet-stream",
        )
        r_wrong = httpx.put(
            presigned.url,
            content=put_payload + b"-extra",
            headers={"Content-Length": str(len(put_payload) + 6)},
            timeout=10.0,
        )
        assert r_wrong.status_code in {400, 403}
        assert not store.exists(src_key)

        r_ok = httpx.put(
            presigned.url,
            content=put_payload,
            headers=presigned.headers,
            timeout=10.0,
        )
        assert r_ok.status_code in {200, 204}
        assert store.get(src_key) == put_payload

        listed = store.list_prefix(prefix)
        assert set(listed) == {svg_key, src_key}
        assert store.delete_prefix(prefix) == 2
        assert not store.exists(svg_key)
        assert not store.exists(src_key)
        with pytest.raises(BlobNotFoundError):
            store.get(svg_key)
    finally:
        store.delete_prefix(prefix)
        store.close()
