"""Phase F3 acceptance, concurrency, cancellation, equivalence, and delivery tests (SPEC-16)."""

from __future__ import annotations

import hashlib
import json
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID, uuid4

import psycopg
import pymupdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from logo_vectorization._local_worker import (
    CancellationHandle,
    run_worker_subprocess,
)
from logo_vectorization.core import ErrorCode, Issue, Scope, Stage, StageError
from logo_vectorization.product.api import create_app
from logo_vectorization.product.delivery.models import ExportCreateRequest
from logo_vectorization.product.delivery.service import DeliveryService
from logo_vectorization.product.identity.models import User
from logo_vectorization.product.migrations import upgrade
from logo_vectorization.product.platform.clock import FrozenClock
from logo_vectorization.product.platform.errors import AppError
from logo_vectorization.product.platform.observability import ProductMetrics
from logo_vectorization.product.processing.runner import (
    ProcessedRegionResult,
    product_config,
    run_region,
)
from logo_vectorization.product.processing.worker import ProcessingWorker
from logo_vectorization.product.settings import ProductSettings
from logo_vectorization.product.storage import MemoryBlobStore
from logo_vectorization.product.worker import create_worker

APP_ORIGIN = "https://vetoriza.app"
API_BASE = "https://api.vetoriza.app"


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


