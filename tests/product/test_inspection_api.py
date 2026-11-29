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


def test_sec03_unexpected_adapter_errors_return_only_public_diagnostics(monkeypatch):
    from logo_vectorization.product import api

    def fail(*args):
        raise RuntimeError("private source contents")

    monkeypatch.setattr(api, "_inspect", fail)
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

    from logo_vectorization.product import jobs

    entered, release = Event(), Event()
    original = jobs.process_region

    def paused(*args):
        entered.set()
        assert release.wait(15)
        return original(*args)

    monkeypatch.setattr(jobs, "process_region", paused)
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

    from logo_vectorization.product import jobs

    entered, release = Event(), Event()
    original = jobs.process_region

    def pause(*args):
        entered.set()
        assert release.wait(20)
        return original(*args)

    monkeypatch.setattr(jobs, "process_region", pause)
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
        small = {"width_mm": 80, "height_mm": 100, "dpi": 150}
        raster = client.post(endpoint, json={**small, "format": "png"}, headers=owner)
        assert raster.status_code == 200
        with Image.open(BytesIO(raster.content)) as png_image:
            expected = png_image.convert("RGBA")
        for format_name in ("tiff", "webp"):
            response = client.post(
                endpoint, json={**small, "format": format_name}, headers=owner
            )
            assert response.status_code == 200, response.text
            assert response.headers["Content-Type"] == f"image/{format_name}"
            assert response.headers["Content-Disposition"].endswith(
                f'-80x100mm.{format_name}"'
            )
            with Image.open(BytesIO(response.content)) as image:
                assert image.format == format_name.upper()
                assert image.size == (472, 591)
                assert image.convert("RGBA").tobytes() == expected.tobytes()
                assert image.getpixel((0, 0))[3] == 0
                if format_name == "tiff":
                    assert image.info["dpi"] == (150, 150)
        assert client.delete(f"/v1/jobs/{job['id']}", headers=owner).status_code == 204
        assert client.post(endpoint, json=layout, headers=owner).status_code == 404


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


