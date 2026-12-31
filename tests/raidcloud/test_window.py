import logging
import zipfile
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QWidget

from core.run_engine import load_alacritty_pty
from raidcloud import account, keystore, options, settings, window
from raidcloud.account import Account, KeyRejected, ServerUnavailable
from raidcloud.result import Outcome, Result
from raidcloud.source import Kind

KEY = "SECRETKEY123"
ACCOUNT = Account("a@example.com", 200 * 10**9, 40 * 10**9, (), False)


class Controller:
    """A run of immich-go that does what the test says."""

    def __init__(self, tmp_path):
        self.session = load_alacritty_pty().PtySession.new_virtual(
            cols=100, rows=30, scrollback=100
        )
        self.log = tmp_path / "console.log"
        self.record = None
        self.written = b""
        self.cancels = 0
        self.crash = False

    def poll(self):
        if self.crash:
            raise RuntimeError(f"broken {KEY}")
        return self.record

    def end(self, text="", exit_code=0):
        self.log.write_text(text, encoding="utf-8")
        self.record = SimpleNamespace(exit_code=exit_code, log_path=str(self.log))

    def write_bytes(self, data):
        self.written += data

    def cancel(self):
        self.cancels += 1
        self.end(exit_code=1)
        return self.record


@pytest.fixture
def world(monkeypatch, tmp_path, qtbot):
    """The window with everything outside it replaced."""
    w = SimpleNamespace(
        saved="",
        account=ACCOUNT,
        saves=True,
        forgotten=0,
        runs=[],
        plans=[],
        answers=[],
        asked=[],
        awake=[],
        trashed=0,
    )

    def check_key(key, server=None):
        if isinstance(w.account, Exception):
            raise w.account
        return w.account

    def trashed_count(key, server=None):
        if isinstance(w.trashed, Exception):
            raise w.trashed
        return w.trashed

    monkeypatch.setattr(account, "check_key", check_key)
    monkeypatch.setattr(account, "trashed_count", trashed_count)
    monkeypatch.setattr(keystore, "load", lambda: w.saved)
    monkeypatch.setattr(keystore, "save", lambda k: w.saves)
    monkeypatch.setattr(
        keystore, "forget", lambda: setattr(w, "forgotten", w.forgotten + 1)
    )
    monkeypatch.setattr(
        window.installer, "ensure", lambda progress, cancelled: "/bin/immich-go"
    )

    def start(plan, **kw):
        w.plans.append(plan)
        w.runs.append(Controller(tmp_path))
        return w.runs[-1]

    monkeypatch.setattr(window.RunController, "start", start)
    monkeypatch.setattr(window.KeepAwake, "start", lambda s: w.awake.append("start"))
    monkeypatch.setattr(window.KeepAwake, "stop", lambda s: w.awake.append("stop"))

    def ask(self, text, yes):
        w.asked.append(text)
        return w.answers.pop(0)

    monkeypatch.setattr(window.MainWindow, "_ask", ask)
    settings.apply()

    def open_():
        w.win = window.MainWindow()
        qtbot.addWidget(
            w.win, before_close_func=lambda win: setattr(win, "controller", None)
        )
        w.win.show()
        return w.win

    def page(name):
        qtbot.waitUntil(
            lambda: w.win.pages.currentWidget() is getattr(w.win, name), timeout=3000
        )

    def choose(*paths, kind=Kind.TAKEOUT):
        w.win.add_paths(kind, paths)
        qtbot.waitUntil(lambda: not w.win.examining, timeout=3000)

    def upload():
        """Signed in, a zip chosen, immich-go running."""
        w.saved = KEY
        open_()
        page("choose_page")
        choose(w.zip)
        w.win.start_button.click()
        page("upload_page")
        qtbot.waitUntil(lambda: len(w.runs) > 0, timeout=3000)
        return w.runs[-1]

    w.zip = tmp_path / "takeout-20260101T000000Z-1-001.zip"
    with zipfile.ZipFile(w.zip, "w") as z:
        z.writestr("Takeout/Google Photos/a.jpg", b"x")
    w.open, w.page, w.choose, w.upload = open_, page, choose, upload
    yield w


def visible_text(win) -> str:
    out = []
    for child in win.findChildren(QWidget):
        if child.isVisible() and hasattr(child, "text") and child is not win.key_input:
            out.append(child.text())
    return "\n".join(out)


