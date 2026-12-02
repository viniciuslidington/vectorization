from io import BytesIO
from uuid import uuid4

import pymupdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from logo_vectorization.core import resolve_config
from logo_vectorization.product.api import create_app
from logo_vectorization.product.state import Registry


def workspace(client):
    response = client.post("/v1/workspaces")
    assert response.status_code == 201
    assert response.headers["Cache-Control"] == "no-store"
    return {"Authorization": f"Bearer {response.json()['token']}"}


def upload(client, auth, data):
    return client.post(
        "/v1/documents",
        content=data,
        headers={**auth, "Content-Type": "application/octet-stream"},
    )


def four_logos():
    with pymupdf.open() as source:
        page = source.new_page(width=800, height=220)
        page.draw_rect(page.rect, color=None, fill=(0.1, 0.15, 0.25))
        for index, x in enumerate((45, 230, 415, 600)):
            color = (0.9, 0.4, 0.35) if index % 2 else (0.25, 0.7, 0.45)
            page.draw_rect((x, 54, x + 110, 164), color=None, fill=color)
        return source.tobytes(no_new_id=True)


def draft(region):
    return {key: value for key, value in region.items() if key != "id"}


def test_app01_upload_four_vector_candidates_reads_preview_and_preserves_edit_lineage():
    with TestClient(create_app(), base_url="http://localhost") as client:
        session = client.post("/v1/workspaces").json()
        auth = {"Authorization": f"Bearer {session['token']}"}
        uploaded = upload(client, auth, four_logos())
        assert uploaded.status_code == 201, uploaded.text
        document = uploaded.json()
        (page,) = document["pages"]
        assert document["candidate_count"] == 4
        assert {item["route"] for item in page["strategies"]} == {"native_extraction"}
        png = client.get(page["preview_url"], headers=auth)
        assert png.status_code == 200
        assert png.headers["Content-Type"] == "image/png"
        assert png.headers["X-Content-Type-Options"] == "nosniff"
        with Image.open(BytesIO(png.content)) as image:
            assert image.format == "PNG" and image.width > image.height
        assert (
            client.get(
                page["preview_url"].replace("/0/", "/-1/"), headers=auth
            ).status_code
            == 404
        )

        first, second, third, fourth = document["selection"]["regions"]
        left, top, right, bottom = first["bbox"]
        midpoint = (left + right) / 2
        # Split a region, merge two origins, and change the remaining background.
        regions = [
            {**draft(first), "bbox": [left, top, midpoint, bottom]},
            {**draft(first), "bbox": [midpoint, top, right, bottom], "enabled": False},
            {
                **draft(second),
                "bbox": [
                    second["bbox"][0],
                    min(second["bbox"][1], third["bbox"][1]),
                    third["bbox"][2],
                    max(second["bbox"][3], third["bbox"][3]),
                ],
                "origin_ids": [*second["origin_ids"], *third["origin_ids"]],
            },
            {**draft(fourth), "background": "transparent"},
        ]
        url = f"/v1/documents/{document['id']}"
        payload = {"expected_revision": 0, "regions": regions}
        response = client.put(url + "/selection", json=payload, headers=auth)
        assert response.status_code == 200, response.text
        updated = response.json()
        assert updated["revision"] == 1
        assert updated["actor"] == session["workspace_id"]
        assert document["selection"]["actor"] is None
        assert [item["enabled"] for item in updated["regions"]] == [
            True,
            False,
            True,
            True,
        ]
        assert updated["regions"][3]["id"] == fourth["id"]
        assert len({item["id"] for item in updated["regions"]}) == 4

        current = client.get(url, headers=auth).json()
        assert current["pages"] == document["pages"]
        assert current["selection"] == updated
        assert (
            client.put(url + "/selection", json=payload, headers=auth).status_code
            == 409
        )
        invalid = {
            "expected_revision": 1,
            "regions": [{**draft(first), "page_index": 99}],
        }
        assert (
            client.put(url + "/selection", json=invalid, headers=auth).status_code
            == 422
        )
        assert client.get(url, headers=auth).json()["selection"] == updated


def test_app04_foreign_resources_are_indistinguishable_and_revoke_removes_access():
    with TestClient(create_app(), base_url="http://localhost") as client:
        first, second = workspace(client), workspace(client)
        document = upload(client, first, four_logos()).json()
        own_url = f"/v1/documents/{document['id']}"
        missing = client.get(f"/v1/documents/{uuid4()}", headers=second)
        foreign = client.get(own_url, headers=second)
        assert missing.status_code == foreign.status_code == 404
        assert missing.json() == foreign.json()
        assert (
            client.get(document["pages"][0]["preview_url"], headers=second).status_code
            == 404
        )
        assert (
            client.put(
                own_url + "/selection",
                json={"expected_revision": 0, "regions": []},
                headers=second,
            ).status_code
            == 404
        )
        assert client.delete(own_url, headers=second).status_code == 404
        assert client.get(own_url).status_code == 401
        assert client.delete("/v1/workspace", headers=first).status_code == 204
        assert client.get(own_url, headers=first).status_code == 401
        assert client.get(own_url, headers=second).status_code == 404


def test_app04_capacity_expiry_and_document_deletion_release_a_slot():
    time = 0.0
    registry = Registry(
        ttl_seconds=10, clock=lambda: time, max_workspaces=1, max_documents=1
    )
    with TestClient(
        create_app(registry=registry), base_url="http://localhost"
    ) as client:
        auth = workspace(client)
        assert client.post("/v1/workspaces").status_code == 429
        data = four_logos()
        document = upload(client, auth, data).json()
        assert upload(client, auth, data).status_code == 429
        assert (
            client.delete(f"/v1/documents/{document['id']}", headers=auth).status_code
            == 204
        )
        assert upload(client, auth, data).status_code == 201
        time = 11.0
        assert (
            client.get(f"/v1/documents/{document['id']}", headers=auth).status_code
            == 401
        )
        assert workspace(client) != auth


