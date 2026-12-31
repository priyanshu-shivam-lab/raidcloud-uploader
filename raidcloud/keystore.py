"""The API key in the system's password store, and nowhere else.

``save_secret_with_fallback`` in core writes a plain file when there is
no password store, so it is not used.
"""

from core.config_manager import SecretStore

_PROFILE, _NAME = "default", "api_key"


def save(key: str) -> bool:
    """Save the key. False: this computer has no secure store, nothing was saved."""
    if not SecretStore.set_secret(_PROFILE, _NAME, key):
        return False
    return load() == key


def load() -> str:
    return SecretStore.get_secret(_PROFILE, _NAME)


def forget() -> None:
    SecretStore.clear_secret(_PROFILE, _NAME)
