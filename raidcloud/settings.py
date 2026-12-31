"""What differs between the test app and the customers' app, and where it keeps its files."""

import os
import sys
from pathlib import Path

CHANNEL = "test"

APP_NAME = "RaidCloud Uploader"
IMMICH_GO_VERSION = "0.32.0"
PHOTO_ACCESS_URL = "https://raidcloud.in/settings#photo-access"
PLANS_URL = "https://raidcloud.in/plans"

_SERVERS = {
    "customer": "https://photos.raidcloud.in",
    "test": "https://immich-saas.raidcloud.in",
}


def server_url(channel: str = CHANNEL) -> str:
    """The address uploads go to. Only the test app can be pointed elsewhere."""
    if channel == "test":
        other = os.environ.get("RAIDCLOUD_UPLOADER_SERVER", "").strip().rstrip("/")
        if other:
            return other
    return _SERVERS[channel]


SERVER_URL = server_url()
WINDOW_TITLE = APP_NAME if CHANNEL == "customer" else f"{APP_NAME} (TEST)"


def data_dir() -> Path:
    """The app's own folder. The test app and the customers' app do not share it."""
    test = CHANNEL != "customer"
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA") or Path.home())
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        return base / ("raidcloud-uploader-test" if test else "raidcloud-uploader")
    return base / (f"{APP_NAME} Test" if test else APP_NAME)


def apply() -> None:
    """Point core at our own folder and password store entry.

    Call it before importing anything from ``gui``.
    """
    from core.config_manager import SecretStore

    data_dir().mkdir(parents=True, exist_ok=True)
    os.environ["IMMICH_GO_GUI_CONFIG"] = str(data_dir() / "config.toml")
    SecretStore.SERVICE_NAME = (
        "raidcloud-uploader" if CHANNEL == "customer" else "raidcloud-uploader-test"
    )
