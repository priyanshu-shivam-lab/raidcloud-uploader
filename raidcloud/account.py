"""Check an API key and read the account it belongs to."""

from dataclasses import dataclass
from typing import Any

import requests

from raidcloud import settings

# asset.delete is left out on purpose: this app must not be able to delete photos.
REQUIRED_PERMISSIONS: tuple[str, ...] = (
    "asset.read",
    "asset.statistics",
    "asset.update",
    "asset.upload",
    "asset.copy",
    "asset.download",
    "album.create",
    "album.read",
    "albumAsset.create",
    "server.about",
    "stack.create",
    "tag.asset",
    "tag.create",
    "user.read",
)


@dataclass(frozen=True)
class Account:
    email: str
    quota_total: int | None  # None: no limit
    quota_used: int
    missing_permissions: tuple[str, ...]
    can_delete: bool

    @property
    def free_bytes(self) -> int | None:
        if self.quota_total is None:
            return None
        return max(0, self.quota_total - self.quota_used)


class KeyRejected(Exception):
    """The server does not accept the key."""


class ServerUnavailable(Exception):
    """The server could not be asked, or something else answered."""


def clean_key(text: str) -> str:
    """The key without the spaces and line breaks that come along when pasting."""
    return "".join(text.split())


def _ask(server: str, path: str, key: str) -> tuple[int, dict[str, Any]]:
    # "from None" everywhere: the library's own errors can contain the header.
    try:
        answer = requests.get(
            server.rstrip("/") + path,
            headers={"x-api-key": key, "Accept": "application/json"},
            timeout=15,
            allow_redirects=False,
        )
    except requests.RequestException as e:
        raise ServerUnavailable(type(e).__name__) from None
    try:
        body = answer.json()
    except ValueError:
        body = None
    # Immich always answers with a JSON object. A web page comes from something
    # in front of it, and says nothing about the key.
    if answer.status_code not in (200, 401, 403) or not isinstance(body, dict):
        raise ServerUnavailable(f"HTTP {answer.status_code}")
    return answer.status_code, body


def check_key(key: str, server: str = settings.SERVER_URL) -> Account:
    if not key or not key.isascii() or not key.isprintable():
        raise KeyRejected("not an API key")

    # First what the key may do: it can be asked without any permission.
    status, about = _ask(server, "/api/api-keys/me", key)
    if status != 200:
        raise KeyRejected(f"HTTP {status}")
    permissions = set(about.get("permissions") or ())
    everything = "all" in permissions
    missing = (
        ()
        if everything
        else tuple(p for p in REQUIRED_PERMISSIONS if p not in permissions)
    )

    status, me = _ask(server, "/api/users/me", key)
    if status != 200:
        if status == 401 or "user.read" not in missing:
            raise KeyRejected(f"HTTP {status}")
        me = {}
    return Account(
        email=str(me.get("email") or ""),
        quota_total=me.get("quotaSizeInBytes"),
        quota_used=me.get("quotaUsageInBytes") or 0,
        missing_permissions=missing,
        can_delete=everything or "asset.delete" in permissions,
    )


def trashed_count(key: str, server: str = settings.SERVER_URL) -> int:
    """How many items are in the account's trash."""
    status, answer = _ask(server, "/api/assets/statistics?isTrashed=true", key)
    total = answer.get("total")
    if status != 200 or not isinstance(total, int):
        raise ServerUnavailable(f"HTTP {status}")
    return total
