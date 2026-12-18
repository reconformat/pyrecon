import pytest


@pytest.fixture
def out(tmp_path):
    """Directory for the files a test writes (a fresh one per test)."""
    return str(tmp_path)