def test_starts_on_key_screen_without_key(world):
    world.open()
    world.page("key_page")


def test_starts_on_choose_screen_with_a_saved_key(world):
    world.saved = KEY
    win = world.open()
    world.page("choose_page")
    assert "a@example.com" in visible_text(win)
    assert "40 GB of 200 GB used" in visible_text(win)


def test_saved_key_rejected_returns_to_key_screen(world, qtbot):
    world.saved, world.account = KEY, KeyRejected("HTTP 401")
    win = world.open()
    qtbot.waitUntil(lambda: "no longer" in win.key_message.text())
    world.page("key_page")


def test_server_down_keeps_key(world, qtbot):
    world.saved, world.account = KEY, ServerUnavailable("HTTP 502")
    win = world.open()
    qtbot.waitUntil(lambda: "reach" in win.key_message.text())
    assert world.forgotten == 0
    # Trying again does not need the key a second time.
    world.account = ACCOUNT
    win.key_button.click()
    world.page("choose_page")


def test_pasted_key(world, qtbot):
    win = world.open()
    win.key_input.setText(f" {KEY}\n")
    win.key_button.click()
    world.page("choose_page")
    assert win.key == KEY
    assert win.key_input.text() == ""


def test_missing_permissions_are_listed(world, qtbot):
    world.account = Account("a", None, 0, ("album.create", "tag.asset"), False)
    win = world.open()
    win.key_input.setText(KEY)
    win.key_button.click()
    qtbot.waitUntil(lambda: "album.create" in win.key_message.text())
    assert "tag.asset" in win.key_message.text()
    world.page("key_page")


def test_key_that_can_delete_is_pointed_out(world, qtbot):
    world.account = Account("a", None, 0, (), True)
    win = world.open()
    win.key_input.setText(KEY)
    win.key_button.click()
    qtbot.waitUntil(lambda: "can delete photos" in win.key_message.text())
    world.page("key_page")
    win.key_button.click()
    world.page("choose_page")


def test_another_key_after_the_delete_note_is_checked_again(world, qtbot):
    world.account = Account("a", None, 0, (), True)
    win = world.open()
    win.key_input.setText(KEY)
    win.key_button.click()
    qtbot.waitUntil(lambda: "can delete photos" in win.key_message.text())
    world.account = KeyRejected("HTTP 401")
    win.key_input.setText("OTHER")
    win.key_button.click()
    qtbot.waitUntil(lambda: "not accepted" in win.key_message.text())
    world.page("key_page")


def test_no_secure_store_is_explained(world):
    world.saves = False
    win = world.open()
    win.key_input.setText(KEY)
    win.key_button.click()
    world.page("choose_page")
    assert "no secure place" in visible_text(win)


def test_remove_key(world):
    world.saved = KEY
    win = world.open()
    world.page("choose_page")
    win.remove_key_button.click()
    world.page("key_page")
    assert (world.forgotten, win.key) == (1, "")


def test_start_disabled_until_source_is_valid(world, tmp_path):
    world.saved = KEY
    win = world.open()
    world.page("choose_page")
    assert not win.start_button.isEnabled()
    bad = tmp_path / "bad.zip"
    bad.write_bytes(b"PK")
    world.choose(bad)
    assert not win.start_button.isEnabled()
    assert "bad.zip can't be opened" in visible_text(win)
    win.clear_button.click()
    world.choose(world.zip)
    assert win.start_button.isEnabled()
    assert "1 zip file" in visible_text(win)


