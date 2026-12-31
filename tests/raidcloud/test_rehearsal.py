"""The whole app against a real Immich. Only on request:

    DEV_DOCKER_ARGS="--network <n> -e RAIDCLOUD_UPLOADER_SERVER=http://... \\
        -e REHEARSAL_KEY=... -e REHEARSAL_FILES=/files -v <folder>:/files:ro" \\
      scripts/raidcloud/dev.sh xvfb-run -a uv run --no-sync pytest -m live_cli tests/raidcloud -s

REHEARSAL_BINARY is an immich-go to use instead of downloading it.
REHEARSAL_SHOTS is a folder for pictures of every screen. Use a throwaway
account: it uploads what is in REHEARSAL_FILES.
"""

import os
from pathlib import Path

import pytest

from raidcloud import keystore, look, settings, window
from raidcloud.result import Outcome
from raidcloud.source import Kind

pytestmark = [
    pytest.mark.live_cli,
    pytest.mark.timeout(600),
    pytest.mark.skipif(
        "REHEARSAL_KEY" not in os.environ, reason="needs a throwaway Immich"
    ),
]


@pytest.fixture(autouse=True)
def _block_network():
    """conftest.py blocks the network in tests. This one needs it."""


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_upload(qtbot, monkeypatch, theme):
    from PySide6.QtWidgets import QApplication

    from theme import apply_application_theme

    settings.apply()
    app = QApplication.instance()
    look.set_up(app)
    apply_application_theme(theme, force=True)
    monkeypatch.setattr(keystore, "load", lambda: "")
    monkeypatch.setattr(
        window.MainWindow, "_ask", lambda *a: pytest.fail(f"asked: {a[1]}")
    )
    if binary := os.environ.get("REHEARSAL_BINARY"):
        monkeypatch.setattr(window.installer, "ensure", lambda *a: binary)
    shots = os.environ.get("REHEARSAL_SHOTS")

    win = window.MainWindow()
    qtbot.addWidget(win)
    win.show()

    def shot(name):
        if shots:
            qtbot.wait(150)
            assert win.grab().save(str(Path(shots) / f"{theme}-{name}.png"))

    def page(p, timeout=60_000):
        qtbot.waitUntil(lambda: win.pages.currentWidget() is p, timeout=timeout)

    shot("1-key")
    win.key_input.setText(os.environ["REHEARSAL_KEY"])
    win.key_button.click()
    page(win.choose_page)
    shot("2-choose-empty")

    files = Path(os.environ["REHEARSAL_FILES"])
    zips = sorted(files.glob("*.zip"))
    results = []
    monkeypatch.setattr(
        win,
        "_show_result",
        lambda r, show=win._show_result: (results.append(r), show(r)),
    )
    for run in ("first", "second"):
        win.add_paths(Kind.TAKEOUT if zips else Kind.FOLDER, zips or [files])
        qtbot.waitUntil(win.start_button.isEnabled, timeout=60_000)
        shot("3-chosen")
        win.start_button.click()
        page(win.upload_page)
        qtbot.waitUntil(win.finish_button.isVisible, timeout=500_000)
        shot(f"4-upload-{run}")
        win.finish_button.click()
        page(win.done_page)
        shot(f"5-done-{run}")
        print(theme, run, results[-1])
        win.more_button.click()
        page(win.choose_page)
    assert [r.outcome for r in results] == [Outcome.DONE, Outcome.DONE]
    assert results[0].uploaded + results[0].already_there > 0
    assert (results[1].uploaded, results[1].already_there) == (
        0,
        results[0].uploaded + results[0].already_there,
    )


def test_stop_and_continue(qtbot, monkeypatch, tmp_path):
    """Stopped halfway and started again: every photo is there once."""
    import random

    import requests
    from PIL import Image

    if not (binary := os.environ.get("REHEARSAL_BINARY")):
        pytest.skip("needs REHEARSAL_BINARY")
    folder = tmp_path / "Trip"
    folder.mkdir()
    # New pictures every time, big enough to take the server a moment each.
    for i in range(24):
        Image.frombytes("RGB", (900, 700), random.randbytes(900 * 700 * 3)).resize(
            (2400, 1800)
        ).save(folder / f"p{i}.jpg", quality=95)

    settings.apply()
    monkeypatch.setattr(window.installer, "ensure", lambda *a: binary)
    monkeypatch.setattr(keystore, "load", lambda: os.environ["REHEARSAL_KEY"])
    monkeypatch.setattr(window.MainWindow, "_ask", lambda *a: True)

    def photos() -> int:
        answer = requests.get(
            settings.SERVER_URL + "/api/assets/statistics",
            headers={"x-api-key": os.environ["REHEARSAL_KEY"]},
            timeout=15,
        )
        return answer.json()["total"]

    before = photos()
    win = window.MainWindow()
    qtbot.addWidget(win)
    win.show()
    results = []
    monkeypatch.setattr(
        win,
        "_show_result",
        lambda r, show=win._show_result: (results.append(r), show(r)),
    )

    def start():
        qtbot.waitUntil(win.start_button.isEnabled, timeout=60_000)
        win.start_button.click()

    qtbot.waitUntil(
        lambda: win.pages.currentWidget() is win.choose_page, timeout=20_000
    )
    win.add_paths(Kind.FOLDER, [folder])
    start()
    qtbot.waitUntil(lambda: photos() >= before + 5, timeout=60_000)
    win.stop_button.click()
    qtbot.waitUntil(lambda: len(results) == 1, timeout=20_000)
    assert results[0].outcome is Outcome.STOPPED
    qtbot.wait(4000)  # the server finishes what it had received
    halfway = photos() - before
    assert 5 <= halfway < 24
    # A file that was on its way can have arrived without immich-go knowing.
    assert 0 < results[0].uploaded <= halfway

    win.try_again_button.click()
    start()
    qtbot.waitUntil(win.finish_button.isVisible, timeout=120_000)
    win.finish_button.click()
    qtbot.waitUntil(lambda: len(results) == 2, timeout=20_000)
    print("stopped with", halfway, "of 24, then", results[1])
    assert results[1].outcome is Outcome.DONE
    assert (results[1].already_there, results[1].uploaded) == (halfway, 24 - halfway)
    assert photos() - before == 24


