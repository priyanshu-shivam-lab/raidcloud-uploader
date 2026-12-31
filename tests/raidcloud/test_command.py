from pathlib import Path

import pytest

from raidcloud import command
from raidcloud.source import Kind, Source

COMMON = {
    "--server=https://immich-saas.raidcloud.in",
    "--pause-immich-jobs=false",
    "--on-errors=50",
    "--concurrent-tasks=4",
    "--client-timeout=720m",
}


@pytest.fixture
def takeout(tmp_path):
    zips = tuple(tmp_path / f"takeout-20260101T000000Z-1-00{n}.zip" for n in (1, 2))
    for z in zips:
        z.write_bytes(b"x")
    return Source(Kind.TAKEOUT, zips, 2)


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "My photos, 2020").mkdir()
    return tmp_path / "My photos, 2020"


def test_takeout(takeout, tmp_path):
    log = tmp_path / "run.log"
    plan = command.build(takeout, "SECRET", "/bin/immich-go", log)
    assert plan.errors == []
    assert plan.warnings == []
    assert plan.binary_path == "/bin/immich-go"
    assert plan.argv[:2] == ["upload", "from-google-photos"]
    assert set(plan.argv) >= COMMON | {
        "--include-unmatched",
        "--takeout-tag=false",
        f"--log-file={log}",
    }
    assert plan.argv[-2:] == [str(p) for p in takeout.paths]
    for never in (
        "--overwrite",
        "--sync-albums=false",
        "--include-trashed",
        "--dry-run",
        "--no-ui",
    ):
        assert not any(a.startswith(never) for a in plan.argv), never


@pytest.mark.parametrize("albums", [True, False])
def test_folder(folder, tmp_path, albums):
    plan = command.build(
        Source(Kind.FOLDER, (folder,), 1, albums),
        "SECRET",
        "/bin/immich-go",
        tmp_path / "l",
    )
    assert plan.argv[:2] == ["upload", "from-folder"]
    assert set(plan.argv) >= COMMON
    assert plan.argv[-1] == str(folder)
    assert ("--folder-as-album=FOLDER" in plan.argv) is albums
    assert any(a.startswith("--folder-as-album") for a in plan.argv) is albums


def test_key_only_in_environment(takeout, folder, tmp_path):
    for source in (takeout, Source(Kind.FOLDER, (folder,), 1)):
        plan = command.build(source, "SECRET", "/bin/immich-go", tmp_path / "l")
        assert "SECRET" not in " ".join(plan.argv + plan.display_argv)
        assert plan.env["IMMICH_GO_UPLOAD_API_KEY"] == "SECRET"


def test_refused_plan_is_an_error(tmp_path):
    with pytest.raises(ValueError):
        command.build(
            Source(Kind.TAKEOUT, (), 0), "SECRET", "/bin/immich-go", tmp_path / "l"
        )


def test_command_has_no_qt():
    import ast

    for f in (Path(command.__file__).parent).glob("*.py"):
        if f.name in ("window.py", "advanced.py", "awake.py", "look.py", "selftest.py"):
            continue
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            assert not any(n.startswith("PySide6") for n in names), f.name
