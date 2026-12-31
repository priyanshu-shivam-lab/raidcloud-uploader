"""The app's icon, style and font."""

from pathlib import Path

from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication

from theme import set_fusion_style

ICON = Path(__file__).resolve().parent.parent / "assets" / "raidcloud.png"


def set_up(app: QApplication) -> None:
    app.setWindowIcon(QIcon(str(ICON)))
    set_fusion_style()
    font = QFont()
    font.setFamilies(
        [
            "Segoe UI",
            "Segoe UI Emoji",
            "Helvetica Neue",
            "Apple Color Emoji",
            "Noto Sans",
            "Noto Color Emoji",
            "DejaVu Sans",
            "Ubuntu",
            "sans-serif",
        ]
    )
    font.setPointSize(10)
    app.setFont(font)