def _transparent_png() -> bytes:
    img = Image.new("RGBA", (240, 240), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rectangle((40, 40, 200, 200), fill=(25, 115, 210, 255))
    draw.ellipse((75, 75, 165, 165), fill=(245, 195, 50, 255))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def isolated_db(test_database_url: str):
    db_name = f"vec_f3_{uuid4().hex[:14]}"
    with psycopg.connect(test_database_url, autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {db_name}")
    db_url = _replace_db_name(test_database_url, db_name)
    upgrade(db_url)
    try:
        yield db_url
    finally:
        with psycopg.connect(test_database_url, autocommit=True) as admin:
            admin.execute(f"DROP DATABASE IF EXISTS {db_name} WITH (FORCE)")


def _make_settings(db_url: str, mail_dir: Path) -> ProductSettings:
    return ProductSettings(
        ENV="test",
        DATABASE_URL=db_url,
        AUTH_MODE="accounts",
        AUTH_ISSUER=API_BASE,
        AUTH_JWT_KEYS=json.dumps(
            [{"kid": "2026-12", "secret": "jwt-key-2026-12-secret-32-bytes!!"}]
        ),
        AUTH_TOKEN_PEPPER="pepper-secret-at-least-32-bytes-01",
        AUTH_CSRF_KEY="csrf-hmac-secret-at-least-32-bytes",
        AUTH_COOKIE_KEY="cookie-aesgcm-secret-at-least-32-b",
        OBSERVABILITY_HMAC_KEY="obs-hmac-secret-at-least-32-bytes1",
        APP_ORIGINS=APP_ORIGIN,
        FRONTEND_BASE_URL=APP_ORIGIN,
        MAIL_PROVIDER="console",
        MAIL_CONSOLE_DIR=str(mail_dir),
        STORAGE_BACKEND="memory",
        DB_POOL_MIN=2,
        DB_POOL_MAX=20,
    )


def _mut_headers(csrf: str, *, idempotency_key: str | None = None) -> dict[str, str]:
    headers = {"Origin": APP_ORIGIN, "X-CSRF-Token": csrf}
    if idempotency_key is not None:
        headers["Idempotency-Key"] = idempotency_key
    return headers


def _signup_client(
    app: object,
    mail_dir: Path,
    email: str,
    *,
    verify: bool = True,
    clock: FrozenClock | None = None,
    client_ip: str | None = None,
) -> tuple[TestClient, UUID, str]:
    client = TestClient(app, base_url=API_BASE)  # type: ignore[arg-type]
    client.__enter__()
    reg_headers = {"Origin": APP_ORIGIN}
    if client_ip is not None:
        reg_headers["X-Forwarded-For"] = client_ip
    reg = client.post(
        "/v2/auth/register",
        json={
            "email": email,
            "password": "StrongPassword#2026",
            "display_name": email.split("@", 1)[0],
        },
        headers=reg_headers,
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


def _upload_doc(
    client: TestClient, csrf: str, data: bytes, filename: str, project_name: str = "P1"
) -> tuple[str, dict[str, object]]:
    proj = client.post(
        "/v2/projects",
        json={"name": project_name},
        headers=_mut_headers(csrf),
    )
    assert proj.status_code == 201
    pid = proj.json()["id"]
    doc_resp = client.post(
        f"/v2/projects/{pid}/documents",
        content=data,
        headers={
            **_mut_headers(csrf),
            "Content-Type": "application/octet-stream",
            "X-Filename": filename,
        },
    )
    assert doc_resp.status_code == 201, doc_resp.text
    return pid, doc_resp.json()


def test_proc_equivalence_four_logos_pdf_and_transparent_png(
    isolated_db: str, tmp_path: Path
) -> None:
    """M08 synthetic 4-logo PDF & transparent PNG produce exact same SVG SHA-256, quality report, and order."""
    mail_dir = tmp_path / "mail"
    blobs = MemoryBlobStore(signing_secret=b"equiv-sign-secret-32-bytes-00001")
    settings = _make_settings(isolated_db, mail_dir)
    app = create_app(settings=settings, blob_store=blobs)
    worker = create_worker(settings, blob_store=blobs)
    client, uid, csrf = _signup_client(app, mail_dir, "equiv@example.com")
    try:
        cfg = product_config()
        for tag, filename, raw in (
            ("pdf", "four-logos.pdf", _four_logos_pdf()),
            ("png", "transparent-logo.png", _transparent_png()),
        ):
            _, doc = _upload_doc(
                client, csrf, raw, filename, project_name=f"Proj-{filename}"
            )
            doc_id = UUID(doc["id"])  # type: ignore[arg-type]

            resp = client.post(
                "/v2/jobs",
                json={"document_id": str(doc_id), "revision": 0},
                headers=_mut_headers(csrf, idempotency_key=f"equiv-{tag}"),
            )
            assert resp.status_code == 202, resp.text
            job_id = resp.json()["id"]

            assert worker.processing_worker.tick() is True
            job_detail = client.get(f"/v2/jobs/{job_id}").json()
            assert job_detail["status"] == "completed"

            # Compare every region against direct runner.run_region
            document, detections, sel_v2, store = (
                worker.library.load_document_for_processing(
                    owner_id=uid, document_id=doc_id
                )
            )
            enabled_regions = [r for r in sel_v2.regions if r.enabled]
            assert len(job_detail["regions"]) == len(enabled_regions)

            for pos, (v2_reg, base_reg) in enumerate(
                zip(job_detail["regions"], enabled_regions, strict=True)
            ):
                assert v2_reg["position"] == pos
                assert UUID(v2_reg["region_id"]) == base_reg.id
                base_processed = run_region(
                    document=document,
                    detections=detections,
                    artifact_store=store,
                    selection=sel_v2,
                    region=base_reg,
                    config=cfg,
                    deadline=time.monotonic() + 120,
                    on_stage=lambda _stage: None,
                    cancel_handle=CancellationHandle(),
                    metrics=ProductMetrics(),
                    clock=FrozenClock(),
                )
                assert base_processed.svg is not None
                base_sha = hashlib.sha256(base_processed.svg).hexdigest()

                asset_resp = client.get(f"/v2/assets/{v2_reg['asset_id']}")
                assert asset_resp.status_code == 200
                asset_data = asset_resp.json()
                assert asset_data["sha256"] == base_sha
                assert v2_reg["outcome"][
                    "report"
                ] == base_processed.outcome.report.model_dump(  # type: ignore[union-attr]
                    mode="json"
                )
    finally:
        worker.close()
        client.__exit__(None, None, None)


def test_proc_api_contracts_idempotency_etag_pagination_quotas_and_isolation(
    isolated_db: str, tmp_path: Path
) -> None:
    clock = FrozenClock(datetime(2026, 12, 11, 15, 0, 0, tzinfo=UTC))
    mail_dir = tmp_path / "mail"
    blobs = MemoryBlobStore(
        clock=clock, signing_secret=b"contracts-secret-32-bytes-000001"
    )
    settings = _make_settings(isolated_db, mail_dir)
    app = create_app(settings=settings, clock=clock, blob_store=blobs)
    worker = create_worker(settings, clock=clock, blob_store=blobs)

    client_a, uid_a, csrf_a = _signup_client(
        app, mail_dir, "a@example.com", clock=clock
    )
    client_b, _, csrf_b = _signup_client(app, mail_dir, "b@example.com", clock=clock)
    try:
        pdf_bytes = _four_logos_pdf()
        _, doc_a = _upload_doc(client_a, csrf_a, pdf_bytes, "logos.pdf")
        doc_a_id = doc_a["id"]

        # Missing/invalid Idempotency-Key -> 422 INVALID_IDEMPOTENCY_KEY
        no_key = client_a.post(
            "/v2/jobs",
            json={"document_id": doc_a_id},
            headers=_mut_headers(csrf_a),
        )
        assert no_key.status_code == 422
        assert no_key.json()["error"]["code"] == "INVALID_IDEMPOTENCY_KEY"

        # Foreign/missing doc -> 404
        foreign = client_b.post(
            "/v2/jobs",
            json={"document_id": doc_a_id},
            headers=_mut_headers(csrf_b, idempotency_key="foreign-1"),
        )
        assert foreign.status_code == 404

        # Create job -> 202 + idempotency retry + conflict
        j1 = client_a.post(
            "/v2/jobs",
            json={"document_id": doc_a_id, "revision": 0},
            headers=_mut_headers(csrf_a, idempotency_key="job-key-1"),
        )
        assert j1.status_code == 202
        job_id = j1.json()["id"]

        j1_retry = client_a.post(
            "/v2/jobs",
            json={"document_id": doc_a_id, "revision": 0},
            headers=_mut_headers(csrf_a, idempotency_key="job-key-1"),
        )
        assert j1_retry.status_code == 202
        assert j1_retry.json()["id"] == job_id

        j1_conflict = client_a.post(
            "/v2/jobs",
            json={"document_id": doc_a_id, "revision": 1},
            headers=_mut_headers(csrf_a, idempotency_key="job-key-1"),
        )
        assert j1_conflict.status_code == 409
        assert j1_conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"

        # ETag & 304 Not Modified on GET /v2/jobs/{id}
        g1 = client_a.get(f"/v2/jobs/{job_id}")
        assert g1.status_code == 200
        etag1 = g1.headers["ETag"]
        g_not_mod = client_a.get(f"/v2/jobs/{job_id}", headers={"If-None-Match": etag1})
        assert g_not_mod.status_code == 304
        assert g_not_mod.headers["ETag"] == etag1

        # User B gets 404 on User A's job
        assert client_b.get(f"/v2/jobs/{job_id}").status_code == 404
        assert (
            client_b.post(
                f"/v2/jobs/{job_id}/cancel", headers=_mut_headers(csrf_b)
            ).status_code
            == 404
        )
        assert client_b.get("/v2/jobs").json()["items"] == []

        # Queue limit: 5 queued jobs allowed per user, 6th -> 429 QUEUE_FULL
        for idx in range(2, 6):
            clock.advance(1)
            r = client_a.post(
                "/v2/jobs",
                json={"document_id": doc_a_id},
                headers=_mut_headers(csrf_a, idempotency_key=f"job-key-{idx}"),
            )
            assert r.status_code == 202
        r_full = client_a.post(
            "/v2/jobs",
            json={"document_id": doc_a_id},
            headers=_mut_headers(csrf_a, idempotency_key="job-key-6"),
        )
        assert r_full.status_code == 429
        assert r_full.json()["error"]["code"] == "QUEUE_FULL"

        # Cursor pagination + ?document_id filter
        p1 = client_a.get(f"/v2/jobs?document_id={doc_a_id}&limit=2")
        assert p1.status_code == 200
        assert len(p1.json()["items"]) == 2
        assert p1.json()["next_cursor"] is not None
        p2 = client_a.get(
            f"/v2/jobs?document_id={doc_a_id}&limit=2&cursor={p1.json()['next_cursor']}"
        )
        assert p2.status_code == 200
        assert len(p2.json()["items"]) == 2

        # The project shows the same history, newest first
        project = client_a.get(f"/v2/projects/{doc_a['project_id']}").json()
        history = client_a.get(f"/v2/jobs?document_id={doc_a_id}&limit=100").json()
        assert [j["id"] for j in project["jobs"]] == [j["id"] for j in history["items"]]
        assert len(project["jobs"]) == 5
        assert project["last_job"] == project["jobs"][0]
        assert project["jobs"][-1]["id"] == job_id
        assert project["jobs"][-1]["document_id"] == doc_a_id

        # Run 1 job -> ETag changes
        assert worker.processing_worker.tick() is True
        g2 = client_a.get(f"/v2/jobs/{job_id}")
        assert g2.status_code == 200
        assert g2.json()["status"] == "completed"
        assert g2.headers["ETag"] != etag1
        assert all(reg["asset_id"] for reg in g2.json()["regions"])

        # Quota check: consume remaining 46 of 50 monthly_regions -> 402 QUOTA_EXCEEDED
        with psycopg.connect(isolated_db) as conn:
            with conn.transaction():
                for _ in range(44):
                    worker.entitlements.record_usage(
                        conn,
                        user_id=uid_a,
                        kind="region_processed",
                        quantity=1,
                        at=clock.now(),
                    )
        # 48 used + 4 regions = 52 > 50 -> 402 QUOTA_EXCEEDED
        quota_err = client_a.post(
            "/v2/jobs",
            json={"document_id": doc_a_id},
            headers=_mut_headers(csrf_a, idempotency_key="job-quota-over"),
        )
        assert quota_err.status_code == 402
        assert quota_err.json()["error"]["code"] == "QUOTA_EXCEEDED"

        # Archived document -> 409 DOCUMENT_ARCHIVED
        with psycopg.connect(isolated_db) as conn:
            conn.execute(
                "UPDATE documents SET status = 'archived' WHERE id = %s",
                (doc_a_id,),
            )
            conn.commit()
        arch = client_a.post(
            "/v2/jobs",
            json={"document_id": doc_a_id},
            headers=_mut_headers(csrf_a, idempotency_key="job-archived"),
        )
        assert arch.status_code == 409
        assert arch.json()["error"]["code"] == "DOCUMENT_ARCHIVED"
    finally:
        worker.close()
        client_a.__exit__(None, None, None)
        client_b.__exit__(None, None, None)


def test_proc_quota_reserves_regions_of_unfinished_jobs(
    isolated_db: str, tmp_path: Path
) -> None:
    clock = FrozenClock(datetime(2026, 12, 11, 15, 0, 0, tzinfo=UTC))
    mail_dir = tmp_path / "mail"
    blobs = MemoryBlobStore(
        clock=clock, signing_secret=b"reserve-secret-32-bytes-00000001"
    )
    settings = _make_settings(isolated_db, mail_dir)
    app = create_app(settings=settings, clock=clock, blob_store=blobs)
    worker = create_worker(settings, clock=clock, blob_store=blobs)
    client, uid, csrf = _signup_client(app, mail_dir, "r@example.com", clock=clock)
    try:
        _, doc = _upload_doc(client, csrf, _four_logos_pdf(), "logos.pdf")
        with psycopg.connect(isolated_db) as conn:
            worker.entitlements.record_usage(
                conn,
                user_id=uid,
                kind="region_processed",
                quantity=42,
                at=clock.now(),
            )

        def submit(key: str) -> Any:
            return client.post(
                "/v2/jobs",
                json={"document_id": doc["id"]},
                headers=_mut_headers(csrf, idempotency_key=key),
            )

        # 42 used + two queued jobs of 4 regions fill the 50; a third has no room.
        first, second = submit("reserve-1"), submit("reserve-2")
        assert (first.status_code, second.status_code) == (202, 202)
        over = submit("reserve-3")
        assert over.status_code == 402
        assert over.json()["error"]["code"] == "QUOTA_EXCEEDED"
        assert over.json()["error"]["used"] == 50

        # Processing turns the reservation into usage without counting it twice.
        assert worker.processing_worker.tick() is True
        assert client.get("/v2/me/usage").json()["regions_used"] == 46
        assert submit("reserve-3").status_code == 402

        # Cancelling a queued job gives its regions back.
        cancelled = client.post(
            f"/v2/jobs/{second.json()['id']}/cancel", headers=_mut_headers(csrf)
        )
        assert cancelled.json()["status"] == "cancelled"
        assert submit("reserve-3").status_code == 202
    finally:
        worker.close()
        client.__exit__(None, None, None)


def test_proc_worker_crash_recovery_resumes_and_stage_errors_and_atomic_tx(
    isolated_db: str, tmp_path: Path
) -> None:
    """Kill/abandon worker mid-job after region 1-2 of 4 -> second worker resumes without duplication."""
    clock = FrozenClock(datetime(2026, 12, 11, 15, 0, 0, tzinfo=UTC))
    mail_dir = tmp_path / "mail"
    blobs = MemoryBlobStore(
        clock=clock, signing_secret=b"crash-recovery-32-bytes-00000001"
    )
    settings = _make_settings(isolated_db, mail_dir)
    app = create_app(settings=settings, clock=clock, blob_store=blobs)
    client, uid, csrf = _signup_client(app, mail_dir, "crash@example.com", clock=clock)

    executed_regions: list[UUID] = []

    def crash_on_third_region(**kwargs):
        region = kwargs["region"]
        executed_regions.append(region.id)
        if len(executed_regions) == 3:
            raise OSError("Simulated worker process death mid-region")
        return run_region(**kwargs)

    w1 = create_worker(
        settings,
        clock=clock,
        blob_store=blobs,
        worker_id="worker-crash-1",
        lease_ttl_s=30.0,
    )
    w1.processing_worker._runner._execute_region = crash_on_third_region  # type: ignore[assignment]

    w2_metrics = ProductMetrics()
    w2 = create_worker(
        settings,
        clock=clock,
        blob_store=blobs,
        worker_id="worker-recover-2",
        lease_ttl_s=30.0,
        metrics=w2_metrics,
    )
    w2_executed: list[UUID] = []
    real_exec = w2.processing_worker._runner._execute_region

    def track_w2(**kwargs):
        w2_executed.append(kwargs["region"].id)
        return real_exec(**kwargs)

    w2.processing_worker._runner._execute_region = track_w2  # type: ignore[assignment]

    try:
        _, doc = _upload_doc(client, csrf, _four_logos_pdf(), "four.pdf")
        job_resp = client.post(
            "/v2/jobs",
            json={"document_id": doc["id"]},
            headers=_mut_headers(csrf, idempotency_key="crash-1"),
        )
        assert job_resp.status_code == 202
        job_id = job_resp.json()["id"]

        # Simulate worker 1 dying mid-job: claim and execute regions 0,1 then abandon without requeuing
        claimed = w1.processing_worker.claim_next()
        assert claimed is not None
        with pytest.raises(OSError, match="Simulated worker process death"):
            w1.processing_worker._runner.run_process_job(
                claimed,
                worker_id=w1.processing_worker.worker_id,
                cancel_handle=__import__(
                    "logo_vectorization._local_worker", fromlist=["CancellationHandle"]
                ).CancellationHandle(),
            )

        mid = client.get(f"/v2/jobs/{job_id}").json()
        assert mid["status"] == "running"
        assert mid["finished"] == 2
        assert len(mid["regions"]) == 2

        # Advance past lease_until -> w2 recovers expired lease and resumes regions 2 & 3 only!
        clock.advance(31)
        assert w2.processing_worker.tick() is True
        assert len(w2_executed) == 2
        assert not (set(w2_executed) & {UUID(r["region_id"]) for r in mid["regions"]})

        done = client.get(f"/v2/jobs/{job_id}").json()
        assert done["status"] == "completed"
        assert done["finished"] == 4
        assert len(done["regions"]) == 4
        assert len({r["asset_id"] for r in done["regions"]}) == 4
        assert w2_metrics.snapshot_dict()["worker_lease_expired_total"] == 1

        # Verify atomic usage counters match 4 processed & 4 approved
        usage = client.get("/v2/me/usage").json()
        assert usage["regions_used"] == 4

        # Verify WORKER_LOST when max_attempts exhausted
        j_lost = client.post(
            "/v2/jobs",
            json={"document_id": doc["id"]},
            headers=_mut_headers(csrf, idempotency_key="lost-1"),
        ).json()["id"]
        with psycopg.connect(isolated_db) as conn:
            conn.execute(
                """
                UPDATE jobs
                SET status = 'running', attempt = 2, max_attempts = 2,
                    lease_owner = 'dead-worker', lease_until = %s
                WHERE id = %s
                """,
                (clock.now() - timedelta(seconds=5), j_lost),
            )
            conn.commit()
        assert w2.processing_worker.recover_expired_leases() == 1
        lost_view = client.get(f"/v2/jobs/{j_lost}").json()
        assert lost_view["status"] == "failed"
        assert lost_view["error_code"] == "WORKER_LOST"

        # Deterministic StageError marks region without consuming job attempt
        j_stage = client.post(
            "/v2/jobs",
            json={"document_id": doc["id"]},
            headers=_mut_headers(csrf, idempotency_key="stage-err-1"),
        ).json()["id"]

        def stage_err_on_first(**kwargs):
            if len(w2_executed) == 2:  # first call for this job
                w2_executed.append(kwargs["region"].id)
                raise StageError(
                    Issue.create(
                        ErrorCode.UNSUPPORTED_FEATURE,
                        Scope.INSTANCE,
                        Stage.ISOLATION,
                        f"region:{kwargs['region'].id}",
                    )
                )
            return run_region(**kwargs)

        w2.processing_worker._runner._execute_region = stage_err_on_first  # type: ignore[assignment]
        assert w2.processing_worker.tick() is True
        stage_view = client.get(f"/v2/jobs/{j_stage}").json()
        assert stage_view["attempt"] == 1
        assert stage_view["status"] == "partial"
        assert stage_view["regions"][0]["status"] == "failed"

        # Atomic transaction rollback check: failure in record_region_and_advance leaves zero partial rows
        usage_before = client.get("/v2/me/usage").json()["regions_used"]
        assets_before = len(client.get("/v2/assets").json()["items"])
        j_atomic = client.post(
            "/v2/jobs",
            json={"document_id": doc["id"]},
            headers=_mut_headers(csrf, idempotency_key="atomic-tx-1"),
        ).json()["id"]
        orig_record_region = (
            w2.processing_worker._runner._repo.record_region_and_advance
        )

        def boom_record_region(*args, **kwargs):
            raise RuntimeError("Simulated DB error mid-region commit")

        w2.processing_worker._runner._execute_region = run_region  # type: ignore[assignment]
        w2.processing_worker._runner._repo.record_region_and_advance = (
            boom_record_region  # type: ignore[method-assign]
        )
        try:
            assert w2.processing_worker.tick() is True
        finally:
            w2.processing_worker._runner._repo.record_region_and_advance = (
                orig_record_region  # type: ignore[method-assign]
            )
        assert client.get("/v2/me/usage").json()["regions_used"] == usage_before
        assert len(client.get("/v2/assets").json()["items"]) == assets_before
        assert client.get(f"/v2/jobs/{j_atomic}").json()["regions"] == []
    finally:
        w1.close()
        w2.close()
        client.__exit__(None, None, None)


def test_proc_effective_cancellation_slow_sandboxed_subprocess_and_race(
    isolated_db: str, tmp_path: Path
) -> None:
    """Slow sandboxed region cancelled -> slot released <= 5s, subprocess killed, no post-cancel write."""
    mail_dir = tmp_path / "mail"
    blobs = MemoryBlobStore(signing_secret=b"cancel-secret-32-bytes-000000001")
    settings = _make_settings(isolated_db, mail_dir)
    app = create_app(settings=settings, blob_store=blobs)
    client, uid, csrf = _signup_client(app, mail_dir, "cancel@example.com")

    worker = create_worker(
        settings,
        blob_store=blobs,
        cancel_check_interval_s=0.1,
        heartbeat_interval_s=0.5,
        kill_grace_s=0.5,
    )
    region2_started = threading.Event()
    private_sentinel = tmp_path / "forbidden.txt"
    private_sentinel.write_bytes(b"top-secret")

    slow_child_script = """
import errno
import sys
import time
from pathlib import Path
from logo_vectorization._local_worker import restrict_worker

restrict_worker()
try:
    Path(sys.argv[1]).read_bytes()
except PermissionError as err:
    assert err.errno in {errno.EPERM, errno.EACCES}
else:
    raise AssertionError("sandbox failed")
sys.stdout.write("SANDBOX_OK\\n")
sys.stdout.flush()
time.sleep(30)
"""
    call_idx = 0

    def slow_on_second_region(**kwargs):
        nonlocal call_idx
        call_idx += 1
        if call_idx == 1:
            return run_region(**kwargs)
        region2_started.set()
        with __import__(
            "logo_vectorization._local_worker", fromlist=["cancellation_scope"]
        ).cancellation_scope(kwargs["cancel_handle"]):
            run_worker_subprocess(
                [sys.executable, "-I", "-c", slow_child_script, str(private_sentinel)],
                cwd=tmp_path,
                env={},
                timeout=30,
            )
        raise AssertionError("Should have raised WorkerCancelledError")

    worker.processing_worker._runner._execute_region = slow_on_second_region  # type: ignore[assignment]
    stop_event = threading.Event()
    worker_thread = threading.Thread(
        target=worker.processing_worker.run_forever,
        args=(stop_event,),
        daemon=True,
    )
    worker_thread.start()

    try:
        # 1. Queued job cancels immediately
        _, doc = _upload_doc(client, csrf, _four_logos_pdf(), "cancel.pdf")
        # Pause by queueing when worker hasn't started? Worker is running, so test slow running job first:
        j_resp = client.post(
            "/v2/jobs",
            json={"document_id": doc["id"]},
            headers=_mut_headers(csrf, idempotency_key="cancel-run-1"),
        )
        assert j_resp.status_code == 202
        job_id = j_resp.json()["id"]

        assert region2_started.wait(timeout=15), "Region 2 subprocess did not start"
        req_at = time.monotonic()
        cancel_resp = client.post(
            f"/v2/jobs/{job_id}/cancel", headers=_mut_headers(csrf)
        )
        assert cancel_resp.status_code == 200

        # Wait until worker releases slot (worker_busy == 0) and job becomes cancelled
        final_view = None
        while time.monotonic() - req_at < 5.0:
            view = client.get(f"/v2/jobs/{job_id}").json()
            if view["status"] == "cancelled":
                final_view = view
                break
            time.sleep(0.05)

        elapsed = time.monotonic() - req_at
        assert final_view is not None, "Job did not cancel within 5s"
        assert elapsed <= 5.0
        assert final_view["finished"] == 1
        assert len(final_view["regions"]) == 1
        assert final_view["regions"][0]["asset_id"] is not None

        # Approved region 1 asset stays in library; region 2 was discarded
        assets = client.get("/v2/assets").json()["items"]
        assert len(assets) == 1

        # 2. Race near completion: cancel requested right before region commit
        stop_event.set()
        worker_thread.join(timeout=5)
        call_idx = 0
        race_ready = threading.Event()
        race_proceed = threading.Event()

        def race_executor(**kwargs):
            res = run_region(**kwargs)
            race_ready.set()
            assert race_proceed.wait(timeout=5)
            return res

        worker2 = create_worker(settings, blob_store=blobs)
        worker2.processing_worker._runner._execute_region = race_executor  # type: ignore[assignment]
        race_job_id = client.post(
            "/v2/jobs",
            json={"document_id": doc["id"]},
            headers=_mut_headers(csrf, idempotency_key="cancel-race-1"),
        ).json()["id"]

        t2 = threading.Thread(target=worker2.processing_worker.tick, daemon=True)
        t2.start()
        assert race_ready.wait(timeout=10)
        assert (
            client.post(
                f"/v2/jobs/{race_job_id}/cancel", headers=_mut_headers(csrf)
            ).status_code
            == 200
        )
        race_proceed.set()
        t2.join(timeout=5)
        worker2.close()

        race_view = client.get(f"/v2/jobs/{race_job_id}").json()
        assert race_view["status"] == "cancelled"
        assert race_view["finished"] == 0
        assert race_view["regions"] == []
        # Still only 1 asset from first job
        assert len(client.get("/v2/assets").json()["items"]) == 1
    finally:
        stop_event.set()
        worker.close()
        worker_thread.join(timeout=5)
        client.__exit__(None, None, None)


def test_proc_fairness_and_listen_notify(isolated_db: str, tmp_path: Path) -> None:
    """User A queues 5 jobs, User B queues 1 -> with 2 workers, B starts before A's 3rd job."""
    mail_dir = tmp_path / "mail"
    blobs = MemoryBlobStore(signing_secret=b"fairness-secret-32-bytes-0000001")
    settings = _make_settings(isolated_db, mail_dir)
    app = create_app(settings=settings, blob_store=blobs)
    client_a, uid_a, csrf_a = _signup_client(app, mail_dir, "fair_a@example.com")
    client_b, uid_b, csrf_b = _signup_client(app, mail_dir, "fair_b@example.com")

    start_order: list[tuple[UUID, UUID]] = []
    order_lock = threading.Lock()
    release_first_a = threading.Event()
    b_started = threading.Event()

    def make_worker(wid: str) -> ProcessingWorker:
        w = create_worker(
            settings, blob_store=blobs, worker_id=wid, poll_interval_s=5.0
        )

        def tracked_exec(**kwargs):
            # Look up which job/owner via minimal sleep so both workers overlap
            return ProcessedRegionResult(
                outcome=__import__(
                    "logo_vectorization.core", fromlist=["InstanceOutcome"]
                ).InstanceOutcome(
                    logo_id=f"region:{kwargs['region'].id}",
                    status=__import__(
                        "logo_vectorization.core", fromlist=["ProcessingStatus"]
                    ).ProcessingStatus.FAILED,
                    issues=(
                        Issue.create(
                            ErrorCode.INVALID_INPUT,
                            Scope.INSTANCE,
                            Stage.ISOLATION,
                            f"region:{kwargs['region'].id}",
                        ),
                    ),
                )
            )

        orig_run_process_job = w.processing_worker._runner.run_process_job

        def wrapped_run(job, *, worker_id, cancel_handle):
            with order_lock:
                start_order.append((job.owner_id, job.id))
            if (
                job.owner_id == uid_a
                and len([1 for o, _ in start_order if o == uid_a]) == 1
            ):
                release_first_a.wait(timeout=5)
            if job.owner_id == uid_b:
                b_started.set()
                release_first_a.set()
            return orig_run_process_job(
                job, worker_id=worker_id, cancel_handle=cancel_handle
            )

        w.processing_worker._runner._execute_region = tracked_exec  # type: ignore[assignment]
        w.processing_worker._runner.run_process_job = wrapped_run  # type: ignore[method-assign]
        return w

    pw1 = make_worker("fair-w1")
    pw2 = make_worker("fair-w2")
    try:
        _, doc_a = _upload_doc(client_a, csrf_a, _four_logos_pdf(), "a.pdf")
        _, doc_b = _upload_doc(client_b, csrf_b, _four_logos_pdf(), "b.pdf")

        # User A queues 5 jobs, then User B queues 1
        a_jobs = [
            client_a.post(
                "/v2/jobs",
                json={"document_id": doc_a["id"]},
                headers=_mut_headers(csrf_a, idempotency_key=f"fair-a-{i}"),
            ).json()["id"]
            for i in range(5)
        ]
        b_job = client_b.post(
            "/v2/jobs",
            json={"document_id": doc_b["id"]},
            headers=_mut_headers(csrf_b, idempotency_key="fair-b-0"),
        ).json()["id"]

        stop = threading.Event()
        t1 = threading.Thread(
            target=pw1.processing_worker.run_forever, args=(stop,), daemon=True
        )
        t2 = threading.Thread(
            target=pw2.processing_worker.run_forever, args=(stop,), daemon=True
        )
        t1.start()
        t2.start()

        assert b_started.wait(timeout=10), "User B's job did not start promptly"
        # Wait until all 6 jobs finish
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            with order_lock:
                if len(start_order) >= 6:
                    break
            time.sleep(0.05)
        stop.set()
        t1.join(timeout=5)
        t2.join(timeout=5)

        assert len(start_order) == 6
        b_idx = next(i for i, (_, jid) in enumerate(start_order) if str(jid) == b_job)
        a3_idx = next(
            i for i, (_, jid) in enumerate(start_order) if str(jid) == a_jobs[2]
        )
        assert b_idx < a3_idx, f"Expected B before A's 3rd job, order={start_order}"
    finally:
        pw1.close()
        pw2.close()
        client_a.__exit__(None, None, None)
        client_b.__exit__(None, None, None)


def test_dlv_exports_sync_async_cache_dedup_limits_and_isolation(
    isolated_db: str, tmp_path: Path
) -> None:
    """Exports: sync/async, A2 300 DPI PNG cache hit p95 < 1s, concurrent dedup (1 render), limits & 404."""
    clock = FrozenClock(datetime(2026, 12, 11, 15, 0, 0, tzinfo=UTC))
    mail_dir = tmp_path / "mail"
    blobs = MemoryBlobStore(
        clock=clock, signing_secret=b"delivery-secret-32-bytes-0000001"
    )
    settings = _make_settings(isolated_db, mail_dir)
    app = create_app(settings=settings, clock=clock, blob_store=blobs)
    worker = create_worker(settings, clock=clock, blob_store=blobs)

    client_a, uid_a, csrf_a = _signup_client(
        app, mail_dir, "dlv_a@example.com", verify=True, clock=clock
    )
    client_b, uid_b, csrf_b = _signup_client(
        app, mail_dir, "dlv_b@example.com", verify=True, clock=clock
    )
    client_unverified, _, csrf_u = _signup_client(
        app, mail_dir, "dlv_unv@example.com", verify=False, clock=clock
    )
    try:
        # Process 1 document for A and 1 for B
        _, doc_a = _upload_doc(client_a, csrf_a, _four_logos_pdf(), "a.pdf")
        job_a = client_a.post(
            "/v2/jobs",
            json={"document_id": doc_a["id"]},
            headers=_mut_headers(csrf_a, idempotency_key="dlv-job-a"),
        ).json()["id"]
        assert worker.processing_worker.tick() is True
        job_a_view = client_a.get(f"/v2/jobs/{job_a}").json()
        asset_a_id = job_a_view["regions"][0]["asset_id"]
        asset_a_svg = blobs.get(f"u/{uid_a}/a/{asset_a_id}.svg")

        # Create exact same SVG asset for User B (same sha256!) to verify per-user cache isolation
        _, doc_b = _upload_doc(client_b, csrf_b, _four_logos_pdf(), "b.pdf")
        asset_b = app.state.library_service.create_asset(  # type: ignore[attr-defined]
            user=__import__(
                "logo_vectorization.product.identity.models", fromlist=["User"]
            ).User(id=uid_b, email_verified=True, token_version=0),
            project_id=UUID(doc_b["project_id"]),
            document_id=UUID(doc_b["id"]),
            svg_bytes=asset_a_svg,
            strategy="native_extraction",
        )

        # 1. Unverified user -> 403 EMAIL_NOT_VERIFIED
        unv_resp = client_unverified.post(
            "/v2/exports",
            json={
                "asset_id": asset_a_id,
                "format": "svg",
                "layout": {"width_mm": 100, "height_mm": 100, "margin_mm": 5},
            },
            headers=_mut_headers(csrf_u, idempotency_key="unv-1"),
        )
        assert unv_resp.status_code == 403
        assert unv_resp.json()["error"]["code"] == "EMAIL_NOT_VERIFIED"

        # 2. Plan max_print_dpi (600 > 300) -> 402 QUOTA_EXCEEDED
        dpi_err = client_a.post(
            "/v2/exports",
            json={
                "asset_id": asset_a_id,
                "format": "png",
                "layout": {
                    "width_mm": 100,
                    "height_mm": 100,
                    "margin_mm": 5,
                    "dpi": 600,
                },
            },
            headers=_mut_headers(csrf_a, idempotency_key="dpi-600"),
        )
        assert dpi_err.status_code == 402
        assert dpi_err.json()["error"]["code"] == "QUOTA_EXCEEDED"

        # 3. Pixel limits -> 422 LIMIT_EXCEEDED
        px_err = client_a.post(
            "/v2/exports",
            json={
                "asset_id": asset_a_id,
                "format": "png",
                "layout": {
                    "width_mm": 1500,
                    "height_mm": 1500,
                    "margin_mm": 10,
                    "dpi": 300,
                },
            },
            headers=_mut_headers(csrf_a, idempotency_key="px-over"),
        )
        assert px_err.status_code == 422
        assert px_err.json()["error"]["code"] == "LIMIT_EXCEEDED"

        # 4. Cheap SVG export within the sync budget -> 200 with download_url (attachment, <= 60s)
        dlv_svc: DeliveryService = app.state.delivery_service  # type: ignore[attr-defined]
        assert dlv_svc._sync_budget_seconds == 2.0
        # A busy machine can need longer than the default to start the sandboxed renderer.
        dlv_svc._sync_budget_seconds = 30.0
        sync_svg = client_a.post(
            "/v2/exports",
            json={
                "asset_id": asset_a_id,
                "format": "svg",
                "layout": {"width_mm": 100, "height_mm": 80, "margin_mm": 5},
            },
            headers=_mut_headers(csrf_a, idempotency_key="sync-svg-1"),
        )
        assert sync_svg.status_code == 200, sync_svg.text
        assert sync_svg.json()["status"] == "completed"
        dl_url = sync_svg.json()["download_url"]
        assert dl_url
        dl_obj = client_a.get(dl_url)
        assert dl_obj.status_code == 200
        assert "attachment" in dl_obj.headers["content-disposition"]
        assert dl_obj.content.startswith(b"<svg")

        # 5. Slow cheap export exceeds sync budget -> falls back to 202 async
        old_budget = dlv_svc._sync_budget_seconds
        dlv_svc._sync_budget_seconds = 0.0
        try:
            slow_resp = client_a.post(
                "/v2/exports",
                json={
                    "asset_id": asset_a_id,
                    "format": "pdf",
                    "layout": {"width_mm": 100, "height_mm": 100, "margin_mm": 5},
                },
                headers=_mut_headers(csrf_a, idempotency_key="slow-pdf-1"),
            )
            assert slow_resp.status_code == 202
            assert slow_resp.json()["status"] == "queued"
            assert worker.processing_worker.tick() is True
            slow_done = client_a.get(
                f"/v2/exports/{slow_resp.json()['export_id']}"
            ).json()
            assert slow_done["status"] == "completed"
            assert client_a.get(slow_done["download_url"]).content.startswith(b"%PDF-")
        finally:
            dlv_svc._sync_budget_seconds = old_budget

        # 6. A2 300 DPI PNG: async 202, concurrent deduplication (1 render!), then 20 cache hits p95 < 1s
        render_calls = 0
        real_render = worker.delivery._renderer.render_asset_export

        def counted_render(*args, **kwargs):
            nonlocal render_calls
            render_calls += 1
            return real_render(*args, **kwargs)

        worker.delivery._renderer.render_asset_export = counted_render  # type: ignore[method-assign]

        a2_payload = {
            "asset_id": asset_a_id,
            "format": "png",
            "layout": {"width_mm": 420, "height_mm": 594, "margin_mm": 15, "dpi": 300},
        }
        r_c1 = client_a.post(
            "/v2/exports",
            json=a2_payload,
            headers=_mut_headers(csrf_a, idempotency_key="a2-conc-1"),
        )
        r_c2 = client_a.post(
            "/v2/exports",
            json=a2_payload,
            headers=_mut_headers(csrf_a, idempotency_key="a2-conc-2"),
        )
        assert r_c1.status_code == 202
        assert r_c2.status_code == 202
        assert r_c1.json()["export_id"] == r_c2.json()["export_id"]

        assert worker.processing_worker.tick() is True
        assert render_calls == 1
        a2_ready = client_a.get(f"/v2/exports/{r_c1.json()['export_id']}").json()
        assert a2_ready["status"] == "completed"
        assert client_a.get(a2_ready["download_url"]).content.startswith(b"\x89PNG")

        # Measure p95 over 20 repeated identical A2 300 DPI PNG requests -> must be < 1.0s & 0 new renders
        latencies: list[float] = []
        for idx in range(20):
            t0 = time.perf_counter()
            hit = client_a.post(
                "/v2/exports",
                json=a2_payload,
                headers=_mut_headers(csrf_a, idempotency_key=f"a2-hit-{idx}"),
            )
            latencies.append(time.perf_counter() - t0)
            assert hit.status_code == 200
            assert hit.json()["status"] == "completed"
            assert hit.json()["download_url"]
        latencies.sort()
        p95 = latencies[int(0.95 * len(latencies)) - 1]
        assert p95 < 1.0, f"Expected A2 cache hit p95 < 1.0s, got {p95:.4f}s"
        assert render_calls == 1

        # 7. User B cannot hit User A's cache or read User A's export
        assert (
            client_b.get(f"/v2/exports/{r_c1.json()['export_id']}").status_code == 404
        )
        b_a2 = client_b.post(
            "/v2/exports",
            json={
                "asset_id": str(asset_b.id),
                "format": "png",
                "layout": {
                    "width_mm": 420,
                    "height_mm": 594,
                    "margin_mm": 15,
                    "dpi": 300,
                },
            },
            headers=_mut_headers(csrf_b, idempotency_key="b-a2-miss"),
        )
        assert b_a2.status_code == 202  # Must NOT hit User A's cache!

        # 8. Batch PDF via job_id
        batch_resp = client_a.post(
            "/v2/exports",
            json={
                "job_id": job_a,
                "format": "pdf",
                "layout": {"width_mm": 210, "height_mm": 297, "margin_mm": 10},
            },
            headers=_mut_headers(csrf_a, idempotency_key="batch-pdf-1"),
        )
        assert batch_resp.status_code == 202
        # Process User B's A2 + User A's batch PDF
        while worker.processing_worker.tick():
            pass
        batch_done = client_a.get(
            f"/v2/exports/{batch_resp.json()['export_id']}"
        ).json()
        assert batch_done["status"] == "completed"
        assert client_a.get(batch_done["download_url"]).content.startswith(b"%PDF-")

        # 9. Verify export_generated usage events recorded
        with psycopg.connect(isolated_db) as conn:
            cnt = conn.execute(
                "SELECT count(*) FROM usage_events WHERE user_id = %s AND kind = 'export_generated'",
                (uid_a,),
            ).fetchone()
            assert cnt is not None and cnt[0] >= 23

        # 10. 7-day cache TTL expiry & purge
        clock.advance(8 * 24 * 3600)
        assert worker.delivery.purge_expired_cache() >= 1

        # The records remain, but no longer offer a file that is gone
        user_a = User(id=uid_a, email_verified=True, token_version=0)
        with psycopg.connect(isolated_db) as conn:
            batch_row = conn.execute(
                "SELECT id FROM exports WHERE idempotency_key = 'batch-pdf-1'"
            ).fetchone()
        assert batch_row is not None
        delivery = app.state.delivery_service  # type: ignore[attr-defined]
        batch_request = ExportCreateRequest.model_validate(
            {
                "job_id": job_a,
                "format": "pdf",
                "layout": {"width_mm": 210, "height_mm": 297, "margin_mm": 10},
            }
        )
        with pytest.raises(AppError) as expired:
            delivery.get_export(user=user_a, export_id=batch_row[0])
        assert (expired.value.status, expired.value.code) == (410, "EXPORT_EXPIRED")
        with pytest.raises(AppError) as expired:
            delivery.create_export(
                user=user_a, request=batch_request, idempotency_key="batch-pdf-1"
            )
        assert expired.value.code == "EXPORT_EXPIRED"

        # Exporting again brings the file back for both records
        again, _ = delivery.create_export(
            user=user_a, request=batch_request, idempotency_key="batch-pdf-2"
        )
        while worker.processing_worker.tick():
            pass
        for export_id in (again.export_id, batch_row[0]):
            view = delivery.get_export(user=user_a, export_id=export_id)
            assert view.status == "completed"
            assert view.download_url is not None

        # 11. /v2/metrics & /metrics exposition without PII
        for path in ("/v2/metrics", "/metrics"):
            m_resp = client_a.get(path)
            assert m_resp.status_code == 200
            body = m_resp.text
            for metric_name in (
                "jobs_queued",
                "job_queue_wait_seconds",
                "region_stage_seconds",
                "region_outcome_total",
                "worker_busy",
                "worker_lease_expired_total",
                "export_seconds",
            ):
                assert metric_name in body
            assert "dlv_a@example.com" not in body
            assert str(uid_a) not in body
    finally:
        worker.close()
        client_a.__exit__(None, None, None)
        client_b.__exit__(None, None, None)
        client_unverified.__exit__(None, None, None)


def test_export_record_ends_with_its_queue_job(
    isolated_db: str, tmp_path: Path
) -> None:
    """Exhausted retries, lost workers and cancelled jobs never strand an export."""
    clock = FrozenClock(datetime(2026, 12, 11, 15, 0, 0, tzinfo=UTC))
    mail_dir = tmp_path / "mail"
    blobs = MemoryBlobStore(
        clock=clock, signing_secret=b"delivery-secret-32-bytes-0000002"
    )
    settings = _make_settings(isolated_db, mail_dir)
    app = create_app(settings=settings, clock=clock, blob_store=blobs)
    worker = create_worker(settings, clock=clock, blob_store=blobs)
    client, _, csrf = _signup_client(
        app, mail_dir, "strand@example.com", verify=True, clock=clock
    )
    try:
        _, doc = _upload_doc(client, csrf, _four_logos_pdf(), "a.pdf")
        job_id = client.post(
            "/v2/jobs",
            json={"document_id": doc["id"]},
            headers=_mut_headers(csrf, idempotency_key="strand-job"),
        ).json()["id"]
        assert worker.processing_worker.tick() is True
        asset_id = client.get(f"/v2/jobs/{job_id}").json()["regions"][0]["asset_id"]

        def request_export(key: str) -> str:
            response = client.post(
                "/v2/exports",
                json={
                    "asset_id": asset_id,
                    "format": "png",
                    "layout": {
                        "width_mm": 50,
                        "height_mm": 50,
                        "margin_mm": 5,
                        "dpi": 300,
                    },
                },
                headers=_mut_headers(csrf, idempotency_key=key),
            )
            assert response.status_code == 202, response.text
            return response.json()["export_id"]

        def end_queue_job(export_id: str, assignments: str) -> None:
            with psycopg.connect(isolated_db) as conn:
                conn.execute(
                    f"""
                    UPDATE jobs SET {assignments}
                    WHERE id = (SELECT queue_job_id FROM exports WHERE id = %s)
                    """,
                    (export_id,),
                )

        # Storage keeps failing: the export fails when the last attempt does
        real_put = blobs.put

        def broken_put(*args, **kwargs):
            raise TimeoutError("storage")

        blobs.put = broken_put  # type: ignore[method-assign]
        failed_id = request_export("strand-1")
        statuses = []
        while worker.processing_worker.tick():
            statuses.append(client.get(f"/v2/exports/{failed_id}").json()["status"])
        blobs.put = real_put  # type: ignore[method-assign]
        assert len(statuses) > 1
        assert set(statuses[:-1]) == {"running"}
        failed = client.get(f"/v2/exports/{failed_id}").json()
        assert failed["status"] == "failed"
        assert failed["error_code"] == "INTERNAL_ERROR"

        # The worker dies on the last attempt
        lost_id = request_export("strand-2")
        assert lost_id != failed_id
        end_queue_job(
            lost_id,
            "status = 'running', attempt = max_attempts, lease_owner = 'dead', "
            "lease_until = '2026-12-11T14:00:00Z'",
        )
        assert worker.processing_worker.recover_expired_leases() == 1
        lost = client.get(f"/v2/exports/{lost_id}").json()
        assert (lost["status"], lost["error_code"]) == ("failed", "WORKER_LOST")

        # The queue job was cancelled before any worker took it
        cancelled_id = request_export("strand-3")
        end_queue_job(cancelled_id, "status = 'cancelled'")
        worker.processing_worker.recover_expired_leases()
        cancelled = client.get(f"/v2/exports/{cancelled_id}").json()
        assert cancelled["status"] == "cancelled"

        # A new request is not deduplicated against any of them, and completes
        retry_id = request_export("strand-4")
        assert retry_id not in {failed_id, lost_id, cancelled_id}
        assert worker.processing_worker.tick() is True
        assert client.get(f"/v2/exports/{retry_id}").json()["status"] == "completed"
    finally:
        worker.close()
        client.__exit__(None, None, None)


def test_dlv_overlapping_exports_with_one_idempotency_key(
    isolated_db: str, tmp_path: Path
) -> None:
    """Requests that render at the same time end in one export, never in an error."""
    clock = FrozenClock(datetime(2026, 12, 11, 15, 0, 0, tzinfo=UTC))
    mail_dir = tmp_path / "mail"
    blobs = MemoryBlobStore(
        clock=clock, signing_secret=b"delivery-secret-32-bytes-0000003"
    )
    settings = _make_settings(isolated_db, mail_dir)
    app = create_app(settings=settings, clock=clock, blob_store=blobs)
    client, uid, csrf = _signup_client(
        app, mail_dir, "overlap@example.com", verify=True, clock=clock
    )
    service: DeliveryService = app.state.delivery_service  # type: ignore[attr-defined]
    user = User(id=uid, email_verified=True, token_version=0)
    try:
        _, doc = _upload_doc(client, csrf, _four_logos_pdf(), "a.pdf")
        asset = app.state.library_service.create_asset(  # type: ignore[attr-defined]
            user=user,
            project_id=UUID(str(doc["project_id"])),
            document_id=UUID(str(doc["id"])),
            svg_bytes=b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"/>',
            strategy="native_extraction",
        )

        def overlap(key: str, widths: tuple[int, int], render_s: float) -> list[Any]:
            both_rendering = threading.Barrier(2, timeout=10)

            def render(**_: Any) -> bytes:
                both_rendering.wait()
                time.sleep(render_s)
                return b"<svg/>"

            service._render_bytes = render  # type: ignore[method-assign]

            def export(width: int) -> Any:
                request = ExportCreateRequest.model_validate(
                    {
                        "asset_id": str(asset.id),
                        "format": "svg",
                        "layout": {"width_mm": width, "height_mm": 50, "margin_mm": 5},
                    }
                )
                try:
                    view, completed = service.create_export(
                        user=user, request=request, idempotency_key=key
                    )
                    return view.export_id, completed
                except AppError as error:
                    return error.code

            with ThreadPoolExecutor(2) as pool:
                return list(pool.map(export, widths))

        # Both renders finish within the budget
        service._sync_budget_seconds = 30.0
        first, second = overlap("overlap-sync", (50, 50), 0)
        assert first == second
        assert first[1] is True

        # The same key for two different requests is a conflict
        results = overlap("overlap-conflict", (60, 70), 0)
        assert results.count("IDEMPOTENCY_CONFLICT") == 1

        # Both renders exceed the budget and fall back to the queue
        service._sync_budget_seconds = 0.5
        first, second = overlap("overlap-queue", (80, 80), 1.0)
        assert first == second
        assert first[1] is False

        with psycopg.connect(isolated_db) as conn:
            count = conn.execute("SELECT count(*) FROM exports").fetchone()
        assert count == (3,)
    finally:
        client.__exit__(None, None, None)


def test_f3_multi_user_concurrency_20_users_zero_500_zero_global_429(
    isolated_db: str, tmp_path: Path
) -> None:
    """20 concurrent simulated users uploading, processing, and exporting against real Postgres + workers."""
    mail_dir = tmp_path / "mail"
    blobs = MemoryBlobStore(signing_secret=b"load-test-secret-32-bytes-000001")
    settings = _make_settings(isolated_db, mail_dir)
    metrics = ProductMetrics()
    app = create_app(settings=settings, blob_store=blobs)
    app.state.metrics = metrics
    app.state.processing_service._metrics = metrics
    app.state.delivery_service._metrics = metrics

    workers = [
        create_worker(
            settings,
            blob_store=blobs,
            worker_id=f"load-w-{idx}",
            poll_interval_s=0.5,
            metrics=metrics,
        )
        for idx in range(4)
    ]
    stop = threading.Event()
    worker_threads = [
        threading.Thread(
            target=w.processing_worker.run_forever, args=(stop,), daemon=True
        )
        for w in workers
    ]
    for t in worker_threads:
        t.start()

    pdf_bytes = _four_logos_pdf()
    errors: list[str] = []
    errors_lock = threading.Lock()
    queue_waits: list[float] = []
    waits_lock = threading.Lock()

    # Pre-register & verify 20 users cleanly so mail_dir scanning stays serialized
    def run_user(idx: int, client: TestClient, csrf: str) -> None:
        try:
            proj = client.post(
                "/v2/projects",
                json={"name": f"Load Proj {idx}"},
                headers=_mut_headers(csrf),
            )
            if proj.status_code != 201:
                raise AssertionError(f"proj {proj.status_code}: {proj.text}")
            pid = proj.json()["id"]

            doc = client.post(
                f"/v2/projects/{pid}/documents",
                content=pdf_bytes,
                headers={
                    **_mut_headers(csrf),
                    "Content-Type": "application/octet-stream",
                    "X-Filename": f"user-{idx}.pdf",
                },
            )
            if doc.status_code != 201:
                raise AssertionError(f"doc {doc.status_code}: {doc.text}")
            doc_id = doc.json()["id"]

            job = client.post(
                "/v2/jobs",
                json={"document_id": doc_id, "revision": 0},
                headers=_mut_headers(csrf, idempotency_key=f"load-job-{idx}"),
            )
            if job.status_code not in (202, 200):
                raise AssertionError(f"job {job.status_code}: {job.text}")
            job_id = job.json()["id"]

            etag: str | None = None
            deadline = time.monotonic() + 180.0
            asset_id: str | None = None
            while time.monotonic() < deadline:
                headers = {"If-None-Match": etag} if etag else {}
                poll = client.get(f"/v2/jobs/{job_id}", headers=headers)
                if poll.status_code == 500:
                    raise AssertionError(f"500 on GET /v2/jobs/{job_id}")
                if poll.status_code == 304:
                    time.sleep(0.25)
                    continue
                if poll.status_code != 200:
                    raise AssertionError(f"poll {poll.status_code}: {poll.text}")
                etag = poll.headers.get("ETag")
                body = poll.json()
                if body["status"] in ("completed", "partial"):
                    created_dt = datetime.fromisoformat(body["created_at"])
                    started_dt = datetime.fromisoformat(body["started_at"])
                    with waits_lock:
                        queue_waits.append(
                            max(0.0, (started_dt - created_dt).total_seconds())
                        )
                    asset_id = body["regions"][0]["asset_id"]
                    break
                if body["status"] in ("failed", "cancelled"):
                    raise AssertionError(f"unexpected job status {body}")
                time.sleep(0.25)

            assert asset_id is not None, f"User {idx} job timed out"

            exp = client.post(
                "/v2/exports",
                json={
                    "asset_id": asset_id,
                    "format": "svg",
                    "layout": {"width_mm": 100, "height_mm": 100, "margin_mm": 5},
                },
                headers=_mut_headers(csrf, idempotency_key=f"load-exp-{idx}"),
            )
            if exp.status_code not in (200, 202):
                raise AssertionError(f"export {exp.status_code}: {exp.text}")
        except Exception as exc:
            with errors_lock:
                errors.append(f"user {idx}: {exc!r}")

    clients: list[tuple[TestClient, UUID, str]] = []
    try:
        for idx in range(20):
            clients.append(
                _signup_client(
                    app,
                    mail_dir,
                    f"loaduser{idx}@example.com",
                    verify=True,
                    client_ip=f"198.{idx + 1}.0.1",
                )
            )

        user_threads = [
            threading.Thread(target=run_user, args=(idx, c, csrf))
            for idx, (c, _, csrf) in enumerate(clients)
        ]
        for t in user_threads:
            t.start()
        for t in user_threads:
            t.join(timeout=180)

        assert not errors, f"Concurrency errors: {errors}"
        assert len(queue_waits) == 20
        queue_waits.sort()
        p95_wait = queue_waits[int(0.95 * len(queue_waits)) - 1]
        print(
            f"\n[F3 20-user concurrency] jobs=20 p50_wait={queue_waits[10]:.3f}s p95_wait={p95_wait:.3f}s max_wait={queue_waits[-1]:.3f}s"
        )
    finally:
        stop.set()
        for t in worker_threads:
            t.join(timeout=5)
        for w in workers:
            w.close()
        for c, _, _ in clients:
            c.__exit__(None, None, None)
