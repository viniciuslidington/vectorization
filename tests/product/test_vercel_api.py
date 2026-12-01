"""Run with VECTORIZATION_TEST_DATABASE_URL pointing to an isolated test database."""

import os
from io import BytesIO
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from test_inspection_api import draft, four_logos

from logo_vectorization.product.api import create_vercel_app
from logo_vectorization.product.database import CHUNK_BYTES

ORIGIN = "https://editor.example.test"
DATABASE = os.environ.get("VECTORIZATION_TEST_DATABASE_URL")


@pytest.mark.skipif(not DATABASE, reason="requires a disposable PostgreSQL database")
def test_separate_replicas_share_login_upload_selection_job_and_exports(monkeypatch):
    key = os.urandom(32).hex()
    monkeypatch.setenv("DATABASE_URL", DATABASE)
    monkeypatch.setenv("VECTORIZATION_ACCESS_KEY", key)
    monkeypatch.setenv("VECTORIZATION_PUBLIC_ORIGIN", ORIGIN)
    with (
        TestClient(
            create_vercel_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}
        ) as first,
        TestClient(
            create_vercel_app(), base_url=ORIGIN, headers={"Origin": ORIGIN}
        ) as other,
    ):
        assert first.post("/v1/workspaces").status_code == 401
        assert first.post("/v1/auth/login", json={"access_key": key}).status_code == 204
        other.cookies.update(first.cookies)
        assert other.get("/v1/auth/session").json()["authenticated"]
        auth = {
            "Authorization": "Bearer " + first.post("/v1/workspaces").json()["token"]
        }
        part_headers = {**auth, "Content-Type": "application/octet-stream"}
        upload = "/v1/uploads/" + other.post("/v1/uploads", headers=auth).json()["id"]
        # A valid multi-part PDF with a long comment before the final startxref marker.
        data = four_logos().replace(
            b"startxref", b"%" + b"x" * CHUNK_BYTES + b"\nstartxref"
        )
        try:
            assert (
                first.put(
                    upload + "/parts/0",
                    headers=part_headers,
                    content=data[:CHUNK_BYTES],
                ).status_code
                == 204
            )
            assert (
                other.post(upload + "/complete?parts=2", headers=auth).status_code
                == 422
            )
            assert (
                other.put(
                    upload + "/parts/1",
                    headers=part_headers,
                    content=data[CHUNK_BYTES:],
                ).status_code
                == 204
            )
            done = first.post(upload + "/complete?parts=2", headers=auth)
            assert done.status_code == 201, done.text
            document = done.json()
            assert (
                other.post(upload + "/complete?parts=2", headers=auth).json()
                == document
            )
            path = "/v1/documents/" + document["id"]
            assert other.get(
                document["pages"][0]["preview_url"], headers=auth
            ).content.startswith(b"\x89PNG")
            selection = {
                "expected_revision": 0,
                "regions": [draft(document["selection"]["regions"][0])],
            }
            assert (
                other.put(path + "/selection", json=selection, headers=auth).status_code
                == 200
            )
            assert (
                first.put(path + "/selection", json=selection, headers=auth).status_code
                == 409
            )
            job_headers = {**auth, "Idempotency-Key": "retry"}
            job = first.post(
                path + "/jobs", headers=job_headers, json={"selection_revision": 1}
            ).json()
            retry = other.post(
                path + "/jobs", headers=job_headers, json={"selection_revision": 1}
            )
            assert retry.json()["id"] == job["id"]
            job_path = "/v1/jobs/" + job["id"]
            result = other.post(job_path + "/advance", headers=auth)
            assert result.json()["status"] == "completed", result.text
            final = first.get(job_path, headers=auth).json()
            assert final == result.json()
            assert (
                b"<svg"
                in first.get(final["regions"][0]["asset_url"], headers=auth).content
            )
            with ZipFile(
                BytesIO(other.get(final["bundle_url"], headers=auth).content)
            ) as zipped:
                assert "manifest.json" in zipped.namelist()
            assert first.get(final["pdf_url"], headers=auth).content.startswith(b"%PDF")
        finally:
            assert other.delete("/v1/workspace", headers=auth).status_code == 204
        assert first.get(job_path, headers=auth).status_code == 401
        assert other.post("/v1/auth/logout").status_code == 204
        assert first.get("/v1/auth/session").json()["authenticated"] is False


@pytest.mark.skipif(not DATABASE, reason="requires a disposable PostgreSQL database")
@pytest.mark.parametrize("operation", ["cancel", "revoke"])
def test_late_region_cannot_publish_after_cancellation_or_revocation(
    monkeypatch, operation
):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from logo_vectorization.product.database import Database, DbJobs, DbRegistry
    from logo_vectorization.product.database import jobs as db_jobs
    from logo_vectorization.product.inspection import inspect_document
    from logo_vectorization.product.runtime import product_config
    from logo_vectorization.product.state import ApiError

    database = Database(DATABASE)
    database.initialize()
    registry = DbRegistry(database)
    owner = registry.authenticate(registry.create().token)
    config = product_config()
    queue = DbJobs(registry, config)
    entered, release = Event(), Event()
    process = db_jobs.run_region

    def wait_before_result(*args):
        entered.set()
        assert release.wait(timeout=20)
        return process(*args)

    monkeypatch.setattr(db_jobs, "run_region", wait_before_result)
    try:
        slot = registry.reserve_upload(owner)
        document = registry.add(
            owner, inspect_document(four_logos(), config), upload_id=slot
        )
        job = queue.start(owner, document.id, 0, "race")
        with ThreadPoolExecutor(max_workers=1) as executor:
            running = executor.submit(queue.advance, owner, job.id)
            try:
                assert entered.wait(timeout=20)
                assert not queue.advance(owner, job.id)
                if operation == "cancel":
                    assert queue.cancel(owner, job.id).status == "cancelled"
                else:
                    registry.revoke(owner)
            finally:
                release.set()
            assert running.result(timeout=30)
        if operation == "cancel":
            current = queue.status(owner, job.id)
            assert current.status == "cancelled" and current.finished == 0
        else:
            with pytest.raises(ApiError) as error:
                queue.status(owner, job.id)
            assert error.value.status == 404
        with database.connect() as db:
            assert (
                db.execute(
                    "SELECT 1 FROM vec_result WHERE job_id=%s", (job.id,)
                ).fetchone()
                is None
            )
    finally:
        registry.revoke(owner)
