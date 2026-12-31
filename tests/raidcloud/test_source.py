import os
import zipfile
from pathlib import Path

import pytest

from raidcloud.source import Kind, as_takeout, check, make_source

STAMP = "takeout-20260101T000000Z"


def zip_at(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("Takeout/Google Photos/a.jpg", b"photo")
    return path


def parts(folder: Path, *names: str) -> list[Path]:
    return [zip_at(folder / f"{n}.zip") for n in names]


def text(c) -> str:
    return "\n".join(c.errors + c.warnings)


def test_same_zip_twice_counts_once(tmp_path):
    z = zip_at(tmp_path / f"{STAMP}-1-001.zip")
    s = make_source(Kind.TAKEOUT, [z, tmp_path / "." / z.name, z])
    assert s.paths == (z,)
    assert s.total_bytes == z.stat().st_size


def test_total_bytes_of_zips_and_of_nested_folder(tmp_path):
    zips = parts(tmp_path / "z", f"{STAMP}-1-001", f"{STAMP}-1-002")
    assert make_source(Kind.TAKEOUT, zips).total_bytes == sum(
        z.stat().st_size for z in zips
    )
    (tmp_path / "f" / "sub").mkdir(parents=True)
    (tmp_path / "f" / "a.jpg").write_bytes(b"123")
    (tmp_path / "f" / "sub" / "b.jpg").write_bytes(b"4567")
    assert make_source(Kind.FOLDER, [tmp_path / "f"]).total_bytes == 7


@pytest.mark.parametrize("name", ["t.tgz", "t.tar.gz", "T.TGZ"])
def test_tgz_is_refused(tmp_path, name):
    f = tmp_path / name
    f.write_bytes(b"x")
    c = check(make_source(Kind.TAKEOUT, [f]), None)
    assert c.errors == (
        f"{name} is a .tgz file. Extract it and choose the extracted folder, or ask Google for .zip files.",
    )


def test_other_files_are_refused(tmp_path):
    f = tmp_path / "a.jpg"
    f.write_bytes(b"x")
    assert "a.jpg" in check(make_source(Kind.TAKEOUT, [f]), None).errors[0]


def test_damaged_zip_is_named(tmp_path):
    bad = tmp_path / f"{STAMP}-1-002.zip"
    bad.write_bytes(b"PK")
    c = check(
        make_source(Kind.TAKEOUT, [zip_at(tmp_path / f"{STAMP}-1-001.zip"), bad]), None
    )
    assert c.errors == (
        f"{bad.name} can't be opened. It may be damaged or still downloading.",
    )


@pytest.mark.skipif(os.name == "nt", reason="? and * cannot be in a Windows file name")
def test_pattern_characters_are_refused(tmp_path):
    folder = tmp_path / "photos [2020]"
    z = zip_at(folder / "t.zip")
    (folder / "a.jpg").write_bytes(b"x")
    expected = ("Rename photos [2020]: the characters [ ] * ? can't be used.",)
    assert check(make_source(Kind.FOLDER, [folder]), None).errors == expected
    assert check(make_source(Kind.TAKEOUT, [z]), None).errors == expected


def test_pattern_characters_inside_the_folder_are_fine(tmp_path):
    (tmp_path / "f" / "trip [1]").mkdir(parents=True)
    (tmp_path / "f" / "trip [1]" / "a.jpg").write_bytes(b"x")
    assert check(make_source(Kind.FOLDER, [tmp_path / "f"]), None).errors == ()


@pytest.mark.parametrize("middle", ["-1", ""])
def test_missing_part(tmp_path, middle):
    zips = parts(tmp_path, f"{STAMP}{middle}-001", f"{STAMP}{middle}-003")
    c = check(make_source(Kind.TAKEOUT, zips), None)
    assert c.errors == ()
    assert c.warnings == (
        "Part 2 of this Takeout seems to be missing. Some dates and albums may be lost.",
    )


def test_two_exports_are_refused(tmp_path):
    # immich-go would drop photos that have the same folder and name in both.
    zips = parts(tmp_path, f"{STAMP}-1-001", "takeout-20260202T000000Z-1-001")
    assert check(make_source(Kind.TAKEOUT, zips), None).errors == (
        "These files are from 2 different Takeouts. Press Clear, then upload them one after the other.",
    )


def test_numbered_groups_of_one_export(tmp_path):
    zips = parts(tmp_path, f"{STAMP}-1-001", f"{STAMP}-2-001")
    c = check(make_source(Kind.TAKEOUT, zips), None)
    assert (c.errors, c.warnings) == ((), ())


def test_second_copy_of_a_part_is_left_out(tmp_path):
    a, copy = parts(tmp_path, f"{STAMP}-1-001", f"{STAMP}-1-001 (1)")
    s = make_source(Kind.TAKEOUT, [copy, a])
    assert s.paths == (a,)
    assert s.total_bytes == a.stat().st_size


def test_same_part_from_two_folders_is_left_out(tmp_path):
    zips = [zip_at(tmp_path / d / f"{STAMP}-1-001.zip") for d in "ab"]
    assert len(make_source(Kind.TAKEOUT, zips).paths) == 1


def test_same_part_with_other_contents_is_refused(tmp_path):
    a, b = parts(tmp_path, f"{STAMP}-1-001", f"{STAMP}-1-001 (1)")
    with zipfile.ZipFile(b, "a") as z:
        z.writestr("more.jpg", b"x")
    c = check(make_source(Kind.TAKEOUT, [a, b]), None)
    assert len(c.errors) == 1
    assert a.name in c.errors[0] and b.name in c.errors[0]


def test_part_downloaded_twice_is_not_a_gap(tmp_path):
    zips = parts(tmp_path, f"{STAMP}-1-001", f"{STAMP}-1-002 (1)", f"{STAMP}-1-003")
    assert check(make_source(Kind.TAKEOUT, zips), None).warnings == ()


def test_no_missing_part_when_complete(tmp_path):
    zips = parts(tmp_path, *(f"{STAMP}-1-{n:03}" for n in range(1, 12)))
    c = check(make_source(Kind.TAKEOUT, zips), None)
    assert (c.errors, c.warnings) == ((), ())


def test_larger_than_free_storage(tmp_path):
    z = zip_at(tmp_path / "t.zip")
    s = make_source(Kind.TAKEOUT, [z])
    c = check(s, 10)
    assert c.errors == ()
    assert c.warnings == (
        "These files are larger than your free storage. They may still fit, because files can get smaller.",
    )
    assert check(s, None).warnings == ()
    assert check(s, s.total_bytes).warnings == ()


@pytest.mark.parametrize(
    "inside",
    [
        "Takeout/Google Photos/x/a.jpg",
        "Google Photos/x/a.jpg",
        "Album/a.jpg.supplemental-metadata.json",
        "Album/a.jpg.supplemental-me.json",
    ],
)
def test_extracted_takeout_as_folder(tmp_path, inside):
    f = tmp_path / "f" / inside
    f.parent.mkdir(parents=True)
    f.write_bytes(b"x")
    c = check(make_source(Kind.FOLDER, [tmp_path / "f"]), None)
    assert c.looks_like_takeout is True
    # Uploading it as a Takeout is allowed, and is not asked about again.
    c = check(make_source(Kind.TAKEOUT, [tmp_path / "f"]), None)
    assert (c.errors, c.looks_like_takeout) == ((), False)


def test_zips_in_folder_mode(tmp_path):
    z = zip_at(tmp_path / "z" / f"{STAMP}-1-001.zip")
    assert check(make_source(Kind.FOLDER, [z]), None).looks_like_takeout is True
    assert check(make_source(Kind.FOLDER, [z.parent]), None).looks_like_takeout is True


def test_ordinary_folder(tmp_path):
    (tmp_path / "f").mkdir()
    (tmp_path / "f" / "a.jpg").write_bytes(b"x")
    c = check(make_source(Kind.FOLDER, [tmp_path / "f"]), 100)
    assert (c.errors, c.warnings, c.looks_like_takeout) == ((), (), False)


def test_nothing_chosen(tmp_path):
    assert check(make_source(Kind.TAKEOUT, []), None).errors
    (tmp_path / "empty").mkdir()
    assert (
        "empty" in check(make_source(Kind.FOLDER, [tmp_path / "empty"]), None).errors[0]
    )


@pytest.mark.skipif(
    os.name == "nt" or os.geteuid() == 0, reason="needs a folder that cannot be read"
)
def test_unreadable_folder(tmp_path):
    f = tmp_path / "locked"
    f.mkdir()
    f.chmod(0)
    try:
        c = check(make_source(Kind.FOLDER, [f]), None)
    finally:
        f.chmod(0o700)
    assert "locked" in c.errors[0]


def test_gone_since_it_was_chosen(tmp_path):
    for kind, name in ((Kind.FOLDER, "gone"), (Kind.TAKEOUT, "gone.zip")):
        assert name in check(make_source(kind, [tmp_path / name]), None).errors[0]


def test_as_takeout_uses_the_zips_in_the_folder(tmp_path):
    # immich-go does not look for zips inside a folder.
    zips = parts(tmp_path / "Downloads", f"{STAMP}-1-001", f"{STAMP}-1-002")
    (tmp_path / "Downloads" / "bill.pdf").write_bytes(b"x")
    s = as_takeout(make_source(Kind.FOLDER, [tmp_path / "Downloads"], True))
    assert s.kind is Kind.TAKEOUT
    assert s.paths == tuple(zips)
    assert s.total_bytes == sum(z.stat().st_size for z in zips)


def test_as_takeout_keeps_zips_and_extracted_folders(tmp_path):
    z = zip_at(tmp_path / f"{STAMP}-1-001.zip")
    f = tmp_path / "f" / "Takeout" / "Google Photos" / "a.jpg"
    f.parent.mkdir(parents=True)
    f.write_bytes(b"x")
    assert as_takeout(make_source(Kind.FOLDER, [z, tmp_path / "f"])).paths == (
        tmp_path / "f",
        z,
    )


def test_zips_inside_a_folder_are_mentioned(tmp_path):
    zip_at(tmp_path / "f" / "holiday.zip")
    (tmp_path / "f" / "a.jpg").write_bytes(b"x")
    for kind in Kind:
        assert check(make_source(kind, [tmp_path / "f"]), None).warnings == (
            "1 zip file inside this folder won't be uploaded. Extract it first.",
        )


def extracted(folder: Path, name: str = "a.jpg") -> Path:
    f = folder / "Takeout" / "Google Photos" / name
    f.parent.mkdir(parents=True)
    f.write_bytes(b"x")
    return folder


def test_as_takeout_uses_each_extracted_part(tmp_path):
    # Windows makes a folder for every zip. immich-go only matches the photos
    # of one part with the data of another when it gets those folders.
    top = tmp_path / "Downloads"
    one, two = (extracted(top / f"{STAMP}-1-{n}") for n in ("001", "002"))
    s = make_source(Kind.FOLDER, [top])
    assert check(s, None).looks_like_takeout is True
    assert as_takeout(s).paths == (one, two)


def test_as_takeout_keeps_a_folder_that_is_the_takeout(tmp_path):
    f = extracted(tmp_path / "f")
    assert as_takeout(make_source(Kind.FOLDER, [f])).paths == (f,)


def test_as_takeout_does_not_take_a_part_twice(tmp_path):
    top = tmp_path / "Downloads"
    z = zip_at(top / f"{STAMP}-1-001.zip")
    extracted(top / f"{STAMP}-1-001")
    two = extracted(top / f"{STAMP}-1-002")
    assert set(as_takeout(make_source(Kind.FOLDER, [top])).paths) == {z, two}


def test_what_is_not_part_of_the_takeout_is_counted(tmp_path):
    top = tmp_path / "Downloads"
    zip_at(top / f"{STAMP}-1-001.zip")
    zip_at(top / "takeout-old.zip")
    (top / "holiday.jpg").write_bytes(b"x")
    (top / "Thumbs.db").write_bytes(b"x")
    assert check(make_source(Kind.FOLDER, [top]), None).left_out == 2
    whole = extracted(tmp_path / "f")
    assert check(make_source(Kind.FOLDER, [whole]), None).left_out == 0
