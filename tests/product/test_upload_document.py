"""Verify editor upload orchestration without a web server or database."""

from contextlib import asynccontextmanager
from unittest.mock import Mock

import pytest
from anyio import run

from logo_vectorization.product.application.documents import UploadDocument
from logo_vectorization.product.application.ports import DocumentStore


@pytest.mark.parametrize("bad_body", [False, True])
def test_upload_reserves_before_reading_and_releases_on_exit(bad_body):
    events = []
    inspected = object()
    document = object()

    @asynccontextmanager
    async def reserve(key):
        assert key == "workspace"
        events.append("reserve")

        def save(result):
            assert result is inspected
            events.append("save")
            return document

        try:
            yield save
        finally:
            events.append("release")

    async def read():
        events.append("read")
        if bad_body:
            raise ValueError("invalid upload body")
        return b"photo"

    def inspect(data):
        assert data == b"photo"
        events.append("inspect")
        return inspected

    store = Mock(spec=DocumentStore, open_upload=reserve)
    upload = UploadDocument(store, inspect)
    if bad_body:
        with pytest.raises(ValueError, match="invalid upload body"):
            run(upload, "workspace", read)
        assert events == ["reserve", "read", "release"]
    else:
        assert run(upload, "workspace", read) is document
        assert events == ["reserve", "read", "inspect", "save", "release"]
