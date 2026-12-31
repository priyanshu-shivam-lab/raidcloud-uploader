import pytest

from core.flag_registry import REGISTRY
from raidcloud import command, options
from raidcloud.source import Kind, Source

TABS = {Kind.TAKEOUT: "upload-gp", Kind.FOLDER: "upload-folder"}

# They would break an upload, the app's own summary, or need an administrator.
NEVER_OFFERED = {
    "server",
    "api-key",
    "admin-api-key",
    "pause-immich-jobs",
    "client-timeout",
    "overwrite",
    "dry-run",
    "no-ui",
    "log-file",
    "log-level",
    "log-type",
    "api-trace",
    "skip-verify-ssl",
    "device-uuid",
    "config",
    "save-config",
}


def argv(tmp_path, kind, values=None, albums=False):
    path = tmp_path / "x"
    path.mkdir(exist_ok=True)
    source = Source(kind, (path,), 1, albums)
    return command.build(source, "SECRET", "immich-go", tmp_path / "l", values).argv


def test_our_defaults():
    assert options.defaults() == {
        "concurrent-tasks": 4,
        "on-errors": "50",
        "date-range": "",
        "include-type": "all",
        "include-extensions": "",
        "exclude-extensions": "",
        "ban-file": "",
        "from-album-name": "",
        "sync-albums": True,
        "include-untitled-albums": False,
        "include-unmatched": True,
        "include-archived": True,
        "include-partner": True,
        "partner-shared-album": "",
        "include-trashed": False,
        "people-tag": True,
        "takeout-tag": False,
        "into-album": "",
        "recursive": True,
        "date-from-name": True,
        "ignore-sidecar-files": False,
        "folder-as-tags": False,
        "tag": "",
        "session-tag": False,
        "manage-burst": "NoStack",
        "manage-raw-jpeg": "NoStack",
        "manage-heic-jpeg": "NoStack",
        "manage-epson-fastfoto": False,
    }


@pytest.mark.parametrize("kind", list(Kind))
def test_every_option_exists_in_immich_go(kind):
    known = {f.flag for f in REGISTRY.flags[TABS[kind]]}
    assert {o.flag for o in options.for_kind(kind)} <= known


def test_risky_flags_are_not_offered():
    assert not NEVER_OFFERED & {o.flag for o in options.ALL}


def test_pairs_never_lose_a_file():
    """With KeepRaw and the like immich-go leaves out the other file of a pair."""
    for option in options.ALL:
        assert not any(c.startswith("Keep") for c in option.choices), option.flag


@pytest.mark.parametrize("kind", list(Kind))
def test_without_changes_the_command_stays_the_same(tmp_path, kind):
    assert argv(tmp_path, kind) == argv(tmp_path, kind, options.defaults())
    assert options.changed(kind, options.defaults()) == []


@pytest.mark.parametrize(
    ("kind", "flag", "value", "expected"),
    [
        (Kind.FOLDER, "concurrent-tasks", 8, ["--concurrent-tasks=8"]),
        (Kind.FOLDER, "on-errors", "continue", ["--on-errors=continue"]),
        (Kind.FOLDER, "on-errors", "stop", []),  # what immich-go does by itself
        (Kind.FOLDER, "include-type", "VIDEO", ["--include-type=VIDEO"]),
        (Kind.FOLDER, "include-type", "all", []),  # immich-go refuses "all"
        (Kind.FOLDER, "recursive", False, ["--recursive=false"]),
        (Kind.FOLDER, "into-album", "My album", ["--into-album=My album"]),
        (Kind.FOLDER, "manage-burst", "Stack", ["--manage-burst=Stack"]),
        (Kind.FOLDER, "tag", "a, b/c", ["--tag=a", "--tag=b/c"]),
        (Kind.FOLDER, "ban-file", "x*\n*.tmp", ["--ban-file=x*", "--ban-file=*.tmp"]),
        (Kind.FOLDER, "include-extensions", "JPG", ["--include-extensions=.jpg"]),
        (Kind.TAKEOUT, "include-unmatched", False, []),
        (Kind.TAKEOUT, "sync-albums", False, ["--sync-albums=false"]),
        (Kind.TAKEOUT, "include-trashed", True, ["--include-trashed"]),
        (
            Kind.TAKEOUT,
            "date-range",
            "2020-01-01, 2020-12-31",
            ["--date-range=2020-01-01,2020-12-31"],
        ),
    ],
)
def test_a_change_reaches_immich_go(tmp_path, kind, flag, value, expected):
    values = options.defaults() | {flag: value}
    sent = [a for a in argv(tmp_path, kind, values) if a.split("=")[0] == f"--{flag}"]
    assert sent == expected
    assert [o.flag for o in options.changed(kind, values)] == (
        [] if value == options.defaults()[flag] else [flag]
    )


