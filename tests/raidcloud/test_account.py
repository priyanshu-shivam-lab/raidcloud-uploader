import pytest
import requests

from raidcloud import account
from raidcloud.account import KeyRejected, ServerUnavailable

KEY = "SECRETKEY123"


class Answer:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._body = body

    def json(self):
        if self._body is None:
            raise ValueError("no JSON")
        return self._body


@pytest.fixture
def server(monkeypatch):
    """An Immich that answers from a dict, and remembers what it was asked."""

    class Server:
        me = Answer(
            body={
                "email": "a@example.com",
                "quotaSizeInBytes": 1000,
                "quotaUsageInBytes": 400,
            }
        )
        key = Answer(body={"permissions": list(account.REQUIRED_PERMISSIONS)})
        error = None
        calls: list = []

    s = Server()
    s.calls = []

    def get(url, **kw):
        s.calls.append((url, kw))
        if s.error:
            raise s.error
        return s.key if url.endswith("/api/api-keys/me") else s.me

    monkeypatch.setattr(requests, "get", get)
    return s


def test_clean_key():
    assert account.clean_key(" abc\n") == "abc"
    assert account.clean_key("ab\n c\t") == "abc"


def test_reads_account(server):
    a = account.check_key(KEY, "https://s")
    assert (a.email, a.quota_total, a.quota_used) == ("a@example.com", 1000, 400)
    assert a.missing_permissions == ()
    assert a.can_delete is False
    assert {u for u, _ in server.calls} == {
        "https://s/api/users/me",
        "https://s/api/api-keys/me",
    }
    for _, kw in server.calls:
        assert kw["headers"]["x-api-key"] == KEY
        assert kw["allow_redirects"] is False
        assert kw["timeout"] == 15


def test_no_limit(server):
    server.me = Answer(
        body={"email": "a", "quotaSizeInBytes": None, "quotaUsageInBytes": None}
    )
    a = account.check_key(KEY)
    assert a.quota_total is None
    assert a.quota_used == 0


def test_names_missing_permission(server):
    server.key = Answer(
        body={
            "permissions": [
                p for p in account.REQUIRED_PERMISSIONS if p != "album.create"
            ]
        }
    )
    assert account.check_key(KEY).missing_permissions == ("album.create",)


def test_missing_user_read_is_named_not_rejected(server):
    server.key = Answer(body={"permissions": ["asset.upload"]})
    server.me = Answer(403, {"message": "Missing required permission: user.read"})
    assert "user.read" in account.check_key(KEY).missing_permissions


def test_all_permissions(server):
    server.key = Answer(body={"permissions": ["all"]})
    a = account.check_key(KEY)
    assert a.missing_permissions == ()
    assert a.can_delete is True


def test_delete_permission(server):
    server.key = Answer(
        body={"permissions": [*account.REQUIRED_PERMISSIONS, "asset.delete"]}
    )
    assert account.check_key(KEY).can_delete is True


@pytest.mark.parametrize("status", [401, 403])
def test_rejected(server, status):
    server.key = Answer(status, {"message": "Invalid API key"})
    with pytest.raises(KeyRejected):
        account.check_key(KEY)


@pytest.mark.parametrize(
    "problem",
    [
        requests.ConnectionError("x"),
        requests.Timeout("x"),
        Answer(502),
        Answer(302),
        Answer(200),  # not JSON
        Answer(200, ["not", "an", "account"]),
        Answer(403),  # a web page from something in front of Immich, not its answer
    ],
)
def test_server_down(server, problem):
    if isinstance(problem, Exception):
        server.error = problem
    else:
        server.key = server.me = problem
    with pytest.raises(ServerUnavailable):
        account.check_key(KEY)


@pytest.mark.parametrize(
    "problem",
    [
        Answer(401, {}),
        Answer(502),
        requests.exceptions.InvalidHeader(f"bad header {KEY}"),
    ],
)
def test_key_not_in_messages(server, problem):
    if isinstance(problem, Exception):
        server.error = problem
    else:
        server.key = problem
    with pytest.raises((KeyRejected, ServerUnavailable)) as e:
        account.check_key(KEY)
    assert KEY not in str(e.value) + repr(e.value)
    assert e.value.__cause__ is None
    assert e.value.__suppress_context__ or e.value.__context__ is None


def test_something_that_cannot_be_a_key(server):
    for text in ("", "clé", "ключ"):
        with pytest.raises(KeyRejected):
            account.check_key(text)
    assert server.calls == []


def test_trashed_count(monkeypatch):
    asked = []

    def ask(server, path, key):
        asked.append((server, path, key))
        return 200, {"images": 2, "videos": 1, "total": 3}

    monkeypatch.setattr(account, "_ask", ask)
    assert account.trashed_count("k", "https://server") == 3
    assert asked == [("https://server", "/api/assets/statistics?isTrashed=true", "k")]


@pytest.mark.parametrize("answer", [(403, {}), (200, {}), (200, {"total": None})])
def test_trashed_count_unknown(monkeypatch, answer):
    monkeypatch.setattr(account, "_ask", lambda *a: answer)
    with pytest.raises(account.ServerUnavailable):
        account.trashed_count("k", "https://server")
