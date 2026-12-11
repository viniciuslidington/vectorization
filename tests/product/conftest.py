import os

import pytest

from logo_vectorization.product.migrations import upgrade


@pytest.fixture(scope="session")
def test_database_url() -> str:
    url = os.environ.get("VECTORIZATION_TEST_DATABASE_URL")
    if not url:
        pytest.skip("requires VECTORIZATION_TEST_DATABASE_URL")
    return url


@pytest.fixture(scope="session")
def migrated_database(test_database_url: str) -> str:
    upgrade(test_database_url)
    return test_database_url
