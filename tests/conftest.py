import pytest


@pytest.fixture(autouse=True)
def no_itunes(monkeypatch):
    """Tests never call the iTunes Search API; a test that needs results passes its own `search`."""
    def blocked(*a, **k):
        raise AssertionError("network call in a test")
    monkeypatch.setattr("vinyl.album.search", blocked)
