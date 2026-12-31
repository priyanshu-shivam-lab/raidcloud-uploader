"""The part of the choose screen with immich-go's options."""

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from raidcloud import command, options
from raidcloud.source import Kind


class _NoWheel(QObject):
    """Scrolling the list must not change the value under the mouse."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() is QEvent.Type.Wheel:
            event.ignore()
            return True
        return super().eventFilter(watched, event)


class AdvancedPanel(QWidget):
    changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.kind = Kind.TAKEOUT
        self.album_per_folder = False
        self.editors: dict[str, QWidget] = {}
        self._get: dict[str, Callable[[], options.Value]] = {}
        self._set: dict[str, Callable] = {}
        self._rows: dict[str, tuple[QWidget, ...]] = {}
        self._no_wheel = _NoWheel(self)

        rows = QWidget()
        rows.setObjectName("OptionRows")
        grid = QGridLayout(rows)
        grid.setContentsMargins(12, 12, 12, 12)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(2, 1)
        for i, option in enumerate(o for o in options.ALL if o.shown):
            label = QLabel(option.label)
            label.setWordWrap(True)
            flag = QLabel(f"--{option.flag}")
            flag.setObjectName("Flag")
            editor = self._editor(option)
            editor.setAccessibleName(option.label)
            grid.addWidget(label, i, 0)
            grid.addWidget(flag, i, 1)
            grid.addWidget(editor, i, 2)
            self.editors[option.flag] = editor
            self._rows[option.flag] = (label, flag, editor)
        grid.setRowStretch(len(self._rows), 1)

        area = QScrollArea()
        area.setObjectName("OptionArea")
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(rows)
        self.preview = QLabel()
        self.preview.setObjectName("Flag")
        self.preview.setTextFormat(Qt.TextFormat.PlainText)
        self.preview.setWordWrap(True)
        self.preview.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.reset_button = QPushButton("Use RaidCloud's settings")
        self.reset_button.clicked.connect(lambda: self.reset())
        below = QHBoxLayout()
        below.addWidget(self.preview, 1)
        below.addWidget(self.reset_button, 0, Qt.AlignmentFlag.AlignTop)

        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        box.addWidget(area, 1)
        box.addLayout(below)
        self.reset()

    def _editor(self, option: options.Option) -> QWidget:
        """The input for one option, and how to read and set it."""
        if option.type == "bool":
            check = QCheckBox()
            check.toggled.connect(self._edited)
            editor, get, set_ = check, check.isChecked, check.setChecked
        elif option.type == "int":
            spin = QSpinBox()
            spin.setRange(option.minimum, option.maximum)
            spin.valueChanged.connect(self._edited)
            editor, get, set_ = spin, spin.value, spin.setValue
        elif option.type == "enum":
            combo = QComboBox()
            combo.addItems(option.choices)
            combo.currentTextChanged.connect(self._edited)
            editor, get, set_ = combo, combo.currentText, combo.setCurrentText
        elif option.type == "lines_repeat":
            lines = QPlainTextEdit()
            lines.setPlaceholderText(option.placeholder)
            lines.setFixedHeight(64)
            lines.setTabChangesFocus(True)
            lines.textChanged.connect(self._edited)
            editor, get, set_ = lines, lines.toPlainText, lines.setPlainText
        else:
            line = QLineEdit()
            line.setPlaceholderText(option.placeholder)
            line.textChanged.connect(self._edited)
            editor, get, set_ = line, line.text, line.setText
        if isinstance(editor, QSpinBox | QComboBox):
            editor.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            editor.installEventFilter(self._no_wheel)
        self._get[option.flag], self._set[option.flag] = get, set_
        return editor

    def values(self) -> dict[str, options.Value]:
        """All options, also those not shown."""
        return options.defaults() | {flag: get() for flag, get in self._get.items()}

    def problems(self) -> list[str]:
        return options.problems(self.kind, self.values(), self.album_per_folder)

    def changes(self) -> int:
        return len(options.changed(self.kind, self.values()))

    def reset(self) -> None:
        defaults = options.defaults()
        self.blockSignals(True)
        for flag, set_ in self._set.items():
            set_(defaults[flag])
        self.blockSignals(False)
        self._edited()

    def show_for(self, kind: Kind, album_per_folder: bool) -> None:
        self.kind, self.album_per_folder = kind, album_per_folder
        shown = {o.flag for o in options.for_kind(kind)}
        for flag, widgets in self._rows.items():
            for widget in widgets:
                widget.setVisible(flag in shown)
        self._refresh()

    def _edited(self, *_: object) -> None:
        if hasattr(self, "reset_button"):  # not while the rows are being made
            self._refresh()
            self.changed.emit()

    def _refresh(self) -> None:
        self.reset_button.setEnabled(self.changes() > 0)
        self.preview.setText(
            command.preview(self.kind, self.values(), self.album_per_folder)
        )
