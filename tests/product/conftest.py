import os

import pytest


@pytest.fixture(scope="session")
def test_database_url() -> str:
    url = os.environ.get("VECTORIZATION_TEST_DATABASE_URL")
    if not url:
        pytest.skip("requires VECTORIZATION_TEST_DATABASE_URL")
    return url