def test_sec01_upload_checks_magic_type_and_stream_budgets():
    with TestClient(
        create_app(config=resolve_config({"limits.max_input_bytes": 32})),
        base_url="http://localhost",
    ) as client:
        auth = workspace(client)
        malformed = upload(client, auth, b"%PDF-1.7\n")
        assert malformed.status_code == 422
        failure = malformed.json()["error"]
        assert failure["code"] == "INVALID_INPUT"
        assert "%PDF" not in malformed.text
        assert upload(client, auth, b"x" * 33).status_code == 413

        def chunks():
            yield b"a" * 16
            yield b"b" * 17

        streamed = upload(client, auth, chunks())
        assert streamed.status_code == 413
        assert (
            client.post(
                "/v1/documents", headers=auth, json={"path": "/private/input.pdf"}
            ).status_code
            == 415
        )


def test_sec03_host_and_same_origin_checks_protect_workspace_bootstrap():
    with TestClient(create_app(), base_url="http://localhost") as client:
        assert (
            client.post(
                "/v1/workspaces", headers={"Origin": "https://example.invalid"}
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/v1/workspaces", headers={"Host": "example.invalid"}
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/v1/workspaces", headers={"Origin": "http://localhost"}
            ).status_code
            == 201
        )


def test_sec01_store_limit_preserves_previous_bytes_after_rejection():
    import pytest

    from logo_vectorization.core import ArtifactRef, ErrorCode, StageError, digest_bytes
    from logo_vectorization.ingestion import MemoryArtifactStore

    store = MemoryArtifactStore(max_resident_bytes=3)
    tiny = ArtifactRef(
        key="test/first", content_type="image/png", sha256=digest_bytes(b"12")
    )
    other = ArtifactRef(
        key="test/other", content_type="image/png", sha256=digest_bytes(b"34")
    )
    store.publish({tiny: b"12"})
    store.publish({tiny: b"12"})
    with pytest.raises(StageError) as raised:
        store.publish({other: b"34"})
    assert raised.value.issue.code == ErrorCode.LIMIT_EXCEEDED
    assert store.resolve(tiny) == b"12"
    with pytest.raises(StageError):
        store.resolve(other)


def test_app03_openapi_describes_bounded_selection_and_custom_validation_errors():
    with TestClient(create_app(), base_url="http://localhost") as client:
        spec = client.get("/openapi.json").json()
        edit = spec["paths"]["/v1/documents/{identifier}/selection"]["put"]
        assert edit["requestBody"]["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/SelectionWrite",
        }
        assert edit["responses"]["422"]["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/ErrorEnvelope",
        }
        assert (
            spec["components"]["schemas"]["SelectionWrite"]["properties"]["regions"][
                "maxItems"
            ]
            == 256
        )
        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        asset_path = "/v1/jobs/{identifier}/assets/{region_id}"
        [outline] = [
            parameter
            for parameter in spec["paths"][asset_path]["get"]["parameters"]
            if parameter["name"] == "outline"
        ]
        assert outline["schema"]["enum"] == ["none", "white", "black"]
        schemas = spec["components"]["schemas"]
        assert schemas["PrintRequest"]["properties"]["outline"]["default"] == "none"
        assert schemas["OutlineStyle"]["enum"] == outline["schema"]["enum"]


def test_sec03_unexpected_adapter_errors_return_only_public_diagnostics(monkeypatch):
    from logo_vectorization.product import inspection

    def fail(*args):
        raise RuntimeError("private source contents")

    monkeypatch.setattr(inspection, "inspect_document", fail)
    with TestClient(create_app(), base_url="http://localhost") as client:
        response = upload(client, workspace(client), b"input")
        assert response.status_code == 500
        assert response.json()["error"]["code"] == "INTERNAL_ERROR"
        assert "private source contents" not in response.text
        assert response.headers["Cache-Control"] == "no-store"


def test_sec01_detection_preserves_a_mask_storage_limit_error():
    from PIL import ImageDraw

    from logo_vectorization.core import ErrorCode, Issue, Scope, Stage, StageError
    from logo_vectorization.detection import BaselineDetector
    from logo_vectorization.ingestion import IngestionParser, MemoryArtifactStore

    store = MemoryArtifactStore()
    canvas = Image.new("RGBA", (120, 100))
    ImageDraw.Draw(canvas).rectangle((25, 22, 90, 78), fill="#113399")
    raw = BytesIO()
    canvas.save(raw, format="PNG")
    config = resolve_config()
    doc = IngestionParser(store).parse_document(
        store.add_source(raw.getvalue(), config=config), config
    )

    class FullStore:
        def resolve(self, reference):
            return store.resolve(reference)

        def publish(self, artifacts):
            raise StageError(
                Issue.create(ErrorCode.LIMIT_EXCEEDED, Scope.DOCUMENT, Stage.INGESTION)
            )

    result = BaselineDetector(FullStore()).detect_logos(doc.pages[0], config)
    assert result.status.value == "failed"
    assert [issue.code for issue in result.issues] == [ErrorCode.LIMIT_EXCEEDED]


