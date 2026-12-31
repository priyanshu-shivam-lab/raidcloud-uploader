"""Fetch the one immich-go version this app was tested with."""

import platform
import sys
from collections.abc import Callable

from core.binary_manager import BinaryManager, clean_version
from raidcloud import settings

OS_NAME = sys.platform
ARCH = platform.machine().lower()

# From checksums.txt of the official v0.32.0 release, read on 2026-12-31. Built
# in, so that a changed release is refused.
CHECKSUMS = {
    "immich-go_Windows_x86_64.zip": "37326f95d6654f7f67a5fde3263e96aa8f9cf288dcbb9a2164aafae0aaa144af",
    "immich-go_Windows_arm64.zip": "3ba2ad0f7b175cb31fac15c1f13648f3622c9c82c5cbec0f63a46ce8a1110ac8",
    "immich-go_Darwin_arm64.tar.gz": "0c1ce06932a21a738d9adaf2ddafdbf654113fc2791d31b6d2ea0044928e2f43",
    "immich-go_Darwin_x86_64.tar.gz": "35b9456d36c0bbb7d5087d08622b087f849f4f6d9631b15737a22cef39e5a314",
    "immich-go_Linux_x86_64.tar.gz": "6e2ad86bafdadb9466d6515de7cb882726c0aea1a21d51164dff361d7d480a97",
    "immich-go_Linux_arm64.tar.gz": "2c35d9284baae407ef9540bdac5f488971b0bdc7be758a4d7c05ab270af09fdb",
}


class InstallFailed(Exception):
    pass


class PinnedManager(BinaryManager):
    """BinaryManager that takes the address and checksum from this file."""

    def __init__(self) -> None:
        super().__init__(
            base_dir=str(settings.data_dir() / "bin"), os_name=OS_NAME, arch=ARCH
        )

    def fetch_checksums(self, version: str) -> dict[str, str]:
        return (
            dict(CHECKSUMS)
            if clean_version(version) == settings.IMMICH_GO_VERSION
            else {}
        )

    def get_release_asset_url(self, version: str) -> str | None:
        target_os, arch, ext = self._resolve_platform_asset_spec()
        return (
            f"https://github.com/simulot/immich-go/releases/download/v{clean_version(version)}/"
            f"immich-go_{target_os}_{arch}{ext}"
        )


def ensure(
    progress: Callable[[int], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> str:
    """The path of immich-go in the right version, downloaded if needed."""
    manager = PinnedManager()

    def ready() -> bool:
        status = manager.check_binary()
        return (
            status.state != "err"
            and clean_version(status.version_text) == settings.IMMICH_GO_VERSION
        )

    if not ready():
        ok, message = manager.download_and_install(
            settings.IMMICH_GO_VERSION, progress, cancelled
        )
        if not ok:
            raise InstallFailed(message)
        if not ready():
            raise InstallFailed("immich-go does not start on this computer")
    return manager.resolve_binary_path()
