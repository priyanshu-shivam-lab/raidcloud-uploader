"""Start RaidCloud Uploader."""

# How Nuitka builds it.
# nuitka-project: --assume-yes-for-downloads
# nuitka-project: --enable-plugin=pyside6
# nuitka-project: --include-package=alacritty_pty
# nuitka-project: --include-package=core
# nuitka-project: --include-package=gui
# nuitka-project: --include-package=raidcloud
# nuitka-project: --include-data-files=core/flags.toml=core/flags.toml
# nuitka-project: --include-data-files=raidcloud/options.toml=raidcloud/options.toml
# nuitka-project: --include-data-dir=assets=assets
# nuitka-project: --standalone

# nuitka-project-if: {OS} == "Windows":
#   nuitka-project: --windows-console-mode=disable
#   nuitka-project: --windows-icon-from-ico=assets/raidcloud.ico
#   nuitka-project: --company-name="RaidCloud"
#   nuitka-project: --product-name="RaidCloud Uploader"
#   nuitka-project: --file-description="RaidCloud Uploader"

import sys


def main() -> int:
    if len(sys.argv) == 4 and sys.argv[1] == "--self-test":
        from raidcloud.selftest import run

        return run(sys.argv[2], sys.argv[3])

    from raidcloud import settings

    # Before anything from core: it decides where files and keys go.
    settings.apply()

    from PySide6.QtWidgets import QApplication

    from core.logging_config import setup_logging
    from raidcloud import look
    from raidcloud.window import MainWindow
    from theme import (
        THEME_SYSTEM,
        apply_application_theme,
        connect_system_theme_changes,
    )

    setup_logging()
    app = QApplication(sys.argv)
    app.setApplicationName(settings.APP_NAME)
    look.set_up(app)
    apply_application_theme(THEME_SYSTEM)

    def follow_system(*_: object) -> None:
        apply_application_theme(THEME_SYSTEM)

    connect_system_theme_changes(follow_system)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