def drop(win, *paths):
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    win.dropEvent(
        QDropEvent(
            QPointF(5, 5),
            Qt.DropAction.CopyAction,
            data,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )


def test_dropping_zips_selects_takeout(world, tmp_path, qtbot):
    (tmp_path / "f").mkdir()
    (tmp_path / "f" / "a.jpg").write_bytes(b"x")
    world.saved = KEY
    win = world.open()
    world.page("choose_page")
    drop(win, tmp_path / "f")
    qtbot.waitUntil(lambda: not win.examining)
    assert win.source.kind is Kind.FOLDER
    assert win.folder_radio.isChecked()
    drop(win, world.zip)
    qtbot.waitUntil(lambda: not win.examining)
    assert win.source.kind is Kind.TAKEOUT
    assert win.takeout_radio.isChecked()
    drop(win, world.zip)
    qtbot.waitUntil(lambda: not win.examining)
    assert win.source.paths == (world.zip,)


def test_drop_is_ignored_while_uploading(world):
    world.upload()
    before = world.win.source
    drop(world.win, world.zip.parent)
    assert world.win.source is before


@pytest.mark.parametrize(
    ("answer", "kind"), [(True, Kind.TAKEOUT), (False, Kind.FOLDER)]
)
def test_takeout_question_changes_kind(world, tmp_path, qtbot, answer, kind):
    f = tmp_path / "f" / "Takeout" / "Google Photos" / "a.jpg"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"x")
    world.saved, world.answers = KEY, [answer]
    win = world.open()
    world.page("choose_page")
    world.choose(tmp_path / "f", kind=Kind.FOLDER)
    qtbot.waitUntil(lambda: win.start_button.isEnabled())
    assert "looks like a Google Takeout" in world.asked[0]
    assert win.source.kind is kind
    assert win.takeout_radio.isChecked() is (kind is Kind.TAKEOUT)


def test_album_box_is_for_folders(world, tmp_path, qtbot):
    (tmp_path / "f").mkdir()
    (tmp_path / "f" / "a.jpg").write_bytes(b"x")
    world.saved = KEY
    win = world.open()
    world.page("choose_page")
    assert not win.album_box.isVisible()
    world.choose(tmp_path / "f", kind=Kind.FOLDER)
    assert win.album_box.isVisible()
    assert not win.album_box.isChecked()
    win.album_box.click()
    win.start_button.click()
    qtbot.waitUntil(lambda: len(world.plans) == 1)
    assert "--folder-as-album=FOLDER" in world.plans[0].argv


def test_warnings_are_asked_about(world, tmp_path):
    third = tmp_path / "takeout-20260101T000000Z-1-003.zip"
    third.write_bytes(world.zip.read_bytes())
    world.saved = KEY
    win = world.open()
    world.page("choose_page")
    world.choose(world.zip, third)
    assert "Part 2" in visible_text(win)
    world.answers = [False]
    win.start_button.click()
    assert "Part 2" in world.asked[0]
    world.page("choose_page")
    assert world.runs == []


def test_download_fails(world, monkeypatch, qtbot):
    def fail(progress, cancelled):
        raise window.installer.InstallFailed("x")

    monkeypatch.setattr(window.installer, "ensure", fail)
    world.saved = KEY
    win = world.open()
    world.page("choose_page")
    world.choose(world.zip)
    win.start_button.click()
    qtbot.waitUntil(lambda: "couldn't be downloaded" in visible_text(win))
    world.page("choose_page")
    assert win.start_button.isEnabled()
    assert world.awake.count("start") == world.awake.count("stop")


# What the terminal shows at the end of immich-go 0.32.0. Its line "Press the
# [enter] key to exit" does not fit in the box.
WAITING = """
└────────╔══════════════Upload completed══════════════╗──────┘
┌────────║                                            ║──────┐
│2026-12-║You can quit the program safely.            ║ogle  │
│Photos/P║                                            ║      │
│2026-12-╚════════════════════════════════════════════╝ogle  │
"""


def test_finish_sends_enter(world, qtbot):
    run = world.upload()
    run.session.feed_bytes(
        b"INF uploaded successfully file=photos:Upload completed.jpg\r\n"
    )
    qtbot.wait(300)
    assert not world.win.finish_button.isVisible()
    run.session.feed_bytes(WAITING.replace("\n", "\r\n").encode())
    qtbot.waitUntil(world.win.finish_button.isVisible)
    assert not world.win.stop_button.isVisible()
    world.win.finish_button.click()
    assert run.written == b"\r"


