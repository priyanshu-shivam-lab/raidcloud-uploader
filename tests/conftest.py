"""Keeps tests away from real settings, keys and the network."""

from unittest.mock import MagicMock

import pytest


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


@pytest.fixture(autouse=True)
def suppress_qt_dialogs(monkeypatch):
    """Suppress modal QMessageBox dialogs during each test function."""
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.information", MagicMock())
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.warning", MagicMock())
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.critical", MagicMock())
    # Discard: close-without-save path. Lock-prompt tests that need Yes override this.
    monkeypatch.setattr(
        "PySide6.QtWidgets.QMessageBox.question",
        MagicMock(return_value=QMessageBox.StandardButton.Discard),
    )


@pytest.fixture(autouse=True)
def _isolate_keyring(monkeypatch):
    """Prevent tests from reading, writing, or deleting real OS keyring secrets."""
    store = {}

    def mock_get_password(service, username):
        return store.get((service, username))

    def mock_set_password(service, username, password):
        store[(service, username)] = password

    def mock_delete_password(service, username):
        store.pop((service, username), None)

    monkeypatch.setattr("keyring.get_password", mock_get_password)
    monkeypatch.setattr("keyring.set_password", mock_set_password)
    monkeypatch.setattr("keyring.delete_password", mock_delete_password)
    monkeypatch.setattr("core.config_manager.keyring.get_password", mock_get_password)
    monkeypatch.setattr("core.config_manager.keyring.set_password", mock_set_password)
    monkeypatch.setattr(
        "core.config_manager.keyring.delete_password", mock_delete_password
    )
    yield store


@pytest.fixture(autouse=True)
def _isolate_user_config(tmp_path, monkeypatch):
    """Keep tests off the developer's real settings."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg-config"))
    monkeypatch.delenv("IMMICH_GO_GUI_CONFIG", raising=False)
    from core.profile_manager import clear_profiles_cache

    clear_profiles_cache()
    yield
    clear_profiles_cache()


@pytest.fixture(autouse=True)
def _clear_profiles_cache():
    from core.profile_manager import clear_profiles_cache

    clear_profiles_cache()
    yield
    clear_profiles_cache()


@pytest.fixture(autouse=True)
def _block_network(monkeypatch):
    """
    Prevent tests from making real HTTP requests.

    Requests that reach the patched methods raise ``RuntimeError`` immediately.
    """
    import requests

    def _deny(*args, **kwargs):
        """
        Raise an error when a test attempts an unmocked network request.

        Raises:
            RuntimeError: Always, indicating that the request must be explicitly patched.
        """
        raise RuntimeError(
            "Tests must not make real network calls. Patch requests explicitly."
        )

    for _name in ("get", "post", "put", "delete", "head", "patch"):
        monkeypatch.setattr(requests, _name, _deny)
    monkeypatch.setattr(requests.Session, "request", _deny)