def test_advanced_options(qtbot, monkeypatch, tmp_path):
    """Albums, tags, stacks and a filter do on the server what they say."""
    import random
    import uuid

    import requests
    from PIL import Image

    if not (binary := os.environ.get("REHEARSAL_BINARY")):
        pytest.skip("needs REHEARSAL_BINARY")
    mark = uuid.uuid4().hex[:8]
    folder = tmp_path / f"Trip {mark}"
    (folder / "deeper").mkdir(parents=True)

    def picture(name: str) -> None:
        Image.frombytes("RGB", (64, 48), random.randbytes(64 * 48 * 3)).save(
            folder / name, format="JPEG"
        )

    # New times every run: a photo with the name and date of one on the server
    # is taken for a better copy of it, and replaces it.
    now = f"{random.randrange(24):02}{random.randrange(60):02}{random.randrange(60):02}"
    for name in (
        f"IMG_20200101_{now}.jpg",
        f"deeper/IMG_20200102_{now}.jpg",
        f"IMG_20200105_{now}.jpg",
        f"IMG_20200105_{now}.dng",  # with the one above: RAW and JPEG
        f"00001IMG_00001_BURST20200103{now}.jpg",
        f"00002IMG_00002_BURST20200103{now}.jpg",
        f"IMG_20190101_{now}.jpg",  # outside the dates
        f"Screenshot_{now}.jpg",  # banned
    ):
        picture(name)

    settings.apply()
    key = os.environ["REHEARSAL_KEY"]
    monkeypatch.setattr(window.installer, "ensure", lambda *a: binary)
    monkeypatch.setattr(keystore, "load", lambda: key)

    def ask(method: str, path: str, **json):
        answer = requests.request(
            method,
            settings.SERVER_URL + "/api" + path,
            headers={"x-api-key": key},
            json=json or None,
            timeout=15,
        )
        answer.raise_for_status()
        return answer.json()

    win = window.MainWindow()
    qtbot.addWidget(win)
    win.show()
    results = []
    monkeypatch.setattr(
        win,
        "_show_result",
        lambda r, show=win._show_result: (results.append(r), show(r)),
    )
    qtbot.waitUntil(
        lambda: win.pages.currentWidget() is win.choose_page, timeout=30_000
    )
    win.add_paths(Kind.FOLDER, [folder])
    win.advanced_button.click()
    editors = win.advanced.editors
    editors["date-range"].setText("2020-01-01,2020-12-31")
    editors["ban-file"].setPlainText("Screenshot*")
    editors["into-album"].setText(f"Album {mark}")
    editors["tag"].setText(f"{mark}/one, {mark}-two")
    editors["folder-as-tags"].setChecked(True)
    editors["session-tag"].setChecked(True)
    editors["manage-burst"].setCurrentText("Stack")
    editors["manage-raw-jpeg"].setCurrentText("StackCoverRaw")
    editors["concurrent-tasks"].setValue(2)
    qtbot.waitUntil(win.start_button.isEnabled, timeout=30_000)
    win.start_button.click()
    qtbot.waitUntil(win.finish_button.isVisible, timeout=120_000)
    win.finish_button.click()
    qtbot.waitUntil(lambda: bool(results), timeout=30_000)
    print(results[0], win.done_text.text(), sep="\n")
    print(win._log_file.read_text(encoding="utf-8")[-6000:])

    (album,) = [a for a in ask("GET", "/albums") if a["albumName"] == f"Album {mark}"]
    found = ask("POST", "/search/metadata", albumIds=[album["id"]], withStacked=True)
    items = found["assets"]["items"]
    names = sorted(a["originalFileName"] for a in items)
    stacks = [ask("GET", f"/assets/{a['id']}").get("stack") for a in items]
    tags = {t["value"] for t in ask("GET", "/tags")}
    print(names, stacks, tags, sep="\n")
    assert results[0].uploaded == 6
    assert not results[0].failed
    assert not results[0].other_error
    assert len(names) == 6
    assert not any("Screenshot" in n or "2019" in n for n in names)
    assert sum(s is not None for s in stacks) == 4
    assert {f"{mark}/one", f"{mark}-two"} <= tags
    assert "advanced options" in win.done_text.text()
