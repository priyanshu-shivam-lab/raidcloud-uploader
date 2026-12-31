"""Check what the customer chose before anything is uploaded."""

import os
import re
import zipfile
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from enum import Enum
from pathlib import Path


class Kind(Enum):
    TAKEOUT = "takeout"
    FOLDER = "folder"


@dataclass(frozen=True)
class Source:
    kind: Kind
    paths: tuple[Path, ...]  # absolute, no repeats, sorted
    total_bytes: int
    album_per_folder: bool = False


@dataclass(frozen=True)
class Check:
    errors: tuple[str, ...] = ()  # Start is not possible
    warnings: tuple[str, ...] = ()  # Start is possible after a question
    looks_like_takeout: bool = False
    left_out: int = 0  # files in the folder that are not part of that Takeout


# immich-go reads these in a path as a pattern, and would find nothing.
_PATTERN = re.compile(r"[\[\]*?]")
# takeout-20260101T000000Z-1-001.zip, older ones without the "-1". A second
# download of the same part gets " (1)".
_PART = re.compile(
    r"^(takeout-\d{8}T\d{6}Z)((?:-\d+)?)-(\d{3,})(?: ?\(\d+\))?(\.zip)?$", re.IGNORECASE
)
# Google's data files. It shortens the name of long ones.
_SYSTEM_FILES = {"thumbs.db", "desktop.ini", ".ds_store"}
_DATA_FILE = re.compile(r"\.suppl[a-z-]*(?:\(\d+\))?\.json$", re.IGNORECASE)


def _files(folder: Path) -> Iterator[os.DirEntry]:
    """Every file below the folder. Folders inside it that cannot be read are left out."""
    todo = [folder]
    while todo:
        try:
            with os.scandir(todo.pop()) as entries:
                for e in entries:
                    if e.is_dir(follow_symlinks=False):
                        todo.append(Path(e.path))
                    else:
                        yield e
        except OSError:
            continue


def _size(path: Path) -> int:
    if path.is_dir():
        total = 0
        for e in _files(path):
            try:
                total += e.stat().st_size
            except OSError:
                pass
        return total
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _part(path: Path) -> tuple[str, str, int] | None:
    """Which export, group and part a zip is, or the folder it was extracted to."""
    m = _PART.match(path.name)
    return (m[1].lower(), m[2], int(m[3])) if m else None


def _without_copies(paths: Iterable[Path]) -> set[Path]:
    """Leave out a part that is there twice: "…-001.zip" and "…-001 (1).zip"."""
    kept: dict[object, Path] = {}
    for p in sorted(paths, key=lambda p: (len(p.name), p)):
        part = _part(p) if _is_zip(p) else None
        kept.setdefault((part, _size(p)) if part else p, p)
    return set(kept.values())


def make_source(
    kind: Kind, paths: Iterable[Path], album_per_folder: bool = False
) -> Source:
    # abspath, not resolve: a drive letter or a link stays what the customer sees.
    wanted = {Path(os.path.abspath(p)) for p in paths}
    unique = tuple(sorted(_without_copies(wanted)))
    return Source(kind, unique, sum(_size(p) for p in unique), album_per_folder)


def _is_zip(path: Path) -> bool:
    return path.suffix.lower() == ".zip"


def _path_error(path: Path) -> str | None:
    """Why this path cannot be uploaded at all."""
    for part in path.parts:
        if _PATTERN.search(part):
            return f"Rename {part}: the characters [ ] * ? can't be used."
    if path.name.lower().endswith((".tgz", ".tar.gz")):
        return (
            f"{path.name} is a .tgz file. Extract it and choose the extracted folder, "
            "or ask Google for .zip files."
        )
    if path.is_dir():
        try:
            with os.scandir(path):
                pass
        except OSError:
            return (
                f"{path.name} can't be opened. Check that you are allowed to read it."
            )
        if next(_files(path), None) is None:
            return f"There are no files in {path.name}."
        return None
    if not path.exists():
        return f"{path.name} is no longer there. Choose it again."
    if not _is_zip(path):
        return f"{path.name} is not a .zip file or a folder."
    try:
        with zipfile.ZipFile(path):
            return None
    except (OSError, zipfile.BadZipFile):
        return f"{path.name} can't be opened. It may be damaged or still downloading."


def _missing_parts(paths: Iterable[Path]) -> list[str]:
    exports: dict[tuple[str, str], set[int]] = defaultdict(set)
    for p in paths:
        if part := _part(p):
            exports[part[:2]].add(part[2])
    return [
        f"Part {n} of this Takeout seems to be missing. Some dates and albums may be lost."
        for _, found in sorted(exports.items())
        for n in range(1, max(found))
        if n not in found
    ]


