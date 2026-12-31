import pytest

from core.config_manager import SecretStore
from raidcloud import keystore, settings


@pytest.fixture
def store(monkeypatch):
    """A system password store in memory."""
    kept = {}
    monkeypatch.setattr(
        SecretStore, "set_secret", lambda p, k, v: kept.__setitem__((p, k), v) or True
    )
    monkeypatch.setattr(SecretStore, "get_secret", lambda p, k: kept.get((p, k), ""))
    monkeypatch.setattr(
        SecretStore, "clear_secret", lambda p, k: kept.pop((p, k), None)
    )
    return kept


def test_save_and_forget(store):
    assert keystore.save("SECRET") is True
    assert keystore.load() == "SECRET"
    keystore.forget()
    assert keystore.load() == ""


def test_no_secure_store(store, monkeypatch):
    settings.apply()
    monkeypatch.setattr(SecretStore, "set_secret", lambda *a: False)
    assert keystore.save("SECRET") is False
    for f in settings.data_dir().rglob("*"):
        assert not f.is_file() or b"SECRET" not in f.read_bytes()


def test_store_that_forgets_is_not_trusted(store, monkeypatch):
    monkeypatch.setattr(SecretStore, "set_secret", lambda *a: True)
    assert keystore.save("SECRET") is False
