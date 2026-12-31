"""Tests for /v2 library, uploads, selections, assets, LIB-06 404 matrix, retention/purge, and export."""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID, uuid4
from zipfile import ZipFile

import httpx
import psycopg
import pymupdf
import pytest
from fastapi.testclient import TestClient

from logo_vectorization.product.api import create_app
from logo_vectorization.product.identity.models import User
from logo_vectorization.product.migrations import upgrade
from logo_vectorization.product.platform.clock import FrozenClock
from logo_vectorization.product.settings import ProductSettings
from logo_vectorization.product.storage import MemoryBlobStore, S3BlobStore
from logo_vectorization.product.worker import create_worker

APP_ORIGIN = "https://vetoriza.app"
API_BASE = "https://api.vetoriza.app"

SAMPLE_SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="100" height="100" fill="#112233"/></svg>'


def _replace_db_name(url: str, db_name: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(
        (parts.scheme, parts.netloc, f"/{db_name}", parts.query, parts.fragment)
    )


def _four_logos_pdf() -> bytes:
    with pymupdf.open() as source:
        page = source.new_page(width=800, height=220)
        page.draw_rect(page.rect, color=None, fill=(0.1, 0.15, 0.25))
        for index, x in enumerate((45, 230, 415, 600)):
            color = (0.9, 0.4, 0.35) if index % 2 else (0.25, 0.7, 0.45)
            page.draw_rect((x, 54, x + 110, 164), color=None, fill=color)
        return source.tobytes(no_new_id=True)


@pytest.fixture
def isolated_db(test_database_url: str):
    db_name = f"vec_f2_lib_{uuid4().hex[:14]}"
    with psycopg.connect(test_database_url, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {db_name}")
    db_url = _replace_db_name(test_database_url, db_name)
    upgrade(db_url)
    try:
        yield db_url
    finally:
        with psycopg.connect(test_database_url, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE IF EXISTS {db_name} WITH (FORCE)")


def _make_settings(
    db_url: str,
    mail_dir: Path,
    *,
    storage_backend: str = "memory",
    s3_endpoint: str | None = None,
) -> ProductSettings:
    kwargs: dict[str, object] = {
        "ENV": "test",
        "DATABASE_URL": db_url,
        "AUTH_MODE": "accounts",
        "AUTH_ISSUER": API_BASE,
        "AUTH_JWT_KEYS": json.dumps(
            [{"kid": "2026-12", "secret": "jwt-key-2026-12-secret-32-bytes!!"}]
        ),
        "AUTH_TOKEN_PEPPER": "pepper-secret-at-least-32-bytes-01",
        "AUTH_CSRF_KEY": "csrf-hmac-secret-at-least-32-bytes",
        "AUTH_COOKIE_KEY": "cookie-aesgcm-secret-at-least-32-b",
        "OBSERVABILITY_HMAC_KEY": "obs-hmac-secret-at-least-32-bytes1",
        "APP_ORIGINS": APP_ORIGIN,
        "FRONTEND_BASE_URL": APP_ORIGIN,
        "MAIL_PROVIDER": "console",
        "MAIL_CONSOLE_DIR": str(mail_dir),
        "STORAGE_BACKEND": storage_backend,
    }
    if storage_backend == "s3" and s3_endpoint:
        kwargs.update(
            {
                "STORAGE_BUCKET": os.environ.get(
                    "VECTORIZATION_TEST_S3_BUCKET", "vectorization-dev"
                ),
                "STORAGE_ENDPOINT": s3_endpoint,
                "STORAGE_REGION": os.environ.get(
                    "VECTORIZATION_TEST_S3_REGION", "us-east-1"
                ),
                "STORAGE_ACCESS_KEY": os.environ.get(
                    "VECTORIZATION_TEST_S3_ACCESS_KEY", "vectorization"
                ),
                "STORAGE_SECRET_KEY": os.environ.get(
                    "VECTORIZATION_TEST_S3_SECRET_KEY", "dev-only-secret"
                ),
            }
        )
    return ProductSettings(**kwargs)  # type: ignore[arg-type]


def _signup_client(
    app: object,
    mail_dir: Path,
    email: str,
    *,
    verify: bool = True,
    clock: FrozenClock | None = None,
) -> tuple[TestClient, UUID, str]:
    client = TestClient(app, base_url=API_BASE)  # type: ignore[arg-type]
    client.__enter__()
    reg = client.post(
        "/v2/auth/register",
        json={
            "email": email,
            "password": "StrongPassword#2026",
            "display_name": email.split("@", 1)[0],
        },
        headers={"Origin": APP_ORIGIN},
    )
    assert reg.status_code == 201, reg.text
    uid = UUID(reg.json()["user"]["id"])
    csrf = reg.json()["csrf_token"]
    if verify:
        worker = create_worker(app.state.settings, clock=clock)  # type: ignore[attr-defined]
        try:
            worker.outbox.process_batch(limit=10)
        finally:
            worker.close()
        files = sorted(mail_dir.glob("*_verify_email_*.json"))
        assert files
        payload = next(
            p
            for f in reversed(files)
            if (p := json.loads(f.read_text(encoding="utf-8"))).get("to") == email
        )
        match = re.search(r"token=([^&\s]+)", payload["data"]["link"])
        assert match is not None
        vr = client.post(
            "/v2/auth/verify-email",
            json={"token": match.group(1)},
            headers={"Origin": APP_ORIGIN},
        )
        assert vr.status_code == 200
    return client, uid, csrf


def _mut_headers(csrf: str) -> dict[str, str]:
    return {"Origin": APP_ORIGIN, "X-CSRF-Token": csrf}


def test_projects_documents_selections_assets_and_export_lifecycle(
    isolated_db: str, tmp_path: Path
) -> None:
    clock = FrozenClock(datetime(2026, 12, 11, 15, 0, 0, tzinfo=UTC))
    mail_dir = tmp_path / "mail"
    blobs = MemoryBlobStore(
        clock=clock, signing_secret=b"test-sign-secret-32-bytes-000001"
    )
    app = create_app(
        settings=_make_settings(isolated_db, mail_dir),
        clock=clock,
        blob_store=blobs,
    )

    client, uid, csrf = _signup_client(app, mail_dir, "alice@example.com", clock=clock)
    try:
        # 1. Projects CRUD + cursor pagination + search
        p_ids: list[str] = []
        for idx, name in enumerate(("Alpha Brand", "Beta Logo", "Gamma Mark")):
            clock.advance(1)
            r = client.post(
                "/v2/projects",
                json={"name": name},
                headers=_mut_headers(csrf),
            )
            assert r.status_code == 201
            p_ids.append(r.json()["id"])

        page1 = client.get("/v2/projects?limit=2")
        assert page1.status_code == 200
        assert [p["name"] for p in page1.json()["items"]] == [
            "Gamma Mark",
            "Beta Logo",
        ]
        cursor = page1.json()["next_cursor"]
        assert cursor is not None

        page2 = client.get(f"/v2/projects?limit=2&cursor={cursor}")
        assert page2.status_code == 200
        assert [p["name"] for p in page2.json()["items"]] == ["Alpha Brand"]
        assert page2.json()["next_cursor"] is None

        search = client.get("/v2/projects?q=Beta")
        assert search.status_code == 200
        assert [p["name"] for p in search.json()["items"]] == ["Beta Logo"]

        target_pid = p_ids[0]
        renamed = client.patch(
            f"/v2/projects/{target_pid}",
            json={"name": "Alpha Brand Renamed"},
            headers=_mut_headers(csrf),
        )
        assert renamed.status_code == 200
        assert renamed.json()["name"] == "Alpha Brand Renamed"

        # 2. Direct binary upload <= 4 MiB with malicious X-Filename
        pdf_bytes = _four_logos_pdf()
        too_big = client.post(
            f"/v2/projects/{target_pid}/documents",
            content=b"0" * (4 * 1024 * 1024 + 1),
            headers={
                **_mut_headers(csrf),
                "Content-Type": "application/octet-stream",
            },
        )
        assert too_big.status_code == 413
        assert too_big.json()["error"]["code"] == "LIMIT_EXCEEDED"

        bad_doc = client.post(
            f"/v2/projects/{target_pid}/documents",
            content=b"not-a-valid-image-or-pdf",
            headers={
                **_mut_headers(csrf),
                "Content-Type": "application/octet-stream",
            },
        )
        assert bad_doc.status_code == 422

        doc_resp = client.post(
            f"/v2/projects/{target_pid}/documents",
            content=pdf_bytes,
            headers={
                **_mut_headers(csrf),
                "Content-Type": "application/octet-stream",
                "X-Filename": "../../secret/\x00brand-sheet.pdf",
            },
        )
        assert doc_resp.status_code == 201, doc_resp.text
        doc = doc_resp.json()
        doc_id = doc["id"]
        assert doc["filename_display"] == "brand-sheet.pdf"
        assert doc["candidate_count"] == 4
        assert doc["status"] == "ready"
        assert doc["selection"]["revision"] == 0

        # Server-generated blob keys never contain user filename
        stored_keys = blobs.list_prefix(f"u/{uid}/")
        assert f"u/{uid}/d/{doc_id}/source" in stored_keys
        assert f"u/{uid}/d/{doc_id}/preview/0.png" in stored_keys
        assert all("brand-sheet" not in k for k in stored_keys)

        # Preview redirects 302 to short-lived signed URL serving PNG
        prev_resp = client.get(
            f"/v2/documents/{doc_id}/pages/0/preview", follow_redirects=False
        )
        assert prev_resp.status_code == 302
        prev_loc = prev_resp.headers["location"]
        prev_blob = client.get(prev_loc)
        assert prev_blob.status_code == 200
        assert prev_blob.headers["content-type"] == "image/png"
        assert prev_blob.content.startswith(b"\x89PNG")

        # 3. Presigned direct-to-storage upload (/v2/uploads -> PUT -> /complete)
        pdf_sha = hashlib.sha256(pdf_bytes).hexdigest()
        up_init = client.post(
            "/v2/uploads",
            json={
                "project_id": target_pid,
                "size": len(pdf_bytes),
                "sha256": pdf_sha,
                "filename": "presigned.pdf",
            },
            headers=_mut_headers(csrf),
        )
        assert up_init.status_code == 201
        upload_id = up_init.json()["upload_id"]
        put_url = up_init.json()["url"]
        put_headers = up_init.json()["headers"]

        # Complete before PUT -> 422 UPLOAD_INCOMPLETE
        early_complete = client.post(
            f"/v2/uploads/{upload_id}/complete", headers=_mut_headers(csrf)
        )
        assert early_complete.status_code == 422
        assert early_complete.json()["error"]["code"] == "UPLOAD_INCOMPLETE"

        # Upload wrong bytes (same length) -> 422 UPLOAD_HASH_MISMATCH
        wrong_bytes = b"X" * len(pdf_bytes)
        r_put_bad = client.put(put_url, content=wrong_bytes, headers=put_headers)
        assert r_put_bad.status_code == 200
        bad_complete = client.post(
            f"/v2/uploads/{upload_id}/complete", headers=_mut_headers(csrf)
        )
        assert bad_complete.status_code == 422
        assert bad_complete.json()["error"]["code"] == "UPLOAD_HASH_MISMATCH"

        # Upload real bytes -> 201 DocumentDetailView, and idempotent retry returns doc
        r_put_ok = client.put(put_url, content=pdf_bytes, headers=put_headers)
        assert r_put_ok.status_code == 200
        ok_complete = client.post(
            f"/v2/uploads/{upload_id}/complete", headers=_mut_headers(csrf)
        )
        assert ok_complete.status_code == 201
        assert ok_complete.json()["filename_display"] == "presigned.pdf"
        retry_complete = client.post(
            f"/v2/uploads/{upload_id}/complete", headers=_mut_headers(csrf)
        )
        assert retry_complete.status_code == 201
        assert retry_complete.json()["id"] == ok_complete.json()["id"]

        # 4. Selections: 409 REVISION_CONFLICT, 422 INVALID_SELECTION, and 50-revision history
        sel0 = client.get(f"/v2/documents/{doc_id}/selection").json()
        base_regions = [
            {k: v for k, v in reg.items() if k != "id"} for reg in sel0["regions"]
        ]

        conflict = client.put(
            f"/v2/documents/{doc_id}/selection",
            json={"expected_revision": 99, "regions": base_regions},
            headers=_mut_headers(csrf),
        )
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "REVISION_CONFLICT"

        invalid_sel = client.put(
            f"/v2/documents/{doc_id}/selection",
            json={
                "expected_revision": 0,
                "regions": [{**base_regions[0], "origin_ids": ["non-existent-origin"]}],
            },
            headers=_mut_headers(csrf),
        )
        assert invalid_sel.status_code == 422
        assert invalid_sel.json()["error"]["code"] == "INVALID_SELECTION"

        for rev in range(55):
            toggled = [
                {**r, "enabled": (idx % 2 == rev % 2)}
                for idx, r in enumerate(base_regions)
            ]
            upd = client.put(
                f"/v2/documents/{doc_id}/selection",
                json={"expected_revision": rev, "regions": toggled},
                headers=_mut_headers(csrf),
            )
            assert upd.status_code == 200
            assert upd.json()["revision"] == rev + 1

        hist = client.get(f"/v2/documents/{doc_id}/selection/history?limit=50")
        assert hist.status_code == 200
        hist_items = hist.json()["items"]
        assert len(hist_items) == 50
        assert hist_items[0]["revision"] == 55
        assert hist_items[-1]["revision"] == 6

        # 5. Assets via LibraryService.create_asset + routes + /v2/me/export (LCH-03)
        lib_svc = app.state.library_service  # type: ignore[attr-defined]
        asset = lib_svc.create_asset(
            user=User(id=uid, email_verified=True, token_version=0),
            project_id=UUID(target_pid),
            document_id=UUID(doc_id),
            svg_bytes=SAMPLE_SVG,
            strategy="native_extraction",
            view_box={"width": 100, "height": 100},
            quality={"ssim": 0.99},
        )
        assert asset.name == "Alpha Brand Renamed – logo 1"

        list_assets = client.get(f"/v2/assets?project_id={target_pid}")
        assert list_assets.status_code == 200
        assert len(list_assets.json()["items"]) == 1

        patch_asset = client.patch(
            f"/v2/assets/{asset.id}",
            json={"name": "Logo Principal"},
            headers=_mut_headers(csrf),
        )
        assert patch_asset.status_code == 200
        assert patch_asset.json()["name"] == "Logo Principal"

        svg_dl = client.get(f"/v2/assets/{asset.id}/svg", follow_redirects=False)
        assert svg_dl.status_code == 302
        svg_obj = client.get(svg_dl.headers["location"])
        assert svg_obj.status_code == 200
        assert svg_obj.content == SAMPLE_SVG
        assert "attachment" in svg_obj.headers["content-disposition"]
        assert "Logo Principal.svg" in svg_obj.headers["content-disposition"]

        prev_dl = client.get(f"/v2/assets/{asset.id}/preview", follow_redirects=False)
        assert prev_dl.status_code == 302
        prev_obj = client.get(prev_dl.headers["location"])
        assert prev_obj.status_code == 200
        assert prev_obj.headers["content-type"].startswith("image/svg+xml")
        assert prev_obj.headers["content-disposition"] == "inline"

        # GET /v2/me/export includes projects, documents metadata, SVG assets, and usage history
        exp = client.get("/v2/me/export")
        assert exp.status_code == 200
        with ZipFile(BytesIO(exp.content)) as zf:
            names = set(zf.namelist())
            assert {
                "manifest.json",
                "profile.json",
                "audit_events.json",
                "projects.json",
                "assets.json",
                "usage.json",
                f"assets/{asset.id}.svg",
            } <= names
            projects_export = json.loads(zf.read("projects.json"))
            assert any(
                p["id"] == target_pid and len(p["documents"]) == 2
                for p in projects_export
            )
            assert zf.read(f"assets/{asset.id}.svg") == SAMPLE_SVG
            usage_export = json.loads(zf.read("usage.json"))
            assert len(usage_export["events"]) >= 2

        # Soft delete project hides it and its resources immediately
        del_p = client.delete(f"/v2/projects/{p_ids[1]}", headers=_mut_headers(csrf))
        assert del_p.status_code == 204
        assert client.get(f"/v2/projects/{p_ids[1]}").status_code == 404
    finally:
        client.__exit__(None, None, None)


def test_overlapping_completions_of_one_upload_create_one_document(
    isolated_db: str, tmp_path: Path
) -> None:
    clock = FrozenClock(datetime(2026, 12, 11, 15, 0, 0, tzinfo=UTC))
    mail_dir = tmp_path / "mail"
    blobs = MemoryBlobStore(
        clock=clock, signing_secret=b"test-sign-secret-32-bytes-000002"
    )
    app = create_app(
        settings=_make_settings(isolated_db, mail_dir), clock=clock, blob_store=blobs
    )
    client, uid, csrf = _signup_client(
        app, mail_dir, "overlap@example.com", clock=clock
    )
    service = app.state.library_service
    user = User(id=uid, email_verified=True, token_version=0)
    pdf_bytes = _four_logos_pdf()
    real_get = blobs.get
    try:
        project = client.post(
            "/v2/projects", json={"name": "Envios"}, headers=_mut_headers(csrf)
        ).json()

        def start_upload() -> UUID:
            upload = client.post(
                "/v2/uploads",
                json={
                    "project_id": project["id"],
                    "size": len(pdf_bytes),
                    "sha256": hashlib.sha256(pdf_bytes).hexdigest(),
                    "filename": "a.pdf",
                },
                headers=_mut_headers(csrf),
            ).json()
            put = client.put(
                upload["url"], content=pdf_bytes, headers=upload["headers"]
            )
            assert put.status_code == 200
            return UUID(upload["upload_id"])

        def complete(upload_id: UUID) -> UUID:
            return service.complete_presigned_upload(user=user, upload_id=upload_id).id

        # Both requests read the file before either creates the document
        both_reading = threading.Barrier(2, timeout=10)

        def get_together(key: str) -> bytes:
            data = real_get(key)
            both_reading.wait()
            return data

        upload_id = start_upload()
        blobs.get = get_together  # type: ignore[method-assign]
        with ThreadPoolExecutor(2) as pool:
            first, second = pool.map(complete, (upload_id, upload_id))
        assert first == second

        # One request finishes, and deletes the file, just before the other reads it
        def get_too_late(key: str) -> bytes:
            blobs.get = real_get  # type: ignore[method-assign]
            finished.append(complete(late_id))
            return real_get(key)

        blobs.get = real_get  # type: ignore[method-assign]
        late_id = start_upload()
        finished: list[UUID] = []
        blobs.get = get_too_late  # type: ignore[method-assign]
        assert complete(late_id) == finished[0]

        with psycopg.connect(isolated_db) as conn:
            documents = {
                row[0] for row in conn.execute("SELECT id FROM documents").fetchall()
            }
            usage = conn.execute(
                "SELECT count(*) FROM usage_events WHERE kind = 'document_uploaded'"
            ).fetchone()
        assert documents == {first, finished[0]}
        assert usage == (2,)
        stored = {key.split("/")[3] for key in blobs.list_prefix(f"u/{uid}/d/")}
        assert stored == {str(document_id) for document_id in documents}
    finally:
        client.__exit__(None, None, None)


def test_lib06_user_a_vs_user_b_404_isolation_matrix(
    isolated_db: str, tmp_path: Path
) -> None:
    clock = FrozenClock(datetime(2026, 12, 11, 15, 0, 0, tzinfo=UTC))
    mail_dir = tmp_path / "mail"
    app = create_app(settings=_make_settings(isolated_db, mail_dir), clock=clock)

    client_a, uid_a, csrf_a = _signup_client(
        app, mail_dir, "usera@example.com", clock=clock
    )
    client_b, _, csrf_b = _signup_client(
        app, mail_dir, "userb@example.com", clock=clock
    )
    try:
        # User A creates project, direct doc, pending upload, and asset
        proj_a = client_a.post(
            "/v2/projects", json={"name": "A Project"}, headers=_mut_headers(csrf_a)
        ).json()["id"]
        pdf_bytes = _four_logos_pdf()
        doc_a = client_a.post(
            f"/v2/projects/{proj_a}/documents",
            content=pdf_bytes,
            headers={
                **_mut_headers(csrf_a),
                "Content-Type": "application/octet-stream",
            },
        ).json()["id"]
        upload_a = client_a.post(
            "/v2/uploads",
            json={
                "project_id": proj_a,
                "size": 100,
                "sha256": "c" * 64,
                "filename": "a.pdf",
            },
            headers=_mut_headers(csrf_a),
        ).json()["upload_id"]
        asset_a = app.state.library_service.create_asset(  # type: ignore[attr-defined]
            user=User(id=uid_a, email_verified=True, token_version=0),
            project_id=UUID(proj_a),
            document_id=UUID(doc_a),
            svg_bytes=SAMPLE_SVG,
            strategy="native_extraction",
        )

        # User B attempts every /v2 resource route targeting User A's IDs -> all must be 404
        matrix = [
            ("GET", f"/v2/projects/{proj_a}", None),
            ("PATCH", f"/v2/projects/{proj_a}", {"name": "Hijack"}),
            ("DELETE", f"/v2/projects/{proj_a}", None),
            ("POST", f"/v2/projects/{proj_a}/documents", None),
            (
                "POST",
                "/v2/uploads",
                {"project_id": proj_a, "size": 10, "sha256": "d" * 64},
            ),
            ("POST", f"/v2/uploads/{upload_a}/complete", None),
            ("GET", f"/v2/documents/{doc_a}", None),
            ("GET", f"/v2/documents/{doc_a}/pages/0/preview", None),
            ("DELETE", f"/v2/documents/{doc_a}", None),
            ("GET", f"/v2/documents/{doc_a}/selection", None),
            (
                "PUT",
                f"/v2/documents/{doc_a}/selection",
                {"expected_revision": 0, "regions": []},
            ),
            ("GET", f"/v2/documents/{doc_a}/selection/history", None),
            ("GET", f"/v2/assets?project_id={proj_a}", None),
            ("GET", f"/v2/assets/{asset_a.id}", None),
            ("PATCH", f"/v2/assets/{asset_a.id}", {"name": "Hijack"}),
            ("DELETE", f"/v2/assets/{asset_a.id}", None),
            ("GET", f"/v2/assets/{asset_a.id}/svg", None),
            ("GET", f"/v2/assets/{asset_a.id}/preview", None),
        ]
        for method, path, body in matrix:
            if method == "GET":
                resp = client_b.get(path, follow_redirects=False)
            elif method == "POST" and path.endswith("/documents"):
                resp = client_b.post(
                    path,
                    content=pdf_bytes,
                    headers={
                        **_mut_headers(csrf_b),
                        "Content-Type": "application/octet-stream",
                    },
                )
            elif method == "POST":
                resp = client_b.post(path, json=body, headers=_mut_headers(csrf_b))
            elif method == "PUT":
                resp = client_b.put(path, json=body, headers=_mut_headers(csrf_b))
            elif method == "PATCH":
                resp = client_b.patch(path, json=body, headers=_mut_headers(csrf_b))
            elif method == "DELETE":
                resp = client_b.delete(path, headers=_mut_headers(csrf_b))
            else:
                raise AssertionError(f"Unexpected method {method}")

            assert resp.status_code == 404, (
                f"Expected 404 for User B {method} {path}, got {resp.status_code}: {resp.text}"
            )

        # User B's list endpoints never expose User A's items
        assert client_b.get("/v2/projects").json()["items"] == []
        assert client_b.get("/v2/assets").json()["items"] == []
    finally:
        client_a.__exit__(None, None, None)
        client_b.__exit__(None, None, None)


def test_retention_purge_archived_sources_pending_deletion_and_orphan_scan(
    isolated_db: str, tmp_path: Path
) -> None:
    clock = FrozenClock(datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC))
    mail_dir = tmp_path / "mail"
    blobs = MemoryBlobStore(
        clock=clock, signing_secret=b"purge-secret-32-bytes-000000001"
    )
    settings = _make_settings(isolated_db, mail_dir)
    app = create_app(settings=settings, clock=clock, blob_store=blobs)

    # Create verified user A and unverified user B
    client_a, uid_a, csrf_a = _signup_client(
        app, mail_dir, "verified@example.com", verify=True, clock=clock
    )
    client_b, uid_b, csrf_b = _signup_client(
        app, mail_dir, "unverified@example.com", verify=False, clock=clock
    )
    worker = create_worker(settings, clock=clock, blob_store=blobs)
    try:
        pdf_bytes = _four_logos_pdf()
        proj_a = client_a.post(
            "/v2/projects", json={"name": "Ret A"}, headers=_mut_headers(csrf_a)
        ).json()["id"]
        doc_a = client_a.post(
            f"/v2/projects/{proj_a}/documents",
            content=pdf_bytes,
            headers={
                **_mut_headers(csrf_a),
                "Content-Type": "application/octet-stream",
            },
        ).json()["id"]
        asset_a = app.state.library_service.create_asset(  # type: ignore[attr-defined]
            user=User(id=uid_a, email_verified=True, token_version=0),
            project_id=UUID(proj_a),
            document_id=UUID(doc_a),
            svg_bytes=SAMPLE_SVG,
            strategy="native_extraction",
        )

        # Also soft-delete a second document for User A
        doc_del = client_a.post(
            f"/v2/projects/{proj_a}/documents",
            content=pdf_bytes,
            headers={
                **_mut_headers(csrf_a),
                "Content-Type": "application/octet-stream",
            },
        ).json()["id"]
        assert (
            client_a.delete(
                f"/v2/documents/{doc_del}", headers=_mut_headers(csrf_a)
            ).status_code
            == 204
        )

        # Unverified user B uploads a document (24h retention)
        proj_b = client_b.post(
            "/v2/projects", json={"name": "Ret B"}, headers=_mut_headers(csrf_b)
        ).json()["id"]
        doc_b = client_b.post(
            f"/v2/projects/{proj_b}/documents",
            content=pdf_bytes,
            headers={
                **_mut_headers(csrf_b),
                "Content-Type": "application/octet-stream",
            },
        ).json()["id"]

        # Place an orphan blob in storage
        orphan_key = f"u/{uid_a}/d/{uuid4()}/source"
        blobs.put(
            orphan_key,
            b"orphan",
            content_type="application/octet-stream",
            sha256=hashlib.sha256(b"orphan").hexdigest(),
        )

        # Advance 15 minutes (< 24h): nothing purged yet, worker.tick() triggers purge
        clock.advance(901)
        assert worker.tick() is True
        assert blobs.exists(f"u/{uid_b}/d/{doc_b}/source")
        assert blobs.exists(f"u/{uid_a}/d/{doc_del}/source")

        # Advance past 24h: soft-deleted doc_del purged, unverified doc_b archived, verified doc_a still ready
        clock.advance(24 * 3600)
        assert (
            client_a.post(
                "/v2/auth/refresh", headers={"Origin": APP_ORIGIN}
            ).status_code
            == 204
        )
        assert (
            client_b.post(
                "/v2/auth/refresh", headers={"Origin": APP_ORIGIN}
            ).status_code
            == 204
        )
        stats_24h = worker.run_purge(include_orphan_scan=True)
        assert stats_24h.documents_purged == 1
        assert stats_24h.sources_archived == 1
        assert stats_24h.orphan_blobs_deleted == 1
        assert not blobs.exists(orphan_key)
        assert not blobs.exists(f"u/{uid_b}/d/{doc_b}/source")
        assert client_b.get(f"/v2/documents/{doc_b}").json()["status"] == "archived"
        assert client_b.get(f"/v2/documents/{doc_b}/pages/0/preview").status_code == 409
        assert blobs.exists(f"u/{uid_a}/d/{doc_a}/source")

        # Touch doc_a at day 10 so its 30d window slides forward
        clock.advance(9 * 24 * 3600)
        assert (
            client_a.post(
                "/v2/auth/refresh", headers={"Origin": APP_ORIGIN}
            ).status_code
            == 204
        )
        assert client_a.get(f"/v2/documents/{doc_a}").status_code == 200

        # Advance 25 days (total 35 days since creation, 25 days since last access) -> NOT archived yet!
        clock.advance(25 * 24 * 3600)
        assert (
            client_a.post(
                "/v2/auth/refresh", headers={"Origin": APP_ORIGIN}
            ).status_code
            == 204
        )
        worker.run_purge()
        assert blobs.exists(f"u/{uid_a}/d/{doc_a}/source")

        # Advance 6 more days (>30 days since last access) -> doc_a archived, selection & asset remain!
        clock.advance(6 * 24 * 3600)
        assert (
            client_a.post(
                "/v2/auth/refresh", headers={"Origin": APP_ORIGIN}
            ).status_code
            == 204
        )
        stats_30d = worker.run_purge()
        assert stats_30d.sources_archived == 1
        assert not blobs.exists(f"u/{uid_a}/d/{doc_a}/source")
        assert not blobs.exists(f"u/{uid_a}/d/{doc_a}/preview/0.png")

        doc_a_view = client_a.get(f"/v2/documents/{doc_a}").json()
        assert doc_a_view["status"] == "archived"
        assert client_a.get(f"/v2/documents/{doc_a}/selection").status_code == 200
        assert client_a.get(f"/v2/documents/{doc_a}/pages/0/preview").status_code == 409
        svg_redirect = client_a.get(
            f"/v2/assets/{asset_a.id}/svg", follow_redirects=False
        )
        assert svg_redirect.status_code == 302
        assert client_a.get(svg_redirect.headers["location"]).content == SAMPLE_SVG

        # Account deletion (pending_deletion) -> after 30 days, zero blobs & zero user rows remain,
        # while anonymized audit_events persist
        del_me = client_a.request(
            "DELETE",
            "/v2/me",
            json={"password": "StrongPassword#2026"},
            headers=_mut_headers(csrf_a),
        )
        assert del_me.status_code == 204
        clock.advance(31 * 24 * 3600)
        stats_del = worker.run_purge()
        assert stats_del.users_purged == 1
        assert blobs.list_prefix(f"u/{uid_a}/") == ()
        assert blobs.list_prefix(f"uploads/{uid_a}/") == ()

        with psycopg.connect(isolated_db) as conn:
            assert conn.execute(
                "SELECT count(*) FROM users WHERE id = %s", (uid_a,)
            ).fetchone() == (0,)
            assert conn.execute(
                "SELECT count(*) FROM projects WHERE owner_id = %s", (uid_a,)
            ).fetchone() == (0,)
            assert conn.execute(
                "SELECT count(*) FROM assets WHERE owner_id = %s", (uid_a,)
            ).fetchone() == (0,)
            assert conn.execute(
                "SELECT count(*) FROM audit_events WHERE user_id = %s", (uid_a,)
            ).fetchone() == (0,)
            anonymized_count = conn.execute(
                "SELECT count(*) FROM audit_events WHERE user_id IS NULL AND action = 'account_deletion_requested'"
            ).fetchone()
            assert anonymized_count is not None and anonymized_count[0] >= 1
    finally:
        worker.close()
        client_a.__exit__(None, None, None)
        client_b.__exit__(None, None, None)


def test_presigned_upload_end_to_end_against_compose_s3(
    isolated_db: str, tmp_path: Path
) -> None:
    endpoint = os.environ.get("VECTORIZATION_TEST_S3_ENDPOINT")
    if not endpoint:
        pytest.skip("requires VECTORIZATION_TEST_S3_ENDPOINT")

    mail_dir = tmp_path / "mail"
    settings = _make_settings(
        isolated_db, mail_dir, storage_backend="s3", s3_endpoint=endpoint
    )
    app = create_app(settings=settings)
    client, uid, csrf = _signup_client(app, mail_dir, "s3flow@example.com", verify=True)
    try:
        proj_id = client.post(
            "/v2/projects", json={"name": "S3 Project"}, headers=_mut_headers(csrf)
        ).json()["id"]
        pdf_bytes = _four_logos_pdf()
        up = client.post(
            "/v2/uploads",
            json={
                "project_id": proj_id,
                "size": len(pdf_bytes),
                "sha256": hashlib.sha256(pdf_bytes).hexdigest(),
                "filename": "s3-doc.pdf",
            },
            headers=_mut_headers(csrf),
        )
        assert up.status_code == 201
        put_res = httpx.put(
            up.json()["url"],
            content=pdf_bytes,
            headers=up.json()["headers"],
            timeout=10.0,
        )
        assert put_res.status_code in {200, 204}

        completed = client.post(
            f"/v2/uploads/{up.json()['upload_id']}/complete",
            headers=_mut_headers(csrf),
        )
        assert completed.status_code == 201, completed.text
        doc_id = completed.json()["id"]

        # Preview 302 signed URL resolves directly from Silo/MinIO
        prev_redirect = client.get(
            f"/v2/documents/{doc_id}/pages/0/preview", follow_redirects=False
        )
        assert prev_redirect.status_code == 302
        prev_png = httpx.get(prev_redirect.headers["location"], timeout=10.0)
        assert prev_png.status_code == 200
        assert prev_png.content.startswith(b"\x89PNG")

        # /readyz passes with S3
        assert client.get("/readyz").status_code == 200
    finally:
        store = app.state.blob_store  # type: ignore[attr-defined]
        if isinstance(store, S3BlobStore):
            store.delete_prefix(f"u/{uid}/")
            store.delete_prefix(f"uploads/{uid}/")
        client.__exit__(None, None, None)


def test_f2_app_error_codes_documented_in_error_table() -> None:
    import ast

    from logo_vectorization.product.platform.errors import ERROR_CODES_BY_NAME

    product_root = (
        Path(__file__).resolve().parents[2] / "src" / "logo_vectorization" / "product"
    )
    codes: set[str] = set()
    for subdir in ("library", "entitlements", "storage"):
        for py_file in sorted((product_root / subdir).rglob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "AppError"
                    and len(node.args) >= 2
                    and isinstance(node.args[1], ast.Constant)
                    and isinstance(node.args[1].value, str)
                ):
                    codes.add(node.args[1].value)
    missing = sorted(codes - set(ERROR_CODES_BY_NAME.keys()))
    assert missing == []