@pytest.mark.parametrize("outcome", list(Outcome))
def test_only_done_says_complete(world, monkeypatch, outcome):
    monkeypatch.setattr(
        window.result, "read", lambda *a: Result(outcome, 5, 4, 3, 2, ("x.jpg",))
    )
    run = world.upload()
    run.end()
    world.page("done_page")
    win = world.win
    assert ("Upload complete" in visible_text(win)) is (outcome is Outcome.DONE)
    again = outcome not in (Outcome.DONE, Outcome.NOTHING_FOUND)
    assert win.try_again_button.isVisible() is again
    assert win.plans_button.isVisible() is (outcome is Outcome.STORAGE_FULL)
    if outcome is Outcome.UNKNOWN:
        assert "couldn't confirm the result" in visible_text(win)
    win.try_again_button.click()
    world.page("key_page" if outcome is Outcome.KEY_REJECTED else "choose_page")


def test_counts_and_files_are_shown(world, monkeypatch):
    monkeypatch.setattr(
        window.result,
        "read",
        lambda *a: Result(
            Outcome.DONE_WITH_PROBLEMS, 1234, 45, 6, 7, ("bad <b>one.jpg",)
        ),
    )
    run = world.upload()
    run.end()
    world.page("done_page")
    shown = visible_text(world.win)
    for n in ("1,234", "45", "6", "7"):
        assert n in shown
    world.win.files_button.click()
    assert "bad <b>one.jpg" in world.win.files_list.toPlainText()


def test_try_again_keeps_selection(world, qtbot):
    run = world.upload()
    run.end(exit_code=1)
    world.page("done_page")
    world.win.try_again_button.click()
    world.page("choose_page")
    assert world.win.source.paths == (world.zip,)
    qtbot.waitUntil(world.win.start_button.isEnabled)


def test_close_during_upload_asks(world):
    run = world.upload()
    world.answers = [False, True]
    assert world.win.close() is False
    assert run.cancels == 0
    assert world.win.close() is True
    assert run.cancels == 1


def test_stop(world):
    run = world.upload()
    world.answers = [True]
    world.win.stop_button.click()
    world.page("done_page")
    assert run.cancels == 1
    assert "stopped" in visible_text(world.win).lower()


@pytest.mark.parametrize("how", ["end", "stop", "crash", "close"])
def test_stays_awake_only_while_uploading(world, qtbot, how):
    run = world.upload()
    assert world.awake == ["start"]
    world.answers = [True]
    if how == "end":
        run.end()
    elif how == "stop":
        world.win.stop_button.click()
    elif how == "crash":
        run.crash = True
    else:
        world.win.close()
    qtbot.waitUntil(lambda: len(world.awake) > 1)
    assert world.awake == ["start", "stop"]
    if how == "crash":
        world.page("done_page")
        assert "Upload complete" not in visible_text(world.win)


def test_key_never_visible(world, caplog, qtbot):
    caplog.set_level(logging.DEBUG)
    run = world.upload()
    run.crash = True
    world.page("done_page")
    win = world.win
    seen = [w.toolTip() for w in win.findChildren(QWidget)]
    seen += [w.text() for w in win.findChildren(QWidget) if hasattr(w, "text")]
    seen += [win.windowTitle(), caplog.text, win.files_list.toPlainText()]
    assert not any(KEY in s for s in seen)
    assert win.key_input.echoMode() is win.key_input.EchoMode.Password
    for f in settings.data_dir().rglob("*"):
        assert not f.is_file() or KEY.encode() not in f.read_bytes()


def test_takeout_question_is_asked_once(world, tmp_path, qtbot):
    f = tmp_path / "f" / "Takeout" / "Google Photos" / "a.jpg"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"x")
    world.saved, world.answers = KEY, [False]
    win = world.open()
    world.page("choose_page")
    world.choose(tmp_path / "f", kind=Kind.FOLDER)
    win.start_button.click()
    qtbot.waitUntil(lambda: len(world.runs) == 1)
    world.runs[0].end(exit_code=1)
    world.page("done_page")
    win.try_again_button.click()
    qtbot.waitUntil(win.start_button.isEnabled)
    assert len(world.asked) == 1


def test_late_account_check_does_not_leave_the_upload(world, monkeypatch, qtbot):
    """The storage is read again after an upload, while the next one can already start."""
    run = world.upload()
    run.end()
    world.page("done_page")
    late = []
    monkeypatch.setattr(world.win, "_in_background", lambda fn, then: late.append(then))
    world.win.more_button.click()
    monkeypatch.delattr(world.win, "_in_background")
    world.page("choose_page")
    world.choose(world.zip)
    world.win.start_button.click()
    qtbot.waitUntil(lambda: len(world.runs) == 2)
    assert len(late) == 1
    late[0](ACCOUNT, None)
    late[0](None, KeyRejected("HTTP 401"))
    world.page("upload_page")
    assert world.win.key == KEY


