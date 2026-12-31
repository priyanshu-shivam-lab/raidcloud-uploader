import pytest

from core import config_manager
from core.config_manager import SecretStore
from raidcloud import settings


def test_test_channel():
    assert settings.SERVER_URL == "https://immich-saas.raidcloud.in"
    assert "TEST" in settings.WINDOW_TITLE


def test_apply_uses_our_own_folder_and_password_entry(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    settings.apply()
    assert config_manager.default_config_dir() == settings.data_dir()
    assert SecretStore.SERVICE_NAME == "raidcloud-uploader-test"
    assert settings.data_dir().is_dir()


@pytest.mark.parametrize(
    ("platform", "end"),
    [
        ("win32", "RaidCloud Uploader Test"),
        ("darwin", "Library/Application Support/RaidCloud Uploader Test"),
        ("linux", "raidcloud-uploader-test"),
    ],
)
def test_data_dir(monkeypatch, platform, end):
    monkeypatch.setattr(settings.sys, "platform", platform)
    assert settings.data_dir().as_posix().endswith(end)


def test_another_server_only_in_the_test_channel(monkeypatch):
    monkeypatch.setenv("RAIDCLOUD_UPLOADER_SERVER", "http://127.0.0.1:9/")
    assert settings.server_url("test") == "http://127.0.0.1:9"
    assert settings.server_url("customer") == "https://photos.raidcloud.in"
