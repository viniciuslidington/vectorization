import pymupdf
import pytest
from PIL import Image
from test_document_ingestion import encode_image

from logo_vectorization.core import ErrorCode, Scope, Stage, StageError, resolve_config
from logo_vectorization.ingestion import IngestionParser, MemoryArtifactStore


def expect_failure(data, code, **overrides):
    config = resolve_config(overrides)
    store = MemoryArtifactStore()
    with pytest.raises(StageError) as error:
        source = store.add_source(data, config=config)
        IngestionParser(store).parse_document(source, config)
    assert error.value.issue.code == code
    assert error.value.issue.stage == Stage.INGESTION
    assert error.value.issue.scope == Scope.DOCUMENT


@pytest.mark.parametrize(
    "data", [b"%PDF-1.7\n%%EOF", b"\x89PNG\r\n\x1a\ninvalid", b"\xff\xd8\xff"]
)
def test_ing01_corrupt_files_are_invalid(data):
    expect_failure(data, ErrorCode.INVALID_INPUT)


def test_sec01_rejects_oversized_input_pixels_decompression_and_timeout():
    data = encode_image(Image.new("RGBA", (80, 80)))
    for overrides in [
        {"limits.max_input_bytes": 10},
        {"limits.max_decoded_pixels_per_page": 100},
        {"limits.max_decompressed_bytes_per_document": 100},
    ]:
        expect_failure(data, ErrorCode.LIMIT_EXCEEDED, **overrides)
    expect_failure(data, ErrorCode.TIMEOUT, **{"limits.max_document_seconds": 0.001})


def test_sec01_rejects_page_component_and_path_budgets():
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.draw_rect((10, 10, 20, 20))
        page.draw_rect((30, 30, 40, 40))
        pdf.new_page()
        data = pdf.tobytes()
    for key in ("max_pages", "max_components_per_page", "max_path_segments_per_page"):
        expect_failure(data, ErrorCode.LIMIT_EXCEEDED, **{f"limits.{key}": 1})


@pytest.mark.parametrize("password", ["", "user-secret"])
def test_sec01_rejects_encrypted_pdf_even_without_user_password(password):
    with pymupdf.open() as pdf:
        pdf.new_page()
        data = pdf.tobytes(
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            owner_pw="owner-secret",
            user_pw=password,
        )
    expect_failure(data, ErrorCode.UNSUPPORTED_FEATURE)


def test_sec02_rejects_svg_and_pdf_external_action():
    expect_failure(
        b'<svg xmlns="http://www.w3.org/2000/svg"/>', ErrorCode.UNSUPPORTED_FEATURE
    )
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_link(
            {
                "kind": pymupdf.LINK_URI,
                "from": pymupdf.Rect(10, 10, 20, 20),
                "uri": "https://example.invalid",
            }
        )
        data = pdf.tobytes()
    expect_failure(data, ErrorCode.UNSUPPORTED_FEATURE)