def test_storage_is_read_again_after_an_upload(world, qtbot):
    run = world.upload()
    world.account = Account("a@example.com", 200 * 10**9, 90 * 10**9, (), False)
    run.end(exit_code=1)
    world.page("done_page")
    world.win.try_again_button.click()
    qtbot.waitUntil(lambda: "90 GB of 200 GB" in world.win.storage_label.text())


def test_key_removed_meanwhile(world, qtbot):
    run = world.upload()
    run.end(exit_code=1)
    world.page("done_page")
    world.account = KeyRejected("HTTP 401")
    world.win.try_again_button.click()
    world.page("key_page")
    assert world.win.source.paths == (world.zip,)


def test_offline_after_an_upload_keeps_the_selection(world, qtbot):
    run = world.upload()
    run.end(exit_code=1)
    world.page("done_page")
    world.account = ServerUnavailable("x")
    world.win.try_again_button.click()
    world.page("choose_page")
    qtbot.waitUntil(world.win.start_button.isEnabled)


def finished(world, monkeypatch, result) -> None:
    monkeypatch.setattr(window.result, "read", lambda *a: result)
    world.upload().end()
    world.page("done_page")


def test_everything_is_there(world, monkeypatch, qtbot):
    finished(world, monkeypatch, Result(Outcome.DONE, 5, 4))
    qtbot.waitUntil(
        lambda: "Everything you chose is in your account." in visible_text(world.win)
    )


def test_already_there_can_mean_in_the_trash(world, monkeypatch, qtbot):
    world.trashed = 3
    finished(world, monkeypatch, Result(Outcome.DONE, 5, 4))
    qtbot.waitUntil(lambda: "3 items in its trash" in visible_text(world.win))
    assert "Everything" not in visible_text(world.win)


def test_trash_could_not_be_checked(world, monkeypatch, qtbot):
    world.trashed = ServerUnavailable("x")
    finished(world, monkeypatch, Result(Outcome.DONE, 5, 4))
    qtbot.waitUntil(lambda: "couldn't check" in visible_text(world.win))
    assert "Everything" not in visible_text(world.win)


def test_trash_does_not_matter_when_all_files_were_new(world, monkeypatch):
    world.trashed = 3
    finished(world, monkeypatch, Result(Outcome.DONE, 5, 0))
    assert "Everything you chose is in your account." in visible_text(world.win)


def test_photos_from_googles_trash_are_mentioned(world, monkeypatch):
    finished(world, monkeypatch, Result(Outcome.DONE, 5, in_google_trash=2))
    assert "2 photos were left out" in visible_text(world.win)
    assert "Google's trash" in visible_text(world.win)


def test_trying_again_is_not_offered_for_skipped_files(world, monkeypatch):
    r = Result(Outcome.DONE_WITH_PROBLEMS, 5, 0, skipped=1, problem_files=("a.nrw",))
    finished(world, monkeypatch, r)
    assert "can't be uploaded" in visible_text(world.win)
    assert not world.win.try_again_button.isVisible()
    assert world.win.files_button.isVisible()


def test_problem_without_a_failed_file(world, monkeypatch):
    finished(
        world, monkeypatch, Result(Outcome.DONE_WITH_PROBLEMS, 5, other_error=True)
    )
    assert "something went wrong" in visible_text(world.win)
    assert world.win.try_again_button.isVisible()


def test_question_says_what_is_left_out(world, tmp_path):
    world.saved = KEY
    world.open()
    world.page("choose_page")
    (tmp_path / "holiday.jpg").write_bytes(b"x")
    world.answers = [True]
    world.choose(tmp_path, kind=Kind.FOLDER)
    assert "1 other file" in world.asked[0]


# ── Advanced ─────────────────────────────────────────────────


def ready(world, *paths, kind=Kind.TAKEOUT):
    world.saved = KEY
    win = world.open()
    world.page("choose_page")
    world.choose(*(paths or (world.zip,)), kind=kind)
    return win


