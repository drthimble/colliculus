import pytest

from colliculus.core.store import Store


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / "colliculus.db")
    yield store
    store.close()
