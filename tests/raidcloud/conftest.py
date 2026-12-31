"""Keeps the RaidCloud tests away from real settings and keys."""

import pytest

from core.config_manager import SecretStore


@pytest.fixture(autouse=True)
def raidcloud_env(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "config"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    # setenv first, so that the value settings.apply() writes is undone.
    monkeypatch.setenv("IMMICH_GO_GUI_CONFIG", "")
    monkeypatch.delenv("RAIDCLOUD_UPLOADER_SERVER", raising=False)
    monkeypatch.setattr(SecretStore, "SERVICE_NAME", SecretStore.SERVICE_NAME)
    return tmp_path
