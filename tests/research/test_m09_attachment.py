from io import BytesIO

import numpy as np
import pytest
from PIL import Image

from benchmarks.m09.attachment_review import (
    has_ambiguous_attachment,
    require_attachment_review,
)
from benchmarks.m09.run import _case
from benchmarks.m09.transfer import transfer_fixtures
from logo_vectorization.core import (
    ArtifactRef,
    BBox,
    Bounds,
    DetectionResult,
    DetectionStatus,
    ErrorCode,
    Frame,
    InstanceStatus,
    LogoInstance,
    Producer,
    RasterRef,
    digest_bytes,
    instance_id,
    local_to_page,
    resolve_config,
)
from logo_vectorization.ingestion import MemoryArtifactStore


def _ink(square: bool = True, close: bool = False):
    result = np.zeros((200, 400), dtype=bool)
    result[5:195, 130:397] = True
    if square:
        columns = slice(40, 123) if close else slice(4, 92)
        result[55:135, columns] = True
    else:
        result[90:114, 3:116] = True
    return result


@pytest.mark.parametrize(
    ("square", "close", "expected"),
    [(True, False, True), (False, False, False), (True, True, False)],
)
def test_ambiguous_attachment_requires_compact_ink_and_clear_separation(
    square, close, expected
):
    assert has_ambiguous_attachment(_ink(square, close)) is expected


def _candidate(store, page, index, box, mask):
    height, width = mask.shape
    png = BytesIO()
    Image.fromarray(mask).save(png, format="PNG")
    raw = png.getvalue()
    ref = ArtifactRef(
        key=f"mask/test-{index}.png", content_type="image/png", sha256=digest_bytes(raw)
    )
    store.publish({ref: raw})
    return LogoInstance(
        id=instance_id(page, index),
        page_id=page,
        bbox=box,
        mask=RasterRef(
            artifact=ref,
            width=width,
            height=height,
            to_page=local_to_page(
                Frame.CROP_PIXELS, Bounds((0, 0, width, height)), box
            ),
        ),
        status=InstanceStatus.DETECTED,
        method=Producer(name="test-foreground", version="1"),
    )


def test_attachment_review_preserves_unaffected_confirmations_and_candidate_geometry():
    store = MemoryArtifactStore()
    page = "transfer:page:1"
    uncertain = _candidate(store, page, 0, BBox((0.05, 0.1, 0.7, 0.7)), _ink())
    neighbor = _candidate(
        store, page, 1, BBox((0.75, 0.15, 0.98, 0.6)), np.ones((80, 60), dtype=bool)
    )
    base = DetectionResult(
        page_id=page, status=DetectionStatus.DETECTED, instances=(uncertain, neighbor)
    )
    result, affected = require_attachment_review(base, store)
    assert affected == (uncertain.id,)
    assert result.status == DetectionStatus.NEEDS_REVIEW
    assert result.instances[1] == neighbor
    changed = result.instances[0]
    assert changed.id == uncertain.id
    assert changed.bbox == uncertain.bbox
    assert changed.mask == uncertain.mask
    assert changed.status == InstanceStatus.NEEDS_REVIEW
    assert changed.issues[-1].code == ErrorCode.DETECTION_AMBIGUOUS
    assert require_attachment_review(result, store) == (result, ())


def test_transfer_paper_swatch_merge_is_kept_for_review(tmp_path):
    fixture = next(
        case
        for case in transfer_fixtures(97)
        if case.name == "svg-sheet-1/logos-and-distractor"
    )
    methods = ("plane-edges", "plane-edges-guarded")
    case = _case(fixture, resolve_config(), tmp_path / "merge", methods)
    before, after = (case["methods"][method] for method in methods)
    assert len(before["confirmed"]) == 1 and before["scores"]["merges"] == (0,)
    assert after["confirmed"] == []
    assert after["review"] == before["confirmed"]
    assert after["status"] == "needs_review"
    assert len(after["attachment_review_ids"]) == 1
    assert after["merges_sent_to_review"] == 1
    (attachment,) = after["attachment_review_masks"]
    assert attachment["id"] == after["attachment_review_ids"][0]
    data = (tmp_path / "merge" / attachment["mask"]).read_bytes()
    assert digest_bytes(data) == attachment["raster"]["artifact"]["sha256"]
    with Image.open(BytesIO(data)) as image:
        assert image.size == (
            attachment["raster"]["width"],
            attachment["raster"]["height"],
        )
