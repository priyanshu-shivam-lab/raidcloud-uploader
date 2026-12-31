"""The four screens: key, choose, upload, summary.

What they decide is in the other modules; this one only connects them.
"""

import logging
import re
import threading
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.run_engine import RunController
from gui.widgets.terminal_canvas import TerminalCanvas
from raidcloud import account, command, installer, keystore, options, result, settings
from raidcloud.advanced import AdvancedPanel
from raidcloud.awake import KeepAwake
from raidcloud.result import Outcome, Result
from raidcloud.source import Check, Kind, Source, as_takeout, check, make_source
from theme import connect_system_theme_changes, theme_tokens

_log = logging.getLogger("raidcloud_uploader.raidcloud")

# The box immich-go shows at the end, when it waits for Enter. Its text is cut
# off, so the title in the border is what to look for.
_WAITS_FOR_ENTER = re.compile("[═─]Upload completed[═─]")
_KEPT_LOGS = 20

_OUTCOMES = {
    Outcome.DONE: ("Upload complete", "Everything you chose is in your account."),
    Outcome.DONE_WITH_PROBLEMS: (
        "Finished, but some files were not uploaded",
        "Try again sends only the files that are missing.",
    ),
    Outcome.NOTHING_FOUND: (
        "Nothing was uploaded",
        "There were no photos or videos to upload in what you chose.",
    ),
    Outcome.STORAGE_FULL: (
        "Your storage is full",
        "Some files did not fit. Get more storage, then try again: only the missing files are sent.",
    ),
    Outcome.KEY_REJECTED: (
        "Your API key no longer works",
        "It may have been removed in the photo app. Try again asks for a new one.",
    ),
    Outcome.STOPPED: (
        "Upload stopped",
        "What was already uploaded is kept. Try again continues with the rest.",
    ),
    Outcome.FAILED: (
        "The upload didn't work",
        "Check your internet connection and try again. The log has the details.",
    ),
    Outcome.UNKNOWN: (
        "Finished, but we couldn't confirm the result",
        "Try again checks every file and sends only what is missing. The log has the details.",
    ),
}


def size_text(n: int) -> str:
    """Like the website: 1 GB is 1000 MB."""
    value = float(n)
    for unit in ("bytes", "KB", "MB", "GB"):
        if value < 999.5:
            break
        value /= 1000
    else:
        unit = "TB"
    return (
        f"{value:.0f} {unit}"
        if value >= 10 or unit == "bytes"
        else f"{value:.1f} {unit}"
    )


def source_text(source: Source) -> str:
    n = len(source.paths)
    zips = all(p.suffix.lower() == ".zip" for p in source.paths)
    what = (
        "zip file"
        if zips
        else "folder"
        if all(p.is_dir() for p in source.paths)
        else "item"
    )
    return f"{n} {what}{'' if n == 1 else 's'}, {size_text(source.total_bytes)}"


def result_text(
    r: Result, trashed: int | None, left_out: bool = False
) -> tuple[str, str]:
    """Title and text of the summary.

    ``trashed`` is how many items the account has in its trash, None if that is
    not known. For immich-go a photo in the trash is there already, but the
    server is going to delete it. ``left_out`` is whether the customer changed
    options that can leave files out.
    """
    title, text = _OUTCOMES[r.outcome]
    lines = [text]
    if r.outcome is Outcome.DONE_WITH_PROBLEMS and not r.failed:
        if r.other_error:
            title = "Finished, but something went wrong"
            lines = [
                "Some files or albums may be missing. Try again sends only what is missing."
            ]
        else:
            lines = []
    if r.outcome in (Outcome.DONE_WITH_PROBLEMS, Outcome.NOTHING_FOUND) and r.skipped:
        lines.append(
            "Skipped files were left out by your advanced options, or can't be "
            "uploaded, for example because they are not photos or videos. Keep your "
            "own copy of them."
            if left_out
            else "Skipped files can't be uploaded, for example because they are not photos "
            "or videos. Keep your own copy of them."
        )
    if r.already_there and trashed != 0 and r.outcome is Outcome.DONE:
        lines = ["Your files are uploaded, or were already in your account."]
    if left_out and r.outcome is Outcome.DONE:
        lines = [
            "The files are in your account, except any that your advanced options "
            "left out."
        ]
    if r.already_there and trashed:
        items = "1 item" if trashed == 1 else f"{trashed:,} items"
        lines.append(
            f"Your account has {items} in its trash. If photos you chose are among them, "
            "restore them in the photo app before they are deleted."
        )
    elif r.already_there and trashed is None and r.outcome is Outcome.DONE:
        lines.append(
            "We couldn't check your account's trash. Look there before you delete "
            "your own copies."
        )
    if r.in_google_trash:
        photos = (
            "1 photo was"
            if r.in_google_trash == 1
            else f"{r.in_google_trash:,} photos were"
        )
        lines.append(f"{photos} left out because of being in Google's trash.")
    return title, "\n\n".join(lines)