def start_job(client, auth, document_id, revision, token="first-request"):
    return client.post(
        f"/v1/documents/{document_id}/jobs",
        json={"selection_revision": revision},
        headers={**auth, "Idempotency-Key": token},
    )


def await_job(client, auth, identifier):
    from time import monotonic, sleep

    deadline = monotonic() + 20
    while monotonic() < deadline:
        response = client.get(f"/v1/jobs/{identifier}", headers=auth)
        assert response.status_code == 200, response.text
        job = response.json()
        if job["status"] not in {"queued", "running"}:
            return job
        sleep(0.03)
    raise AssertionError("job did not complete in its test window")


def test_confirming_the_only_raster_candidate_keeps_its_bounds_and_enables_processing():
    from PIL import ImageDraw

    image = Image.new("RGB", (180, 160), "white")
    draw = ImageDraw.Draw(image)
    draw.line((0, 0, 179, 159), width=3, fill="black")
    draw.line((179, 0, 0, 159), width=3, fill="black")
    png = BytesIO()
    image.save(png, format="PNG")
    with TestClient(create_app(), base_url="http://localhost") as client:
        auth = workspace(client)
        document = upload(client, auth, png.getvalue()).json()
        (original,) = document["pages"][0]["detection"]["instances"]
        (region,) = document["selection"]["regions"]
        assert original["status"] == "needs_review"
        assert not region["enabled"]
        selection_url = f"/v1/documents/{document['id']}/selection"
        confirmation = dict(draft(region), confirmed=True, enabled=True)
        rejected = client.put(
            selection_url,
            json={
                "expected_revision": 0,
                "regions": [dict(confirmation, bbox=[0.1, 0.1, 0.9, 0.9])],
            },
            headers=auth,
        )
        assert rejected.status_code == 422
        assert rejected.json()["error"]["code"] == "INVALID_SELECTION"
        saved = client.put(
            selection_url,
            json={"expected_revision": 0, "regions": [confirmation]},
            headers=auth,
        )
        assert saved.status_code == 200, saved.text
        selection = saved.json()
        assert selection["regions"] == [dict(region, confirmed=True, enabled=True)]
        created = start_job(client, auth, document["id"], selection["revision"])
        job = await_job(client, auth, created.json()["id"])
        assert job["status"] == "completed", job
        assert job["regions"][0]["asset_url"]
        current = client.get(f"/v1/documents/{document['id']}", headers=auth).json()
        assert current["pages"][0]["detection"]["instances"] == [original]


def test_app02_adjusted_subset_produces_only_selected_approved_assets_and_bundle():
    import hashlib
    import json
    from zipfile import ZipFile

    with TestClient(create_app(), base_url="http://localhost") as client:
        auth, other = workspace(client), workspace(client)
        document = upload(client, auth, four_logos()).json()
        regions = [draft(region) for region in document["selection"]["regions"]]
        regions[0]["bbox"][0] -= 0.008
        regions[1]["enabled"] = False
        regions[3]["enabled"] = False
        selection_response = client.put(
            f"/v1/documents/{document['id']}/selection",
            json={"expected_revision": 0, "regions": regions},
            headers=auth,
        )
        assert selection_response.status_code == 200
        selection = selection_response.json()
        created = start_job(client, auth, document["id"], 1)
        assert created.status_code == 202, created.text
        assert created.json()["status"] == "queued"
        job_id = created.json()["id"]
        repeated = start_job(client, auth, document["id"], 1)
        assert repeated.json()["id"] == job_id
        assert start_job(client, auth, document["id"], 0).status_code == 409
        assert start_job(client, other, document["id"], 1).status_code == 404

        job = await_job(client, auth, job_id)
        assert job["status"] == "completed", job
        assert job["total"] == job["finished"] == 2
        assert all(
            len(item["effective_config_digest"]) == 64 for item in job["regions"]
        )
        assert (
            job["regions"][0]["effective_config_digest"]
            != job["regions"][1]["effective_config_digest"]
        )
        assert [item["region_id"] for item in job["regions"]] == [
            region["id"] for region in selection["regions"] if region["enabled"]
        ]
        assert client.get(f"/v1/jobs/{job_id}", headers=other).status_code == 404
        bundle = client.get(job["bundle_url"], headers=auth)
        assert bundle.status_code == 200
        assert client.get(job["bundle_url"], headers=other).status_code == 404
        pdf = client.get(job["pdf_url"], headers=auth)
        assert pdf.status_code == 200, pdf.text
        assert pdf.headers["Content-Type"] == "application/pdf"
        assert client.get(job["pdf_url"], headers=other).status_code == 404
        with pymupdf.open(stream=pdf.content, filetype="pdf") as pages:
            assert len(pages) == 2
            for page in pages:
                assert page.rect.width * 25.4 / 72 == pytest.approx(210, abs=0.01)
                assert page.rect.height * 25.4 / 72 == pytest.approx(297, abs=0.01)
                assert page.get_drawings() and not page.get_images()
        for params in ({"width_mm": 10}, {"width_mm": 9, "height_mm": 100}):
            invalid = client.get(job["pdf_url"], headers=auth, params=params)
            assert invalid.status_code == 422
        custom = client.get(
            job["pdf_url"], headers=auth, params={"width_mm": 25, "height_mm": 10}
        )
        assert custom.status_code == 200, custom.text
        with pymupdf.open(stream=custom.content, filetype="pdf") as pages:
            assert len(pages) == 2
            for page in pages:
                assert page.rect.width * 25.4 / 72 == pytest.approx(25, abs=0.01)
                assert page.rect.height * 25.4 / 72 == pytest.approx(10, abs=0.01)
                assert page.get_drawings()
        with ZipFile(BytesIO(bundle.content)) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            assert manifest["selection"] == selection
            assert len(archive.namelist()) == 3
            for item, artifact in zip(job["regions"], manifest["assets"], strict=True):
                assert item["outcome"]["report"]["status"] == "passed"
                svg = client.get(item["asset_url"], headers=auth)
                assert svg.headers["Content-Type"] == "image/svg+xml"
                assert svg.content == archive.read(artifact["file"])
                assert hashlib.sha256(svg.content).hexdigest() == artifact["sha256"]
                assert client.get(item["asset_url"], headers=other).status_code == 404
        assert (
            client.delete(f"/v1/documents/{document['id']}", headers=auth).status_code
            == 204
        )
        assert client.get(job["bundle_url"], headers=auth).status_code == 404
        assert client.get(job["pdf_url"], headers=auth).status_code == 404