def _mixed_up(paths: Iterable[Path]) -> list[str]:
    """Why these cannot be uploaded as one Takeout.

    immich-go puts all of them together by folder. Of two files with the same
    folder and name it sends one, without comparing them.
    """
    zips: dict[tuple[str, str, int], Path] = {}
    exports = set()
    for p in paths:
        if not (part := _part(p)):
            continue
        exports.add(part[0])
        if _is_zip(p) and (other := zips.setdefault(part, p)) != p:
            return [
                f"{other.name} and {p.name} should be the same, but are not. "
                "One may be damaged. Press Clear, then choose only the good one."
            ]
    if len(exports) > 1:
        return [
            f"These files are from {len(exports)} different Takeouts. "
            "Press Clear, then upload them one after the other."
        ]
    return []


def _is_takeout(path: Path) -> bool:
    if path.is_file():
        return _is_zip(path)
    if (path / "Google Photos").is_dir() or _takeout_in(path):
        return True
    return any(_DATA_FILE.search(e.name) for e in _files(path))


def _extracted(folder: Path) -> list[Path]:
    """The folders that Takeout zips were extracted to, this one or below it."""
    out, todo = [], [folder]
    while todo:
        f = todo.pop()
        if (f / "Takeout").is_dir():
            out.append(f)
            continue
        try:
            with os.scandir(f) as entries:
                todo += [
                    Path(e.path) for e in entries if e.is_dir(follow_symlinks=False)
                ]
        except OSError:
            continue
    return out


def _takeout_in(folder: Path) -> list[Path]:
    """What to give immich-go for a folder with a Takeout in it.

    It does not look for zips inside a folder. And it matches photos with their
    data by the path below what it was given, so every folder that a zip was
    extracted to has to be given by itself.
    """
    zips = [
        Path(e.path)
        for e in _files(folder)
        if _is_zip(Path(e.name)) and _part(Path(e.name))
    ]
    covered = {_part(z) for z in zips}
    folders = _extracted(folder)
    if zips:
        # Parts that are there as a zip too are not needed twice.
        folders = [f for f in folders if _part(f) and _part(f) not in covered]
    return zips + folders


def _left_out(folder: Path) -> int:
    """How many files uploading the folder as a Takeout would not upload."""
    taken = _takeout_in(folder)
    if not taken:
        return 0
    # A part that is there twice is not left out.
    parts = {part for t in taken if (part := _part(t))}

    def is_taken(file: Path) -> bool:
        return any(
            p in taken or _part(p) in parts
            for p in (file, *file.parents)
            if p.is_relative_to(folder)
        )

    return sum(
        1
        for e in _files(folder)
        if e.name.lower() not in _SYSTEM_FILES and not is_taken(Path(e.path))
    )


def as_takeout(source: Source) -> Source:
    """The same files, uploaded as a Takeout."""
    paths: list[Path] = []
    for p in source.paths:
        paths += (_takeout_in(p) if p.is_dir() else []) or [p]
    return make_source(Kind.TAKEOUT, paths)


def _zips_inside(paths: Iterable[Path]) -> list[str]:
    n = sum(1 for p in paths if p.is_dir() for e in _files(p) if _is_zip(Path(e.name)))
    if not n:
        return []
    what, them = ("1 zip file", "it") if n == 1 else (f"{n} zip files", "them")
    return [f"{what} inside this folder won't be uploaded. Extract {them} first."]


def check(source: Source, free_bytes: int | None) -> Check:
    if not source.paths:
        return Check(errors=("Choose the files to upload first.",))
    errors = tuple(dict.fromkeys(e for p in source.paths if (e := _path_error(p))))
    if not errors and source.kind is Kind.TAKEOUT:
        errors = tuple(_mixed_up(source.paths))
    if errors:
        return Check(errors=errors)
    warnings = _zips_inside(source.paths)
    if source.kind is Kind.TAKEOUT:
        warnings += _missing_parts(source.paths)
    if free_bytes is not None and source.total_bytes > free_bytes:
        warnings.append(
            "These files are larger than your free storage. "
            "They may still fit, because files can get smaller."
        )
    takeout = source.kind is Kind.FOLDER and any(_is_takeout(p) for p in source.paths)
    left_out = sum(_left_out(p) for p in source.paths if p.is_dir()) if takeout else 0
    return Check(
        warnings=tuple(warnings), looks_like_takeout=takeout, left_out=left_out
    )