class _Work(QObject):
    """Runs a function on another thread and hands its result to this one.

    A daemon thread, not a QThread: closing the window must not have to wait
    for a server that does not answer.
    """

    finished = Signal(object, object)  # result, exception
    progress = Signal(int)

    def __init__(self, parent: QObject, fn: Callable[["_Work"], Any]) -> None:
        super().__init__(parent)
        self._fn = fn
        self.cancelled = False

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        value, error = None, None
        try:
            value = self._fn(self)
        except Exception as e:
            error = e
        try:
            self.finished.emit(value, error)
        except RuntimeError:
            pass  # the window is gone


def _label(text: str = "", name: str = "") -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    if name:
        label.setObjectName(name)
    return label


def _button(
    text: str, on_click: Callable[[], Any], primary: bool = False
) -> QPushButton:
    button = QPushButton(text)
    if primary:
        button.setObjectName("BtnRun")
    button.clicked.connect(lambda: on_click())
    return button


def _row(*items: QWidget | None) -> QHBoxLayout:
    """Widgets next to each other; None is the space between them."""
    row = QHBoxLayout()
    row.setSpacing(8)
    for item in items:
        if item is None:
            row.addStretch(1)
        else:
            row.addWidget(item)
    return row


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.key = ""
        self.account: account.Account | None = None
        self.source: Source | None = None
        self.checked: Check | None = None
        self.examining = False
        self.controller: Any = None
        self._examination: _Work | None = None
        self._install: _Work | None = None
        self._delete_note_for = ""
        self._not_a_takeout: tuple[Path, ...] = ()
        self._log_file: Path | None = None
        self._at_the_end = False
        self._left_out = False
        self._height_before = 640
        self._trash_check: _Work | None = None
        self._awake = KeepAwake()
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(120)
        self._poll_timer.timeout.connect(self._poll)

        self.setWindowTitle(settings.WINDOW_TITLE)
        self.setAcceptDrops(True)
        self.resize(860, 640)
        self.pages = QStackedWidget()
        self.setCentralWidget(self.pages)
        self.key_page = self._build_key_page()
        self.choose_page = self._build_choose_page()
        self.upload_page = self._build_upload_page()
        self.done_page = self._build_done_page()
        for page in (self.key_page, self.choose_page, self.upload_page, self.done_page):
            self.pages.addWidget(page)
        self.refresh_colours()
        connect_system_theme_changes(self.refresh_colours)

        self.key = keystore.load()
        if self.key:
            self._check_key(self.key, saved=True)

    # ── Building ─────────────────────────────────────────────

    @staticmethod
    def _page(narrow: bool = False) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        outer = QHBoxLayout(page)
        outer.setContentsMargins(32, 28, 32, 28)
        inner = QVBoxLayout()
        inner.setSpacing(14)
        if narrow:
            box = QWidget()
            box.setMaximumWidth(560)
            box.setLayout(inner)
            inner.setContentsMargins(0, 0, 0, 0)
            outer.addStretch(1)
            outer.addWidget(box, 8)
            outer.addStretch(1)
        else:
            outer.addLayout(inner)
        return page, inner

    def _build_key_page(self) -> QWidget:
        page, box = self._page(narrow=True)
        self.key_input = QLineEdit()
        self.key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_input.setPlaceholderText("Paste your API key")
        self.key_input.setAccessibleName("API key")
        self.key_input.returnPressed.connect(self._key_entered)
        self.key_button = _button("Continue", self._key_entered, primary=True)
        self.key_message = _label(name="Message")
        box.addStretch(1)
        box.addWidget(_label("Connect to your photo account", "PageTitle"))
        box.addWidget(
            _label("In the photo app: Account settings, API Keys, New API Key.")
        )
        box.addWidget(self.key_input)
        box.addWidget(self.key_message)
        box.addLayout(_row(None, self.key_button))
        box.addStretch(2)
        return page

    def _build_choose_page(self) -> QWidget:
        page, box = self._page()
        self.account_label = _label(name="FieldLabel")
        self.storage_label = _label()
        self.remove_key_button = _button("Remove key", self._remove_key)
        who = QVBoxLayout()
        who.setSpacing(2)
        who.addWidget(self.account_label)
        who.addWidget(self.storage_label)
        top = QHBoxLayout()
        top.addLayout(who, 1)
        top.addWidget(self.remove_key_button, 0, Qt.AlignmentFlag.AlignTop)

        self.takeout_radio = QRadioButton("Google Photos Takeout (.zip files)")
        self.folder_radio = QRadioButton("Folder of photos and videos")
        self.takeout_radio.setChecked(True)
        self._kinds = QButtonGroup(self)
        self._kinds.addButton(self.takeout_radio)
        self._kinds.addButton(self.folder_radio)
        self.takeout_radio.clicked.connect(self._kind_clicked)
        self.folder_radio.clicked.connect(self._kind_clicked)

        self.choose_button = _button("Choose files…", self._choose)
        self.clear_button = _button("Clear", self._clear)
        self.drop_label = _label("or drop them here")
        self.source_label = _label(name="FieldLabel")
        self.source_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.drop_area = QFrame()
        self.drop_area.setObjectName("DropArea")
        area = QVBoxLayout(self.drop_area)
        area.setContentsMargins(24, 24, 24, 24)
        area.setSpacing(12)
        area.addStretch(1)
        area.addLayout(
            _row(None, self.choose_button, self.drop_label, self.clear_button, None)
        )
        area.addWidget(self.source_label)
        area.addStretch(1)

        self.album_box = QCheckBox("Make an album for each folder")
        self.advanced_button = _button("Advanced", self._advanced_clicked)
        self.advanced = AdvancedPanel()
        self.advanced.setVisible(False)
        self.choose_message = _label(name="Message")
        self.start_button = _button("Start upload", self._start, primary=True)

        box.addLayout(top)
        box.addWidget(_label("What do you want to upload?", "PageTitle"))
        box.addWidget(self.takeout_radio)
        box.addWidget(self.folder_radio)
        box.addWidget(self.drop_area, 1)
        box.addWidget(self.album_box)
        box.addWidget(self.advanced, 4)
        box.addWidget(self.choose_message)
        box.addLayout(_row(self.advanced_button, None, self.start_button))
        self.album_box.toggled.connect(self._show_source)
        self.advanced.changed.connect(self._show_source)
        self._show_source()
        return page

    def _build_upload_page(self) -> QWidget:
        page, box = self._page()
        self.upload_title = _label("Uploading", "PageTitle")
        self.progress = QProgressBar()
        self.terminal = TerminalCanvas()
        self.finish_button = _button("Finish", self._finish_clicked, primary=True)
        self.stop_button = _button("Stop", self._stop_clicked)
        box.addWidget(self.upload_title)
        box.addWidget(self.progress)
        box.addWidget(self.terminal, 1)
        self.filler = QWidget()  # in the terminal's place until there is one
        box.addWidget(self.filler, 1)
        self.upload_hint = _label(
            "You can stop and continue later. Keep this computer on."
        )
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.upload_hint, 1)
        row.addWidget(self.stop_button)
        row.addWidget(self.finish_button)
        box.addLayout(row)
        return page

    def _build_done_page(self) -> QWidget:
        page, box = self._page(narrow=True)
        self.done_title = _label(name="PageTitle")
        self.done_text = _label()
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        self._counts: dict[str, QLabel] = {}
        for i, (field, text) in enumerate(
            (
                ("uploaded", "Uploaded"),
                ("already_there", "Already in your account"),
                ("skipped", "Skipped"),
                ("failed", "Failed"),
            )
        ):
            number = _label("0", "FieldLabel")
            number.setAlignment(Qt.AlignmentFlag.AlignRight)
            self._counts[field] = number
            name = _label(text)
            name.setWordWrap(False)
            grid.addWidget(name, i, 0)
            grid.addWidget(number, i, 1)
        self.files_list = QPlainTextEdit()
        self.files_list.setReadOnly(True)
        self.files_button = _button("Show which files", self._show_files)
        self.log_button = _button("Open log", self._open_log)
        self.plans_button = _button(
            "Get more storage",
            lambda: QDesktopServices.openUrl(QUrl(settings.PLANS_URL)),
        )
        self.try_again_button = _button("Try again", self._try_again, primary=True)
        self.more_button = _button("Upload something else", self._upload_more)
        box.addStretch(1)
        box.addWidget(self.done_title)
        box.addWidget(self.done_text)
        box.addLayout(grid)
        box.addWidget(self.files_list, 4)
        box.addLayout(_row(self.files_button, self.log_button, None))
        box.addLayout(
            _row(None, self.more_button, self.plans_button, self.try_again_button)
        )
        box.addStretch(1)
        return page

    def refresh_colours(self, *_: object) -> None:
        """RaidCloud's blue on top of the theme."""
        app = QApplication.instance()
        dark = app is not None and app.property("theme") == "dark"
        t = theme_tokens("dark" if dark else "light")
        blue, hover, line = (
            ("#2563EB", "#1D4ED8", "#3B82F6")
            if dark
            else ("#233F7B", "#1A3061", "#233F7B")
        )
        self.setStyleSheet(
            f"""
            QLabel {{ color: {t["text"]}; font-size: 14px; }}
            QLabel#PageTitle {{ font-size: 22px; font-weight: 600; }}
            QLabel#FieldLabel {{ font-weight: 600; }}
            QLabel#Message {{ color: {t["warning"]}; }}
            QRadioButton, QCheckBox {{ color: {t["text"]}; font-size: 14px; spacing: 8px; }}
            QFrame#DropArea {{
                border: 1px dashed {t["border_strong"]}; border-radius: 8px;
                background: {t["surface"]};
            }}
            QPushButton#BtnRun {{ background: {blue}; border: 1px solid {blue}; color: #FFFFFF; }}
            QPushButton#BtnRun:hover {{ background: {hover}; }}
            QPushButton#BtnRun:disabled {{
                background: {t["button_bg"]}; border-color: {t["border"]}; color: {t["text_faint"]};
            }}
            QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QPushButton:focus {{ border: 1px solid {line}; }}
            QRadioButton::indicator:checked, QCheckBox::indicator:checked {{
                background-color: {blue}; border-color: {blue};
            }}
            QLabel#Flag {{ font-family: monospace; font-size: 12px; color: {t["text_faint"]}; }}
            QProgressBar::chunk {{ background: {blue}; }}
            """
        )
        self.terminal.refresh_theme()

    # ── Small helpers ────────────────────────────────────────

    def _ask(self, text: str, yes: str) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle(settings.APP_NAME)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(text)
        button = box.addButton(yes, QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole))
        box.exec()
        return box.clickedButton() is button

    def _in_background(
        self, fn: Callable[[_Work], Any], then: Callable[[Any, Exception | None], None]
    ) -> _Work:
        work = _Work(self, fn)
        work.finished.connect(then)
        work.finished.connect(work.deleteLater)
        work.start()
        return work

    @staticmethod
    def _message(label: QLabel, text: str) -> None:
        label.setText(text)
        label.setVisible(bool(text))

    # ── Key ──────────────────────────────────────────────────

    def _key_entered(self) -> None:
        typed = account.clean_key(self.key_input.text())
        if typed:
            self._check_key(typed, saved=False)
        elif self.key:
            self._check_key(self.key, saved=True)
        else:
            self._message(self.key_message, "Paste your API key first.")

    def _check_key(self, key: str, saved: bool) -> None:
        self.key_button.setEnabled(False)
        self.key_input.setEnabled(False)
        self._message(self.key_message, "Checking your key…")
        self._in_background(
            lambda _: account.check_key(key),
            lambda found, error: self._key_checked(key, saved, found, error),
        )

    def _key_checked(
        self,
        key: str,
        saved: bool,
        found: account.Account | None,
        error: Exception | None,
    ) -> None:
        self.key_button.setEnabled(True)
        self.key_input.setEnabled(True)
        if isinstance(error, account.KeyRejected):
            if saved:
                self._ask_for_new_key(
                    "Your saved API key no longer works. Paste a new one."
                )
            else:
                self._message(
                    self.key_message,
                    "This API key was not accepted. Copy it again from the photo app.",
                )
            return
        if error is not None or found is None:
            _log.warning("Checking the key failed: %s", type(error).__name__)
            if saved:
                self.key_input.setPlaceholderText("Your saved key is used")
            self._message(
                self.key_message,
                "We can't reach the server. Check your internet connection, then press Continue.",
            )
            return
        if found.missing_permissions:
            self._message(
                self.key_message,
                "This key is missing permissions. Edit it in the photo app and add: "
                + ", ".join(found.missing_permissions),
            )
            return
        if found.can_delete and not saved and self._delete_note_for != key:
            self._delete_note_for = key
            self._message(
                self.key_message,
                "This key can delete photos. A key without delete permission is safer. "
                "Press Continue to use it anyway.",
            )
            return

        kept = saved or keystore.save(key)
        self.key, self._delete_note_for = key, ""
        self._show_account(found)
        self.key_input.clear()
        self.key_input.setPlaceholderText("Paste your API key")
        self._message(self.key_message, "")
        self._show_choose_page()
        if self.source is not None:
            self._examine(self.source)  # the free storage may have changed
        elif not kept:
            self._message(
                self.choose_message,
                "This computer has no secure place to keep the key, "
                "so you'll be asked for it each time.",
            )

    def _show_account(self, found: account.Account) -> None:
        self.account = found
        self.account_label.setText(found.email)
        used = size_text(found.quota_used)
        self.storage_label.setText(
            f"Storage: {used} used"
            if found.quota_total is None
            else f"Storage: {used} of {size_text(found.quota_total)} used"
        )

    def _show_choose_page(self) -> None:
        self.pages.setCurrentWidget(self.choose_page)
        self.choose_button.setFocus()

    def _remove_key(self) -> None:
        keystore.forget()
        self.key, self.account = "", None
        self._clear()
        self._message(self.key_message, "")
        self.pages.setCurrentWidget(self.key_page)

    # ── Choose ───────────────────────────────────────────────

    def _kind_clicked(self) -> None:
        if self.source is not None and self.source.kind is not self._kind():
            self._clear()
        self._show_source()

    def _choose(self) -> None:
        if self.takeout_radio.isChecked():
            names, _ = QFileDialog.getOpenFileNames(
                self,
                "Choose all parts of your Takeout",
                "",
                "Google Takeout (*.zip *.tgz *.tar.gz);;All files (*)",
            )
            self.add_paths(Kind.TAKEOUT, map(Path, names))
        elif name := QFileDialog.getExistingDirectory(self, "Choose a folder"):
            self.add_paths(Kind.FOLDER, [Path(name)])

    def add_paths(self, kind: Kind, paths: Iterable[Path]) -> None:
        """Add to what is chosen, or start over when it is of the other kind."""
        paths = list(paths)
        if not paths:
            return
        if self.source is not None and self.source.kind is kind:
            paths += self.source.paths
        self._examine(Source(kind, tuple(paths), 0))

    def _examine(self, wanted: Source, as_zips: bool = False) -> None:
        """Measure and check the files on another thread: it can be a large folder."""
        free = self.account.free_bytes if self.account else None

        def work(_: _Work) -> tuple[Source, Check]:
            source = (
                as_takeout(wanted)
                if as_zips
                else make_source(wanted.kind, wanted.paths)
            )
            return source, check(source, free)

        self.examining = True
        self.checked = None
        self.source = wanted
        self._show_source()
        self._examination = job = self._in_background(
            work, lambda found, error: self._examined(job, found, error)
        )

    def _examined(
        self, job: _Work, found: tuple[Source, Check] | None, error: Exception | None
    ) -> None:
        if job is not self._examination:
            return  # something else was chosen meanwhile
        self.examining = False
        if error is not None or found is None:
            _log.error("Checking the files failed: %s", type(error).__name__)
            self._clear()
            self._message(
                self.choose_message, "These files can't be read. Choose them again."
            )
            return
        self.source, self.checked = found
        self._show_source()
        if (
            not self.checked.looks_like_takeout
            or self.source.paths == self._not_a_takeout
        ):
            return
        question = "This looks like a Google Takeout. Upload it as one, so dates and albums are kept?"
        if n := self.checked.left_out:
            what = "1 other file" if n == 1 else f"{n:,} other files"
            question += f"\n\n{what} in this folder won't be uploaded then."
        if self._ask(question, "Upload as Takeout"):
            self._examine(self.source, as_zips=True)
        else:
            self._not_a_takeout = self.source.paths

    def _clear(self) -> None:
        self.source, self.checked, self.examining = None, None, False
        self._examination = None
        self._show_source()

    def _advanced_clicked(self) -> None:
        opening = self.advanced.isHidden()
        if not (self.isMaximized() or self.isFullScreen()):
            if opening:
                self._height_before = self.height()
                room = self.screen().availableGeometry().height() - 60
                self.resize(self.width(), max(self.height(), min(860, room)))
            else:
                self.resize(self.width(), self._height_before)
        self.advanced.setVisible(opening)
        self._show_source()

    def _show_source(self, *_: object) -> None:
        """Bring the choose screen in line with what is chosen."""
        source, checked = self.source, self.checked
        if source is not None:
            takeout = source.kind is Kind.TAKEOUT
            (self.takeout_radio if takeout else self.folder_radio).setChecked(True)
        takeout = self.takeout_radio.isChecked()
        self.choose_button.setText("Choose files…" if takeout else "Choose folder…")
        self.drop_label.setText("or drop them here" if takeout else "or drop it here")
        self.album_box.setVisible(not takeout)
        self.clear_button.setVisible(source is not None)
        text = "Nothing chosen yet"
        if source is not None:
            text = source_text(source) if checked is not None else "Checking the files…"
        self.source_label.setText(text)
        self.advanced.show_for(self._kind(), self.album_box.isChecked())
        n = self.advanced.changes()
        arrow = "▸" if self.advanced.isHidden() else "▾"
        self.advanced_button.setText(
            f"{arrow} Advanced" + (f" ({n} changed)" if n else "")
        )
        wrong = tuple(self.advanced.problems())
        messages = wrong + (checked.errors + checked.warnings if checked else ())
        self._message(self.choose_message, "\n".join(messages))
        self.start_button.setEnabled(
            checked is not None and not checked.errors and not wrong
        )

    def _kind(self) -> Kind:
        return Kind.TAKEOUT if self.takeout_radio.isChecked() else Kind.FOLDER

    def dragEnterEvent(self, event) -> None:
        if (
            self.pages.currentWidget() is self.choose_page
            and event.mimeData().hasUrls()
        ):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        if self.pages.currentWidget() is not self.choose_page:
            return
        paths = [
            Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()
        ]
        if not paths:
            return
        event.acceptProposedAction()
        folders = all(p.is_dir() for p in paths)
        self.add_paths(Kind.FOLDER if folders else Kind.TAKEOUT, paths)

    # ── Upload ───────────────────────────────────────────────

    def _start(self) -> None:
        if not self.start_button.isEnabled() or self.checked is None:
            return
        if self.checked.warnings and not self._ask(
            "\n\n".join(self.checked.warnings) + "\n\nStart anyway?", "Start anyway"
        ):
            return
        self.upload_title.setText("Getting ready")
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self.terminal.setVisible(False)
        self.filler.setVisible(True)
        self.finish_button.setVisible(False)
        self.stop_button.setEnabled(True)
        self.stop_button.setVisible(True)
        self.upload_hint.setText(
            "You can stop and continue later. Keep this computer on."
        )
        self._at_the_end = False
        self.pages.setCurrentWidget(self.upload_page)
        self._install = job = self._in_background(
            lambda work: installer.ensure(work.progress.emit, lambda: work.cancelled),
            lambda binary, error: self._installed(job, binary, error),
        )
        job.progress.connect(self.progress.setValue)

    def _installed(
        self, job: _Work, binary: str | None, error: Exception | None
    ) -> None:
        if job is not self._install:
            return
        self._install = None
        if job.cancelled:
            self._show_choose_page()
            return
        problem = "The upload tool couldn't be downloaded. Check your internet connection and try again."
        if error is None and binary:
            try:
                self._run(binary)
                return
            except Exception as e:
                # Not its text: it can contain what it was started with.
                error = e
                problem = "The upload couldn't be started. Try again."
                self._awake.stop()
        _log.error("The upload did not start: %s", type(error).__name__)
        self._show_choose_page()
        self._message(self.choose_message, problem)

    def _run(self, binary: str) -> None:
        assert self.source is not None
        source = Source(
            self.source.kind,
            self.source.paths,
            self.source.total_bytes,
            self.source.kind is Kind.FOLDER and self.album_box.isChecked(),
        )
        logs = settings.data_dir() / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        for old in sorted(logs.glob("upload-*.log"))[: -(_KEPT_LOGS - 1)]:
            old.unlink(missing_ok=True)
        self._log_file = logs / f"upload-{datetime.now():%Y%m%d-%H%M%S}.log"  # noqa: DTZ005
        values = self.advanced.values()
        plan = command.build(source, self.key, binary, self._log_file, values)
        self._left_out = options.leaves_files_out(source.kind, values)

        self.upload_title.setText("Uploading")
        self.progress.setVisible(False)
        self.filler.setVisible(False)
        self.terminal.setVisible(True)
        cols, rows = self.terminal.current_grid_size()
        self._awake.start()
        # Our own folder: immich-go reads a settings file from where it runs.
        self.controller = RunController.start(
            plan, cols=cols, rows=rows, working_dir=str(settings.data_dir())
        )
        self.terminal.attach_session(self.controller.session)
        self.terminal.setFocus()
        self._poll_timer.start()

    def _poll(self) -> None:
        if self.controller is None:
            return
        try:
            record = self.controller.poll()
            waiting = _WAITS_FOR_ENTER.search(
                self.controller.session.viewport_plain_text()
            )
        except Exception as e:
            _log.error("Lost track of the upload: %s", type(e).__name__)
            self._ended(None, False)
            return
        if record is not None:
            self._ended(record, False)
        elif waiting and not self._at_the_end:
            self._at_the_end = True
            self.upload_title.setText(
                "Upload finished. Press Finish to see the result."
            )
            self.finish_button.setVisible(True)
            self.stop_button.setVisible(False)
            self.upload_hint.setText("")

    def _finish_clicked(self) -> None:
        if self.controller is not None:
            self.finish_button.setVisible(False)
            self.controller.write_bytes(b"\r")

    def _stop_clicked(self) -> None:
        if self._install is not None:
            self._install.cancelled = True
            self.stop_button.setEnabled(False)
        elif self.controller is not None and self._ask(
            "Stop the upload? What is already uploaded is kept, and you can continue later.",
            "Stop",
        ):
            self._cancel()

    def _cancel(self) -> None:
        controller = self.controller
        if controller is None:
            return  # it ended while the question was open
        record = None
        try:
            record = controller.cancel()
        except Exception as e:
            _log.error("Stopping failed: %s", type(e).__name__)
        self._ended(record, True)

    def _ended(self, record: Any, cancelled: bool) -> None:
        self._poll_timer.stop()
        self.controller = None
        self._awake.stop()
        self.terminal.set_interactive(False)
        console = self._read(
            Path(record.log_path) if record and record.log_path else None
        )
        code = record.exit_code if record else None
        self._show_result(
            result.read(console, self._read(self._log_file), code, cancelled)
        )

    @staticmethod
    def _read(path: Path | None) -> str:
        try:
            return path.read_text(encoding="utf-8", errors="replace") if path else ""
        except OSError:
            return ""

    # ── Summary ──────────────────────────────────────────────

    def _show_result(self, r: Result) -> None:
        self._trash_check = None
        title, text = result_text(r, 0, self._left_out)
        if r.already_there and r.outcome in (
            Outcome.DONE,
            Outcome.DONE_WITH_PROBLEMS,
        ):
            if r.outcome is Outcome.DONE:
                text = "Checking your account's trash…"
            key = self.key
            self._trash_check = job = self._in_background(
                lambda _: account.trashed_count(key),
                lambda trashed, error: self._trash_checked(job, r, trashed),
            )
        self.done_title.setText(title)
        self.done_text.setText(text)
        for field, number in self._counts.items():
            number.setText(f"{getattr(r, field):,}")
        self.files_list.setPlainText("\n".join(r.problem_files))
        self.files_list.setVisible(False)
        self.files_button.setVisible(bool(r.problem_files))
        self.log_button.setVisible(r.outcome is not Outcome.DONE)
        self.plans_button.setVisible(r.outcome is Outcome.STORAGE_FULL)
        only_skipped = r.skipped > 0 and not r.failed and not r.other_error
        self.try_again_button.setVisible(
            r.outcome not in (Outcome.DONE, Outcome.NOTHING_FOUND)
            and not (r.outcome is Outcome.DONE_WITH_PROBLEMS and only_skipped)
        )
        self._outcome = r.outcome
        self.pages.setCurrentWidget(self.done_page)

    def _trash_checked(self, job: _Work, r: Result, trashed: int | None) -> None:
        if job is self._trash_check:  # not about an earlier upload
            self.done_text.setText(result_text(r, trashed, self._left_out)[1])

    def _show_files(self) -> None:
        self.files_list.setVisible(True)
        self.files_button.setVisible(False)

    def _open_log(self) -> None:
        if self._log_file is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._log_file)))

    def _try_again(self) -> None:
        if self._outcome is Outcome.KEY_REJECTED:
            self._ask_for_new_key("Paste a new API key. Your files stay chosen.")
            return
        self._back_to_choose()

    def _upload_more(self) -> None:
        self._clear()
        self._back_to_choose()

    def _back_to_choose(self) -> None:
        self.checked = None
        self._show_source()
        self._show_choose_page()
        # The storage used has changed. This also finds a key that was removed.
        key = self.key
        self._in_background(lambda _: account.check_key(key), self._account_read_again)

    def _account_read_again(
        self, found: account.Account | None, error: Exception | None
    ) -> None:
        if self.pages.currentWidget() is not self.choose_page:
            return  # the next upload has already started, or the key was removed
        if isinstance(error, account.KeyRejected):
            self._ask_for_new_key(
                "Your saved API key no longer works. Paste a new one."
            )
            return
        if found is not None:
            self._show_account(found)
        if self.source is not None and self.checked is None and not self.examining:
            self._examine(self.source)

    def _ask_for_new_key(self, text: str) -> None:
        """Back to the first screen. The chosen files stay chosen."""
        keystore.forget()
        self.key = ""
        self._message(self.key_message, text)
        self.pages.setCurrentWidget(self.key_page)

    def closeEvent(self, event) -> None:
        if self.controller is not None:
            if not self._ask(
                "An upload is running. Close and stop it? You can continue later.",
                "Stop and close",
            ):
                event.ignore()
                return
            self._cancel()
        if self._install is not None:
            self._install.cancelled = True
        event.accept()
