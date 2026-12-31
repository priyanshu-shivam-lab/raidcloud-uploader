import io
import os
import tarfile

import pytest
import requests

from core.models import BinaryStatus
from raidcloud import installer, settings


@pytest.fixture
def linux(monkeypatch):
    monkeypatch.setattr(installer, "OS_NAME", "linux")
    monkeypatch.setattr(installer, "ARCH", "x86_64")


def test_pinned_checksum_is_used(linux):
    # The network is blocked in tests: an answer means it was not used.
    sums = installer.PinnedManager().fetch_checksums("0.32.0")
    assert len(sums) == 6
    assert (
        sums["immich-go_Linux_x86_64.tar.gz"]
        == "6e2ad86bafdadb9466d6515de7cb882726c0aea1a21d51164dff361d7d480a97"
    )
    assert installer.PinnedManager().fetch_checksums("0.33.0") == {}


def test_address_is_fixed(linux):
    assert installer.PinnedManager().get_release_asset_url("0.32.0") == (
        "https://github.com/simulot/immich-go/releases/download/v0.32.0/immich-go_Linux_x86_64.tar.gz"
    )


def test_wrong_archive_is_refused(linux, monkeypatch):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        t.addfile(tarfile.TarInfo("immich-go"), io.BytesIO(b""))

    class Answer:
        headers = {"content-length": str(len(buf.getvalue()))}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def raise_for_status(self):
            pass

        def iter_content(self, chunk_size):
            yield buf.getvalue()

    monkeypatch.setattr(requests, "get", lambda *a, **k: Answer())
    with pytest.raises(installer.InstallFailed):
        installer.ensure()
    found = [
        f
        for _, _, files in os.walk(settings.data_dir())
        for f in files
        if f.startswith("immich-go")
    ]
    assert found == []


def test_no_internet(linux, monkeypatch):
    def fail(*a, **k):
        raise requests.ConnectionError("x")

    monkeypatch.setattr(requests, "get", fail)
    with pytest.raises(installer.InstallFailed):
        installer.ensure()


class Fake:
    """Stands in for the parts of BinaryManager that touch the disk and the network."""

    def __init__(self, monkeypatch, version):
        self.version = version
        self.downloads = []
        monkeypatch.setattr(
            installer.PinnedManager, "check_binary", lambda s: self.status()
        )
        monkeypatch.setattr(
            installer.PinnedManager, "resolve_binary_path", lambda s: "/x/immich-go"
        )
        monkeypatch.setattr(
            installer.PinnedManager, "download_and_install", self.download
        )

    def status(self):
        return BinaryStatus(
            state="ok" if self.version else "err",
            card_text="",
            version_text=self.version,
        )

    def download(self, version, progress_cb=None, cancel_check=None):
        self.downloads.append(version)
        self.version = version
        return True, ""


def test_already_installed(monkeypatch):
    f = Fake(monkeypatch, "0.32.0")
    assert installer.ensure() == "/x/immich-go"
    assert f.downloads == []


@pytest.mark.parametrize("version", ["0.31.0", ""])
def test_other_version_is_replaced(monkeypatch, version):
    f = Fake(monkeypatch, version)
    assert installer.ensure() == "/x/immich-go"
    assert f.downloads == ["0.32.0"]