def a_folder(tmp_path):
    folder = tmp_path / "f"
    folder.mkdir()
    (folder / "a.jpg").write_bytes(b"x")
    return folder


def test_advanced_is_closed_and_shows_the_flags_when_opened(world):
    win = ready(world)
    assert not win.advanced.isVisible()
    assert "--concurrent-tasks" not in visible_text(win)
    win.advanced_button.click()
    assert win.advanced.isVisible()
    shown = visible_text(win)
    assert "--concurrent-tasks" in shown
    assert "--takeout-tag" in shown
    assert "--into-album" not in shown  # only for folders
    assert win.advanced.values() == options.defaults()
    win.advanced_button.click()
    assert not win.advanced.isVisible()


def test_advanced_follows_the_kind(world, tmp_path):
    win = ready(world, a_folder(tmp_path), kind=Kind.FOLDER)
    win.advanced_button.click()
    assert "--into-album" in visible_text(win)
    assert "--takeout-tag" not in visible_text(win)


def test_changes_are_used_counted_and_can_be_undone(world, qtbot):
    win = ready(world)
    win.advanced_button.click()
    assert not win.advanced.reset_button.isEnabled()
    win.advanced.editors["concurrent-tasks"].setValue(8)
    win.advanced.editors["people-tag"].setChecked(False)
    assert "2 changed" in win.advanced_button.text()
    assert "--concurrent-tasks=8" in win.advanced.preview.text()
    win.advanced.reset_button.click()
    assert "changed" not in win.advanced_button.text()
    assert win.advanced.values() == options.defaults()
    win.advanced.editors["concurrent-tasks"].setValue(8)
    win.advanced_button.click()  # closed, but still used and still counted
    assert "1 changed" in win.advanced_button.text()
    win.start_button.click()
    qtbot.waitUntil(lambda: len(world.plans) == 1)
    assert "--concurrent-tasks=8" in world.plans[0].argv


def test_a_wrong_value_stops_the_start(world, qtbot):
    win = ready(world)
    win.advanced_button.click()
    win.advanced.editors["date-range"].setText("2020,2021")
    assert not win.start_button.isEnabled()
    assert "date" in win.choose_message.text()
    win.advanced.editors["date-range"].setText("2020")
    assert win.start_button.isEnabled()
    assert win.choose_message.text() == ""


def test_album_box_and_one_album(world, tmp_path):
    win = ready(world, a_folder(tmp_path), kind=Kind.FOLDER)
    win.advanced_button.click()
    win.advanced.editors["into-album"].setText("X")
    assert win.start_button.isEnabled()
    win.album_box.click()
    assert not win.start_button.isEnabled()
    win.album_box.click()
    assert win.start_button.isEnabled()


def test_scrolling_does_not_change_a_value(world, qtbot):
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication

    win = ready(world)
    win.advanced_button.click()
    for flag in ("concurrent-tasks", "include-type"):
        editor = win.advanced.editors[flag]
        QApplication.sendEvent(
            editor,
            QWheelEvent(
                QPointF(5, 5),
                QPointF(5, 5),
                QPoint(0, 0),
                QPoint(0, -120),
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            ),
        )
    assert win.advanced.values() == options.defaults()


def test_summary_mentions_files_left_out_by_the_options(world, monkeypatch, qtbot):
    monkeypatch.setattr(window.result, "read", lambda *a: Result(Outcome.DONE, 5))
    win = ready(world)
    win.advanced_button.click()
    win.advanced.editors["include-archived"].setChecked(False)
    win.start_button.click()
    qtbot.waitUntil(lambda: len(world.runs) == 1)
    world.runs[0].end()
    world.page("done_page")
    assert "Everything you chose" not in visible_text(win)
    assert "advanced options" in visible_text(win)


def test_skipped_because_of_the_options(world, monkeypatch, qtbot):
    r = Result(Outcome.DONE_WITH_PROBLEMS, 5, skipped=2, problem_files=("a.jpg",))
    monkeypatch.setattr(window.result, "read", lambda *a: r)
    win = ready(world)
    win.advanced.editors["date-range"].setText("2020")
    win.start_button.click()
    qtbot.waitUntil(lambda: len(world.runs) == 1)
    world.runs[0].end()
    world.page("done_page")
    assert "left out by your advanced options, or can't be" in visible_text(win)
