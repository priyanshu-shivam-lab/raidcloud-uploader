"""Drives the built app through two uploads, to see that the build works.

    RaidCloud-Uploader --self-test <folder with Takeout zips> <report folder>

It downloads immich-go and uploads to RAIDCLOUD_UPLOADER_SERVER, which must be
on this computer: ``tests/raidcloud/fake_immich.py``. The report folder gets
``report.txt`` and a picture of every screen, because a Windows app has no
console. Files and the key are kept apart from the app's own.
"""

import os
import time
import traceback
from collections.abc import Callable
from pathlib import Path


def run(files: str, report: str) -> int:
    folder = Path(report).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    try:
        _drive(Path(files).resolve(), folder, lines.append)
        lines.append("OK")
        return 0
    except BaseException:
        lines.append(traceback.format_exc())
        return 1
    finally:
        (folder / "report.txt").write_text("\n".join(lines), encoding="utf-8")


def _drive(files: Path, folder: Path, say: Callable[[str], None]) -> None:
    server = os.environ.get("RAIDCLOUD_UPLOADER_SERVER", "")
    if not server.startswith("http://127.0.0.1:"):
        raise RuntimeError("the self-test only uploads to this computer")
    # Before anything from the app: these decide where files and the key go.
    own = str(folder / "data")
    os.environ["APPDATA"] = os.environ["XDG_CONFIG_HOME"] = own

    from core.config_manager import SecretStore
    from raidcloud import settings

    settings.apply()
    SecretStore.SERVICE_NAME = "raidcloud-uploader-selftest"

    from PySide6.QtWidgets import QApplication

    from core.logging_config import setup_logging
    from raidcloud import keystore, look, window
    from raidcloud.result import Outcome, Result
    from raidcloud.source import Kind
    from theme import apply_application_theme

    setup_logging()
    app = QApplication.instance() or QApplication(["self-test"])
    look.set_up(app)
    apply_application_theme("light")

    results: list[Result] = []

    class Window(window.MainWindow):
        def _ask(self, text: str, yes: str) -> bool:
            raise AssertionError(f"asked: {text}")

        def _show_result(self, r: Result) -> None:
            results.append(r)
            super()._show_result(r)

    def wait(what: str, ready: Callable[[], bool], seconds: float) -> None:
        end = time.monotonic() + seconds
        while not ready():
            if time.monotonic() > end:
                win.grab().save(str(folder / "stuck.png"))
                shown = win.key_message.text() or win.choose_message.text()
                raise TimeoutError(f"{what}: nothing after {seconds} s. {shown}")
            app.processEvents()
            time.sleep(0.01)
        say(f"{what}: ok")

    def shot(name: str) -> None:
        end = time.monotonic() + 0.3
        while time.monotonic() < end:
            app.processEvents()
        win.grab().save(str(folder / f"{name}.png"))

    keystore.forget()
    win = Window()
    try:
        win.show()
        shot("1-key")
        win.key_input.setText("self-test-key")
        win.key_button.click()
        wait("key", lambda: win.pages.currentWidget() is win.choose_page, 30)
        # On a computer without a password store the app only remembers it.
        say(f"key kept by the system: {keystore.load() == 'self-test-key'}")
        for name in ("first", "second"):
            win.add_paths(Kind.TAKEOUT, sorted(files.glob("*.zip")))
            wait(f"{name}: files checked", win.start_button.isEnabled, 30)
            shot("2-choose")
            win.advanced_button.click()
            shot("2-choose-advanced")
            win.advanced_button.click()
            win.start_button.click()
            wait(
                f"{name}: upload finished",
                lambda: (
                    win.finish_button.isVisible()
                    or win.pages.currentWidget() is not win.upload_page
                ),
                120,
            )
            if win.pages.currentWidget() is win.choose_page:
                raise RuntimeError(win.choose_message.text())
            shot(f"3-upload-{name}")
            win.finish_button.click()
            wait(
                f"{name}: summary",
                lambda: win.pages.currentWidget() is win.done_page,
                30,
            )
            shot(f"4-done-{name}")
            say(f"{name}: {results[-1]}")
            win.more_button.click()
        first, second = results
        if (first.outcome, second.outcome) != (Outcome.DONE, Outcome.DONE):
            raise AssertionError("an upload did not end well")
        if not first.uploaded or first.already_there:
            raise AssertionError("the first upload did not send everything")
        if (second.uploaded, second.already_there) != (0, first.uploaded):
            raise AssertionError("the second upload was not recognised")
    finally:
        keystore.forget()
        win.close()