def test_app02_bisected_native_paint_requires_review_and_preserves_other_region():
    with TestClient(create_app(), base_url="http://localhost") as client:
        auth = workspace(client)
        document = upload(client, auth, four_logos()).json()
        first, second, *_ = document["selection"]["regions"]
        left, top, right, bottom = first["bbox"]
        regions = [
            {**draft(first), "bbox": [left, top, (left + right) / 2, bottom]},
            draft(second),
        ]
        response = client.put(
            f"/v1/documents/{document['id']}/selection",
            json={"expected_revision": 0, "regions": regions},
            headers=auth,
        )
        assert response.status_code == 200
        created = start_job(client, auth, document["id"], 1)
        job = await_job(client, auth, created.json()["id"])
        assert job["status"] == "partial", job
        review, passed = job["regions"]
        assert review["outcome"]["status"] == "needs_review"
        assert review["asset_url"] is None
        assert passed["outcome"]["status"] == "approved"
        assert client.get(passed["asset_url"], headers=auth).status_code == 200


def test_app04_cancellation_and_snapshot_have_independent_lifecycle(monkeypatch):
    from threading import Event

    from logo_vectorization.product import job_model

    entered, release = Event(), Event()
    original = job_model.process_region

    def paused(*args):
        entered.set()
        assert release.wait(15)
        return original(*args)

    monkeypatch.setattr(job_model, "process_region", paused)
    with TestClient(create_app(), base_url="http://localhost") as client:
        auth = workspace(client)
        document = upload(client, auth, four_logos()).json()
        try:
            created = start_job(client, auth, document["id"], 0)
            job_id = created.json()["id"]
            assert entered.wait(3)
            running = client.get(f"/v1/jobs/{job_id}", headers=auth).json()
            assert running["status"] == "running"
            client.put(
                f"/v1/documents/{document['id']}/selection",
                json={"expected_revision": 0, "regions": []},
                headers=auth,
            ).raise_for_status()
            retry = start_job(client, auth, document["id"], 0)
            assert retry.json()["id"] == job_id and retry.json()["total"] == 4
            cancelled = client.post(f"/v1/jobs/{job_id}/cancel", headers=auth).json()
            assert cancelled["status"] == "cancelled"
            assert cancelled["bundle_url"] is None
            assert (
                client.get(f"/v1/jobs/{job_id}/bundle", headers=auth).status_code == 404
            )
            assert client.delete(f"/v1/jobs/{job_id}", headers=auth).status_code == 204
            assert client.get(f"/v1/jobs/{job_id}", headers=auth).status_code == 404
        finally:
            release.set()


def test_app02_merge_uses_only_paint_owned_by_the_named_origins():
    with TestClient(create_app(), base_url="http://localhost") as client:
        auth = workspace(client)
        document = upload(client, auth, four_logos()).json()
        first, second, *_ = document["selection"]["regions"]
        a, b = first["bbox"], second["bbox"]
        combined = {
            **draft(first),
            "bbox": [a[0], min(a[1], b[1]), b[2], max(a[3], b[3])],
            "origin_ids": [*first["origin_ids"], *second["origin_ids"]],
        }
        response = client.put(
            f"/v1/documents/{document['id']}/selection",
            json={"expected_revision": 0, "regions": [combined]},
            headers=auth,
        )
        assert response.status_code == 200
        created = start_job(client, auth, document["id"], 1)
        job = await_job(client, auth, created.json()["id"])
        assert job["status"] == "completed", job
        (region,) = job["regions"]
        original = document["pages"][0]["detection"]["instances"]
        expected = {key for item in original[:2] for key in item["component_ids"]}
        unrelated = {key for item in original[2:] for key in item["component_ids"]}
        actual = set(region["outcome"]["asset"]["source_component_ids"])
        assert expected <= actual
        assert not actual & unrelated


def test_app04_removing_a_queued_job_frees_capacity_while_a_worker_is_running(
    monkeypatch,
):
    from threading import Event

    from logo_vectorization.product import job_model

    entered, release = Event(), Event()
    original = job_model.process_region

    def pause(*args):
        entered.set()
        assert release.wait(20)
        return original(*args)

    monkeypatch.setattr(job_model, "process_region", pause)
    with TestClient(create_app(), base_url="http://localhost") as client:
        a, b = workspace(client), workspace(client)
        first, second = (
            upload(client, a, four_logos()).json(),
            upload(client, b, four_logos()).json(),
        )
        every_job = []
        try:
            running = start_job(client, a, first["id"], 0, "active").json()["id"]
            every_job.append((a, running))
            assert entered.wait(3)
            for index in range(3):
                response = start_job(client, b, second["id"], 0, f"pending-{index}")
                assert response.status_code == 202
                every_job.append((b, response.json()["id"]))
            assert start_job(client, a, first["id"], 0, "retry").status_code == 429
            retired = every_job[1][1]
            assert (
                client.post(f"/v1/jobs/{retired}/cancel", headers=b).json()["status"]
                == "cancelled"
            )
            response = start_job(client, a, first["id"], 0, "retry")
            assert response.status_code == 202
            every_job.append((a, response.json()["id"]))
        finally:
            for headers, identifier in every_job:
                client.delete(f"/v1/jobs/{identifier}", headers=headers)
            release.set()