def test_options_of_the_other_kind_are_ignored(tmp_path):
    values = options.defaults() | {"into-album": "X", "people-tag": False}
    assert not any("into-album" in a for a in argv(tmp_path, Kind.TAKEOUT, values))
    assert not any("people-tag" in a for a in argv(tmp_path, Kind.FOLDER, values))
    assert [o.flag for o in options.changed(Kind.FOLDER, values)] == ["into-album"]


# Tried with immich-go 0.32.0. core's own check accepts the second half.
@pytest.mark.parametrize(
    ("text", "ok"),
    [
        ("", True),
        ("2020", True),
        ("2020-01", True),
        ("2020-01-31", True),
        ("2020-01-01,2021-12-31", True),
        ("2020,2021", False),
        ("2020-01,2021-02", False),
        ("2020-01-01,", False),
        (",2021-12-31", False),
        ("2021-01-01,2020-01-01", False),
        ("2020-13", False),
        ("last year", False),
    ],
)
def test_dates(text, ok):
    values = options.defaults() | {"date-range": text}
    assert (options.problems(Kind.TAKEOUT, values) == []) is ok


@pytest.mark.parametrize(
    ("text", "ok"),
    [("stop", True), ("continue", True), ("0", True), ("-1", False), ("", False)],
)
def test_on_errors(text, ok):
    values = options.defaults() | {"on-errors": text}
    assert (options.problems(Kind.FOLDER, values) == []) is ok


def test_one_album_and_an_album_per_folder_exclude_each_other():
    values = options.defaults() | {"into-album": "X"}
    assert options.problems(Kind.FOLDER, values, album_per_folder=False) == []
    assert options.problems(Kind.FOLDER, values, album_per_folder=True)
    assert options.problems(Kind.TAKEOUT, values, album_per_folder=True) == []


def test_build_refuses_what_immich_go_would_refuse(tmp_path):
    with pytest.raises(ValueError, match="date"):
        argv(tmp_path, Kind.FOLDER, options.defaults() | {"date-range": "2020,2021"})


def test_leaves_files_out():
    values = options.defaults()
    assert not options.leaves_files_out(Kind.TAKEOUT, values)
    assert options.leaves_files_out(Kind.TAKEOUT, values | {"include-archived": False})
    assert options.leaves_files_out(Kind.FOLDER, values | {"date-range": "2020"})
    assert not options.leaves_files_out(Kind.FOLDER, values | {"tag": "a"})
    assert not options.leaves_files_out(Kind.TAKEOUT, values | {"recursive": False})


def test_preview_shows_all_flags_but_no_files_or_key():
    text = command.preview(Kind.TAKEOUT, options.defaults())
    assert text.startswith("immich-go upload from-google-photos --server=https://")
    for flag in ("--pause-immich-jobs=false", "--on-errors=50", "--client-timeout"):
        assert flag in text
    assert "log-file" not in text
    assert "--folder-as-album=FOLDER" in command.preview(
        Kind.FOLDER, options.defaults(), album_per_folder=True
    )


@pytest.mark.parametrize(
    "bad",
    [
        'flag = "overwrite-all"\nlabel = "x"\ndefault = true',
        'flag = "people-tag"\nlabel = "x"\ndefault = "yes"',
        'flag = "concurrent-tasks"\nlabel = "x"\ndefault = 21',
        'flag = "include-type"\nlabel = "x"\ndefault = "AUDIO"',
        'flag = "on-errors"\nlabel = "x"\ndefault = "maybe"',
        'flag = "tag"\nlabel = "x"\ndefault = ""\nshwon = false',
    ],
)
def test_a_mistake_in_our_file_is_found(bad):
    with pytest.raises(ValueError):
        options.read(f"[[option]]\n{bad}\n")


def test_hidden_option_still_applies():
    (one,) = options.read(
        '[[option]]\nflag = "tag"\nlabel = "x"\ndefault = "a"\nshown = false\n'
    )
    assert (one.shown, one.default) == (False, "a")