@pytest.mark.parametrize(
    "background,accent",
    [
        ("preserve", None),
        ("transparent", None),
        ("transparent", "red"),
        ("transparent", "black"),
    ],
)
def test_app02_detected_raster_frame_is_selected_and_processed_without_padding(
    background,
    accent,
):
    from hashlib import sha256
    from xml.etree import ElementTree as ET

    from PIL import ImageDraw

    from logo_vectorization.evaluation._svg import render_svg

    image = Image.new("RGB", (300, 400), "white")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((10, 12, 289, 387), radius=22, outline="black", width=7)
    if accent:
        draw.rectangle((149, 18, 152, 23), fill=accent)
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
        provenance = processed["outcome"]["asset"]["provenance"]
        assert {"key": "export.frame_contour", "value": True} in provenance
        assert ({"key": "export.rounded_frame", "value": True} in provenance) == (
            not accent
        )
        approved_svg = ET.fromstring(asset.content)
        namespace = {"svg": "http://www.w3.org/2000/svg"}
        assert (
            approved_svg.find(".//svg:clipPath/svg:rect[@rx]", namespace) is not None
        ) == (not accent)
        if accent:
            accent_pixels = render_svg(approved_svg, (280, 376)).crop((139, 6, 143, 12))
            expected_color = (255, 0, 0, 255) if accent == "red" else (0, 0, 0, 255)
            assert set(accent_pixels.get_flattened_data()) == {expected_color}
        layout = {"width_mm": 70, "height_mm": 94, "dpi": 150}
        endpoint = processed["asset_url"] + "/print"
        sized = client.post(endpoint, headers=auth, json={**layout, "format": "svg"})
        assert sized.status_code == 200, sized.text
        assert sized.headers["Content-Type"] == "image/svg+xml"
        root = ET.fromstring(sized.content)
        assert (root.get("width"), root.get("height")) == ("70mm", "94mm")
        if background == "transparent" and not accent:
            pdf = client.post(
                endpoint,
                headers=auth,
                json={"width_mm": 420, "height_mm": 594, "format": "pdf"},
            )
            assert pdf.status_code == 200
            with pymupdf.open(stream=pdf.content, filetype="pdf") as print_document:
                page = print_document[0]
                assert (
                    page.rect.width * 25.4 / 72,
                    page.rect.height * 25.4 / 72,
                ) == pytest.approx((420, 594))
                assert not page.get_image_info()
                assert any(
                    drawing["type"] == "clip"
                    and sum(item[0] == "c" for item in drawing["items"]) >= 4
                    for drawing in page.get_drawings(extended=True)
                )
        png = client.post(endpoint, headers=auth, json={**layout, "format": "png"})
        assert png.status_code == 200
        with Image.open(BytesIO(png.content)) as printed:
            for rendered in (
                render_svg(approved_svg, (280, 376)),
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


@pytest.mark.parametrize("accent", [False, True])
def test_print_reconstructs_a_circular_edge_when_it_has_no_attached_detail(accent):
    from PIL import ImageDraw

    image = Image.new("RGB", (300, 340), "white")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((10, 10, 289, 329), radius=22, outline="black", width=7)
    draw.ellipse((41, 39, 258, 256), fill="#ee1d23")
    draw.ellipse((68, 66, 231, 229), fill="white")
    draw.line((76, 221, 223, 74), fill="#ee1d23", width=26)
    draw.rectangle((109, 278, 190, 292), fill="black")
    if accent:
        draw.rectangle((145, 37, 154, 38), fill="black")
    png = BytesIO()
    image.save(png, format="PNG")

    with TestClient(create_app(), base_url="http://localhost") as client:
        auth = workspace(client)
        uploaded = upload(client, auth, png.getvalue())
        assert uploaded.status_code == 201, uploaded.text
        document = uploaded.json()
        job = await_job(
            client, auth, start_job(client, auth, document["id"], 0).json()["id"]
        )
        (processed,) = job["regions"]
        assert processed["asset_url"] is not None, processed
        provenance = processed["outcome"]["asset"]["provenance"]
        circular_edge = {"key": "export.circular_edge", "value": True} in provenance
        reconstructed = {
            "key": "export.reconstructed_interior",
            "value": True,
        } in provenance
        assert not accent or not circular_edge
        assert accent or circular_edge or reconstructed
        pdf = client.post(
            processed["asset_url"] + "/print",
            headers=auth,
            json={"width_mm": 420, "height_mm": 594, "format": "pdf"},
        )
        assert pdf.status_code == 200, pdf.text

    with pymupdf.open(stream=pdf.content, filetype="pdf") as exported:
        page = exported[0]
        assert (
            page.rect.width * 25.4 / 72,
            page.rect.height * 25.4 / 72,
        ) == pytest.approx((420, 594))
        assert not page.get_image_info()
        assert (
            any(
                drawing["color"]
                == pytest.approx((238 / 255, 29 / 255, 35 / 255), abs=0.001)
                and sum(item[0] == "c" for item in drawing["items"]) >= 4
                for drawing in page.get_drawings()
            )
            == circular_edge
        )
        if accent:
            points_per_pixel = page.rect.width / 280
            x = 139.5 * points_per_pixel
            y = (page.rect.height - 320 * points_per_pixel) / 2 + 28 * points_per_pixel
            detail = page.get_pixmap(clip=pymupdf.Rect(x - 1, y - 1, x + 1, y + 1))
            assert all(value <= 16 for value in detail.samples)


def test_print_rebuilds_the_inner_symbol_and_dark_details_as_paths():
    from xml.etree import ElementTree as ET

    from PIL import ImageDraw

    from logo_vectorization.evaluation._svg import render_svg

    svg = ET.fromstring(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 340">'
        '<rect width="300" height="340" fill="#fff"/>'
        '<circle cx="150" cy="148" r="105" fill="#ee1d23"/>'
        '<circle cx="150" cy="148" r="82" fill="#fff"/>'
        '<path d="M72 85 L87 70 L228 211 L213 226Z" fill="#ee1d23"/>'
        '<path d="M177 139 C154 112 182 88 202 107 C225 127 190 158 177 139Z" fill="#000"/>'
        '<path d="M130 270 A20 19 0 1 0 130 308 A20 19 0 1 0 130 270Z '
        'M130 281 A8 8 0 1 1 130 297 A8 8 0 1 1 130 281Z" fill="#000" fill-rule="evenodd"/>'
        "</svg>"
    )
    artwork = render_svg(svg, (1200, 1360)).resize((300, 340), Image.Resampling.LANCZOS)
    image = Image.new("RGB", (300, 340), "white")
    image.paste(artwork.convert("RGB"))
    ImageDraw.Draw(image).rounded_rectangle(
        (10, 10, 289, 329), radius=22, outline="black", width=7
    )
    png = BytesIO()
    image.save(png, format="PNG")

    with TestClient(create_app(), base_url="http://localhost") as client:
        auth = workspace(client)
        uploaded = upload(client, auth, png.getvalue())
        assert uploaded.status_code == 201, uploaded.text
        document = uploaded.json()
        job = await_job(
            client, auth, start_job(client, auth, document["id"], 0).json()["id"]
        )
        (processed,) = job["regions"]
        assert processed["asset_url"] is not None, processed
        assert {"key": "export.reconstructed_interior", "value": True} in processed[
            "outcome"
        ]["asset"]["provenance"]
        pdf = client.post(
            processed["asset_url"] + "/print",
            headers=auth,
            json={"width_mm": 420, "height_mm": 594, "format": "pdf"},
        )
        assert pdf.status_code == 200, pdf.text

    with pymupdf.open(stream=pdf.content, filetype="pdf") as exported:
        page = exported[0]
        assert not page.get_image_info()
        fills = page.get_drawings()
        red = next(
            drawing
            for drawing in fills
            if drawing["fill"]
            == pytest.approx((238 / 255, 29 / 255, 35 / 255), abs=0.02)
        )
        assert sum(item[0] == "c" for item in red["items"]) >= 6
        assert sum(item[0] == "l" for item in red["items"]) <= 4
        assert any(
            drawing["fill"] == pytest.approx((0, 0, 0), abs=0.02)
            and sum(item[0] == "c" for item in drawing["items"]) > 12
            and drawing["even_odd"]
            for drawing in fills
        )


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