def test_app02_edited_transparent_raster_rebuilds_the_crop():
    from PIL import ImageDraw

    with TestClient(create_app(), base_url="http://localhost") as client:
        auth = workspace(client)
        image = Image.new("RGBA", (120, 120))
        draw = ImageDraw.Draw(image)
        draw.rectangle((24, 24, 95, 95), fill="#435698")
        draw.rectangle((45, 45, 74, 74), fill=(0, 0, 0, 0))
        stream = BytesIO()
        image.save(stream, format="PNG")
        document = upload(client, auth, stream.getvalue()).json()
        (original,) = document["selection"]["regions"]
        region = {
            **draft(original),
            "bbox": [20 / 120, 20 / 120, 100 / 120, 100 / 120],
            "background": "transparent",
        }
        response = client.put(
            f"/v1/documents/{document['id']}/selection",
            json={"expected_revision": 0, "regions": [region]},
            headers=auth,
        )
        assert response.status_code == 200
        job = await_job(
            client, auth, start_job(client, auth, document["id"], 1).json()["id"]
        )
        assert job["status"] == "completed", job
        (processed,) = job["regions"]
        assert processed["outcome"]["asset"]["strategy"] == "raster_tracing"
        assert processed["outcome"]["asset"]["view_box"] == [0, 0, 80, 80]
        assert processed["asset_url"] is not None


def test_app02_transparent_native_pdf_exports_without_the_page_backdrop():
    from xml.etree import ElementTree

    from logo_vectorization.evaluation._svg import render_svg

    with pymupdf.open() as pdf:
        source = pdf.new_page(width=240, height=160)
        source.draw_rect(source.rect, color=None, fill=(0, 0, 0))
        ring = source.new_shape()
        ring.draw_rect((70, 30, 170, 130))
        ring.draw_rect((95, 55, 145, 105))
        ring.finish(color=None, fill=(1, 0, 0), even_odd=True)
        ring.commit()
        source.draw_rect((77, 67, 89, 93), color=None, fill=(0, 0, 0))
        data = pdf.tobytes()

    with TestClient(create_app(), base_url="http://localhost") as client:
        auth = workspace(client)
        document = upload(client, auth, data).json()
        (region,) = document["selection"]["regions"]
        selection = client.put(
            f"/v1/documents/{document['id']}/selection",
            json={
                "expected_revision": 0,
                "regions": [dict(draft(region), background="transparent")],
            },
            headers=auth,
        )
        assert selection.status_code == 200, selection.text
        job = await_job(
            client, auth, start_job(client, auth, document["id"], 1).json()["id"]
        )
        (processed,) = job["regions"]
        assert processed["outcome"]["status"] == "approved", processed["outcome"]
        asset = client.get(processed["asset_url"], headers=auth)
        assert asset.status_code == 200
        svg = render_svg(ElementTree.fromstring(asset.content), (100, 100))
        png = client.post(
            processed["asset_url"] + "/print",
            headers=auth,
            json={"width_mm": 50, "height_mm": 50, "dpi": 150, "format": "png"},
        )
        assert png.status_code == 200
        with Image.open(BytesIO(png.content)) as printed:
            for image in (svg.convert("RGBA"), printed.convert("RGBA")):
                w, h = image.size
                assert image.getpixel((w // 2, h // 2))[3] == 0
                assert image.getpixel((w // 6, h // 2)) == (0, 0, 0, 255)
                assert image.getpixel((w // 2, h // 6)) == (255, 0, 0, 255)


def test_print_requires_an_owned_approved_asset_and_valid_dimensions():
    with TestClient(create_app(), base_url="http://localhost") as client:
        owner, outsider = workspace(client), workspace(client)
        document = upload(client, owner, four_logos()).json()
        identifier = document["id"]
        regions = [
            {**draft(region), "enabled": index == 0}
            for index, region in enumerate(document["selection"]["regions"])
        ]
        updated = client.put(
            f"/v1/documents/{identifier}/selection",
            json={"expected_revision": 0, "regions": regions},
            headers=owner,
        ).json()
        job = await_job(
            client,
            owner,
            start_job(client, owner, identifier, updated["revision"]).json()["id"],
        )
        (result,) = job["regions"]
        asset = result["asset_url"]
        assert asset is not None
        endpoint = f"{asset}/print"
        layout = {"width_mm": 400, "height_mm": 600, "format": "pdf"}
        assert client.post(endpoint, json=layout, headers=outsider).status_code == 404
        assert (
            client.post(
                f"/v1/jobs/{job['id']}/assets/{uuid4()}/print",
                json=layout,
                headers=owner,
            ).status_code
            == 404
        )
        margin = client.post(endpoint, json={**layout, "margin_mm": 200}, headers=owner)
        assert margin.status_code == 422
        oversized = client.post(
            endpoint, json={**layout, "width_mm": 1000, "format": "png"}, headers=owner
        )
        assert oversized.status_code == 422
        assert oversized.json()["error"]["code"] == "LIMIT_EXCEEDED"
        response = client.post(
            endpoint, json={**layout, "margin_mm": 10}, headers=owner
        )
        assert response.status_code == 200, response.text
        assert response.headers["Content-Type"] == "application/pdf"
        with pymupdf.open(stream=response.content, filetype="pdf") as export:
            page = export[0]
            assert abs(page.rect.width * 25.4 / 72 - 400) < 0.01
            assert abs(page.rect.height * 25.4 / 72 - 600) < 0.01
            assert page.get_drawings() and not page.get_images()
            pixels = page.get_pixmap(matrix=pymupdf.Matrix(0.1, 0.1), alpha=True)
            assert pixels.pixel(0, 0)[3] == 0
            assert pixels.pixel(pixels.width // 2, pixels.height // 2)[3] == 255
        png = client.post(
            endpoint, json={**layout, "format": "png", "dpi": 150}, headers=owner
        )
        assert png.status_code == 200, png.text
        assert png.headers["Content-Type"] == "image/png"
        with Image.open(BytesIO(png.content)) as image:
            assert image.size == (2362, 3543)
            assert all(abs(dpi - 150) < 0.02 for dpi in image.info["dpi"])
        high_resolution = client.post(
            endpoint,
            json={"width_mm": 30, "height_mm": 50, "format": "png", "dpi": 600},
            headers=owner,
        )
        assert high_resolution.status_code == 200, high_resolution.text
        with Image.open(BytesIO(high_resolution.content)) as image:
            assert image.size == (709, 1181)
            assert all(abs(dpi - 600) < 0.02 for dpi in image.info["dpi"])
            assert image.getpixel((0, 0))[3] == 0
        oversized_high_resolution = client.post(
            endpoint,
            json={"width_mm": 650, "height_mm": 600, "format": "png", "dpi": 600},
            headers=owner,
        )
        assert oversized_high_resolution.status_code == 422
        assert oversized_high_resolution.json()["error"]["code"] == "LIMIT_EXCEEDED"
        assert client.delete(f"/v1/jobs/{job['id']}", headers=owner).status_code == 204
        assert client.post(endpoint, json=layout, headers=owner).status_code == 404


def test_outlined_asset_formats_compatibility_and_ownership(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from hashlib import sha256
    from threading import Event
    from xml.etree import ElementTree as ET
    from zipfile import ZipFile

    from logo_vectorization.evaluation._svg import render_svg
    from logo_vectorization.product import printing

    def archive_files(response):
        assert response.status_code == 200
        with ZipFile(BytesIO(response.content)) as archive:
            return {name: archive.read(name) for name in archive.namelist()}

    with TestClient(create_app(), base_url="http://localhost") as client:
        owner, outsider = workspace(client), workspace(client)
        document = upload(client, owner, four_logos()).json()
        document_path = f"/v1/documents/{document['id']}"
        regions = [
            {**draft(region), "enabled": index == 0}
            for index, region in enumerate(document["selection"]["regions"])
        ]
        selection = client.put(
            f"{document_path}/selection",
            json={"expected_revision": 0, "regions": regions},
            headers=owner,
        ).json()
        created = start_job(client, owner, document["id"], selection["revision"])
        job = await_job(client, owner, created.json()["id"])
        assert job["status"] == "completed", job
        (result,) = job["regions"]
        asset = result["asset_url"]
        print_path = asset + "/print"
        layout = {"width_mm": 50, "height_mm": 45, "margin_mm": 5, "dpi": 150}
        approved = client.get(asset, headers=owner)
        assert approved.status_code == 200
        digest = result["outcome"]["asset"]["svg"]["sha256"]
        assert sha256(approved.content).hexdigest() == digest
        baseline_bundle = archive_files(client.get(job["bundle_url"], headers=owner))
        explicit_default = client.get(f"{asset}?outline=none", headers=owner)
        assert explicit_default.content == approved.content
        assert (
            explicit_default.headers["Content-Disposition"]
            == approved.headers["Content-Disposition"]
        )
        legacy = client.post(
            print_path, json={**layout, "format": "png"}, headers=owner
        )
        default = client.post(
            print_path,
            json={**layout, "format": "png", "outline": "none"},
            headers=owner,
        )
        assert legacy.status_code == default.status_code == 200
        assert legacy.content == default.content

        for args in ("outline=sepia", "outline=", "outline=black&outline=white"):
            invalid = client.get(f"{asset}?{args}", headers=owner)
            assert (invalid.status_code, invalid.json()["error"]["code"]) == (
                422,
                "INVALID_REQUEST",
            )
        invalid_print = client.post(
            print_path,
            json={**layout, "format": "pdf", "outline": "sepia"},
            headers=owner,
        )
        assert invalid_print.status_code == 422
        assert invalid_print.json()["error"]["code"] == "INVALID_REQUEST"
        assert client.get(f"{asset}?outline=white", headers=outsider).status_code == 404
        assert (
            client.get(
                f"/v1/jobs/{job['id']}/assets/{uuid4()}?outline=white", headers=owner
            ).status_code
            == 404
        )
        assert (
            client.post(
                print_path,
                json={**layout, "format": "pdf", "outline": "white"},
                headers=outsider,
            ).status_code
            == 404
        )

        for color, label, rgb in (("white", "branco", 255), ("black", "preto", 0)):
            border = (rgb, rgb, rgb, 255)
            outlined = client.get(f"{asset}?outline={color}", headers=owner)
            assert outlined.status_code == 200, outlined.text
            assert outlined.headers["Content-Type"] == "image/svg+xml"
            assert outlined.headers["Cache-Control"] == "no-store"
            assert (
                outlined.headers["Content-Security-Policy"]
                == "sandbox; default-src 'none'"
            )
            assert outlined.headers["Content-Disposition"].endswith(
                f'-contorno-{label}.svg"'
            )
            root = ET.fromstring(outlined.content)
            raw = render_svg(root, (512, 512))
            assert raw.getpixel((256, 5)) == border
            assert raw.getpixel((0, 0))[3] == 0
            for format, media in (
                ("pdf", "application/pdf"),
                ("png", "image/png"),
                ("svg", "image/svg+xml"),
            ):
                response = client.post(
                    print_path,
                    json={**layout, "format": format, "outline": color},
                    headers=owner,
                )
                assert response.status_code == 200, response.text
                assert response.headers["Content-Type"] == media
                assert response.headers["Content-Disposition"].endswith(
                    f'50x45mm-contorno-{label}.{format}"'
                )
                if format == "pdf":
                    with pymupdf.open(stream=response.content, filetype="pdf") as pdf:
                        page = pdf[0]
                        assert (
                            page.rect.width * 25.4 / 72,
                            page.rect.height * 25.4 / 72,
                        ) == pytest.approx((50, 45), abs=0.01)
                        assert page.get_drawings() and not page.get_images()
                        pixmap = page.get_pixmap(
                            matrix=pymupdf.Matrix(4, 4), alpha=True
                        )
                        rendered = Image.frombytes(
                            "RGBA", (pixmap.width, pixmap.height), pixmap.samples
                        )
                elif format == "png":
                    rendered = Image.open(BytesIO(response.content))
                    assert rendered.size == (295, 266)
                    assert rendered.info["dpi"] == pytest.approx((150, 150), abs=0.02)
                else:
                    sheet = ET.fromstring(response.content)
                    assert (sheet.get("width"), sheet.get("height")) == ("50mm", "45mm")
                    rendered = render_svg(sheet, (500, 450))
                center = rendered.width // 2
                assert (
                    rendered.getpixel((center, int(rendered.height * 4 / 45)))[3] == 0
                )
                assert (
                    rendered.getpixel((center, int(rendered.height * 5.35 / 45)))
                    == border
                )
                assert rendered.getpixel(
                    (center, rendered.height // 2)
                ) == pytest.approx(raw.getpixel((256, 256)), abs=1)

        assert client.get(asset, headers=owner).content == approved.content
        assert client.get(f"/v1/jobs/{job['id']}", headers=owner).json() == job
        assert client.get(document_path, headers=owner).json()["selection"] == selection
        assert (
            archive_files(client.get(job["bundle_url"], headers=owner))
            == baseline_bundle
        )

        started, release = Event(), Event()
        real_run = printing.run

        def hold_slot(*args, **kwargs):
            started.set()
            assert release.wait(timeout=5)
            return real_run(*args, **kwargs)

        with (
            monkeypatch.context() as replace,
            ThreadPoolExecutor(max_workers=1) as pool,
        ):
            replace.setattr(printing, "run", hold_slot)
            pending = pool.submit(client.get, f"{asset}?outline=white", headers=owner)
            try:
                assert started.wait(timeout=5)
                competing = client.get(f"{asset}?outline=black", headers=owner)
                assert competing.status_code == 409
                assert competing.json()["error"]["code"] == "CAPACITY"
                assert (
                    client.post(
                        print_path, json={**layout, "format": "svg"}, headers=owner
                    ).status_code
                    == 409
                )
                assert client.get(asset, headers=owner).content == approved.content
                assert (
                    client.delete(f"/v1/jobs/{job['id']}", headers=owner).status_code
                    == 204
                )
            finally:
                release.set()
            assert pending.result(timeout=10).status_code == 404


def test_app02_can_deliver_an_svg_larger_than_the_source_byte_limit():
    from PIL import ImageDraw

    image = Image.new("RGBA", (120, 120))
    draw = ImageDraw.Draw(image)
    draw.polygon(((60, 18), (102, 60), (60, 102), (18, 60)), fill="#435698")
    draw.polygon(((60, 39), (81, 60), (60, 81), (39, 60)), fill=(0, 0, 0, 0))
    stream = BytesIO()
    image.save(stream, format="PNG")
    original = stream.getvalue()
    config = resolve_config({"limits.max_input_bytes": len(original)})
    with TestClient(create_app(config=config), base_url="http://localhost") as client:
        auth = workspace(client)
        response = upload(client, auth, original)
        assert response.status_code == 201, response.text
        document = response.json()
        started = start_job(client, auth, document["id"], 0)
        assert started.status_code == 202, started.text
        job = await_job(client, auth, started.json()["id"])
        assert job["status"] == "completed", job
        (processed,) = job["regions"]
        asset = client.get(processed["asset_url"], headers=auth)
        assert asset.status_code == 200
        assert len(asset.content) > len(original)


@pytest.mark.parametrize("background", ["preserve", "transparent"])
def test_app02_detected_raster_frame_is_selected_and_processed_without_padding(
    background,
):
    from hashlib import sha256
    from xml.etree import ElementTree as ET

    from PIL import ImageDraw

    from logo_vectorization.evaluation._svg import render_svg

    image = Image.new("RGB", (300, 400), "white")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((10, 12, 289, 387), radius=22, outline="black", width=7)
    draw.rectangle((76, 145, 218, 240), fill="black")
    draw.line((0, 0, 299, 0), fill="black")
    png = BytesIO()
    image.save(png, format="PNG")
    with TestClient(create_app(), base_url="http://localhost") as client:
        auth = workspace(client)
        response = upload(client, auth, png.getvalue())
        assert response.status_code == 201, response.text
        document = response.json()
        (region,) = document["selection"]["regions"]
        assert region["enabled"]
        assert region["bbox"] == pytest.approx(
            [10 / 300, 12 / 400, 290 / 300, 388 / 400]
        )
        selection = client.put(
            f"/v1/documents/{document['id']}/selection",
            json={
                "expected_revision": 0,
                "regions": [dict(draft(region), background=background)],
            },
            headers=auth,
        )
        assert selection.status_code == 200, selection.text
        job = await_job(
            client,
            auth,
            start_job(
                client, auth, document["id"], selection.json()["revision"]
            ).json()["id"],
        )
        (processed,) = job["regions"]
        assert processed["outcome"]["asset"]["view_box"] == pytest.approx(
            [0, 0, 280, 376]
        )
        asset = client.get(processed["asset_url"], headers=auth)
        assert asset.status_code == 200
        assert (
            processed["outcome"]["asset"]["svg"]["sha256"]
            == sha256(asset.content).hexdigest()
        )
        layout = {"width_mm": 70, "height_mm": 94, "dpi": 150}
        endpoint = processed["asset_url"] + "/print"
        sized = client.post(endpoint, headers=auth, json={**layout, "format": "svg"})
        assert sized.status_code == 200, sized.text
        assert sized.headers["Content-Type"] == "image/svg+xml"
        root = ET.fromstring(sized.content)
        assert (root.get("width"), root.get("height")) == ("70mm", "94mm")
        png = client.post(endpoint, headers=auth, json={**layout, "format": "png"})
        assert png.status_code == 200
        with Image.open(BytesIO(png.content)) as printed:
            for rendered in (
                render_svg(ET.fromstring(asset.content), (280, 376)),
                render_svg(root, (280, 376)),
                printed.convert("RGBA"),
            ):
                w, h = rendered.size
                assert all(
                    rendered.getpixel((x, y))[3] == 0
                    for x in (2, w - 3)
                    for y in (2, h - 3)
                )
                assert rendered.getpixel((w // 2, h // 5)) == (255, 255, 255, 255)
                assert rendered.getpixel((w // 2, h // 2)) == (0, 0, 0, 255)
        outlined = client.get(f"{processed['asset_url']}?outline=white", headers=auth)
        assert outlined.status_code == 200, outlined.text
        variant = ET.fromstring(outlined.content)
        x, y, width, height = map(float, variant.get("viewBox").split())
        assert x < 0 and y < 0 and width > 280 and height > 376
        drawn = render_svg(variant, (580, 780))

        def sample(px, py):
            return drawn.getpixel(
                (
                    int((px - x) / width * drawn.width),
                    int((py - y) / height * drawn.height),
                )
            )

        assert sample(140, -2) == (255, 255, 255, 255)
        assert sample(1, 1)[3] == 0
        assert sample(140, 188) == (0, 0, 0, 255)


def test_app02_expanding_opaque_raster_retains_its_unchanged_foreground_mask():
    import pytest
    from PIL import ImageDraw

    with TestClient(create_app(), base_url="http://localhost") as client:
        auth = workspace(client)
        image = Image.new("RGB", (160, 120), "white")
        ImageDraw.Draw(image).rectangle((42, 31, 114, 88), fill="#435698")
        stream = BytesIO()
        image.save(stream, format="PNG")
        document = upload(client, auth, stream.getvalue()).json()
        (original,) = document["selection"]["regions"]
        region = {**draft(original), "bbox": [35 / 160, 25 / 120, 122 / 160, 96 / 120]}
        response = client.put(
            f"/v1/documents/{document['id']}/selection",
            json={"expected_revision": 0, "regions": [region]},
            headers=auth,
        )
        assert response.status_code == 200
        job = await_job(
            client, auth, start_job(client, auth, document["id"], 1).json()["id"]
        )
        assert job["status"] == "completed", job
        (processed,) = job["regions"]
        outcome = processed["outcome"]
        assert outcome["report"]["status"] == "passed"
        assert outcome["asset"]["view_box"] == pytest.approx([0, 0, 87, 71])
        keys = {item["key"] for item in outcome["asset"]["provenance"]}
        assert "tracing.reference_mask_sha256" in keys


def test_app03_static_editor_serves_only_the_entry_and_build_assets(tmp_path):
    static = tmp_path / "_next" / "static"
    static.mkdir(parents=True)
    (tmp_path / "index.html").write_text("<title>Editor</title>", encoding="utf-8")
    (tmp_path / "private.pdf").write_bytes(b"private")
    (static / "app.js").write_text("void 0", encoding="utf-8")
    (static / "linked.pdf").symlink_to(tmp_path / "private.pdf")

    with TestClient(create_app(editor=tmp_path), base_url="http://localhost") as client:
        response = client.get("/")
        assert response.status_code == 200
        assert response.text == "<title>Editor</title>"
        assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
        assert response.headers["Cache-Control"] == "no-store"
        assert client.get("/_next/static/app.js").status_code == 200
        assert client.get("/_next/static/linked.pdf").status_code == 404
        assert client.get("/private.pdf").status_code == 404
        assert client.get("/_next/static/%2e%2e/%2e%2e/private.pdf").status_code == 404
        assert client.get("/openapi.json").status_code == 200
        assert (
            client.get("/", headers={"Origin": "http://example.invalid"}).status_code
            == 403
        )

    with TestClient(create_app(), base_url="http://localhost") as client:
        assert client.get("/").status_code == 404
