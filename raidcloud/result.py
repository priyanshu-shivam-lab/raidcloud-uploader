"""Read how an upload went from immich-go's own report.

The exit code alone is not enough: the app may only say that everything was
uploaded when the report was there and says so.
"""

import re
from dataclasses import dataclass
from enum import Enum


class Outcome(Enum):
    DONE = "done"
    DONE_WITH_PROBLEMS = "done_with_problems"
    STORAGE_FULL = "storage_full"
    KEY_REJECTED = "key_rejected"
    STOPPED = "stopped"
    FAILED = "failed"
    NOTHING_FOUND = "nothing_found"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Result:
    outcome: Outcome
    uploaded: int = 0
    already_there: int = 0
    skipped: int = 0
    failed: int = 0
    problem_files: tuple[str, ...] = ()
    in_google_trash: int = 0  # left out on purpose
    other_error: bool = False  # something went wrong that is not about one file


# immich-go 0.32.0, internal/fileevent/fileevents.go
_UPLOADED = ("uploaded successfully", "server asset upgraded")
_ALREADY_THERE = (
    "server has duplicate",
    "discarded server better",
    "discarded local duplicate",
)
_SKIPPED = (
    "discarded banned",
    "discarded unsupported",
    "discarded filtered",
    "discarded not selected",
)

_ANSI = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[()][0-9A-Za-z]|[=>])"
)
_COUNT = re.compile(r"^\s*([A-Za-z][A-Za-z ]*?)\s*:\s+(\d+)\b", re.MULTILINE)
_ERROR_LINE = re.compile(r"^\S+ \S+ ERR ", re.MULTILINE)
_FAILED_FILE = re.compile(r'^\S+ \S+ ERR .*? file=(?:"((?:[^"\\]|\\.)*)"|(.+?)) error=')
_EVENT = re.compile(
    r"^\S+ \S+ (?:INF|WRN) "
    r"(discovered (?:image|video|unknown file|unsupported file|banned file)"
    r"|uploaded successfully|server asset upgraded|server has duplicate"
    r"|discarded [a-z ]+?)"
    r' file=(?:"((?:[^"\\]|\\.)*)"|(.+?))(?: reason=(.*))?$'
)
# A file of a folder outside the dates: filtered, and wrongly still pending.
_FILTERED_TWICE = re.compile(
    r'^\S+ \S+ WRN Asset already tracked file=(?:"((?:[^"\\]|\\.)*)"|(.+?)) '
    r"code=discarded filtered$"
)
# Files next to photos that are not photos: Google's data files and web page,
# the moving part of a Pixel photo (it is in the photo too), notes about edits
# on an iPhone, and what systems leave behind.
_JUNK_FILE = re.compile(
    r"\.(?:json|mp|mp~\d+|aae)$"
    r"|^(?:archive_browser\.html|thumbs\.db|desktop\.ini|\.ds_store|synofile_thumb_.*)$"
)
_JUNK_FOLDERS = {"@eadir", "@__thumb", ".spotlight-v100", ".photostructure"}
_NEW_ENTRY = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [A-Z]{3} ")


def _errors(log: str) -> list[str]:
    """The errors in the log. One can go on over several lines."""
    out: list[str] = []
    inside = False
    for line in log.splitlines():
        if _NEW_ENTRY.match(line):
            inside = bool(_ERROR_LINE.match(line))
            if inside:
                # Without the file's name, which can contain anything.
                text = _ERROR_LINE.sub("", line)
                out.append(re.sub(r" file=.*? error=", " error=", text))
        elif inside:
            out[-1] += "\n" + line
    return out


def _not_an_admin(error: str) -> bool:
    """At the end immich-go resumes the server's jobs, also when it did not pause
    them. Only an administrator may do that. With its screen on, being refused
    makes it end with exit code 1 and "context canceled", although every file
    was handled.
    """
    return (
        error.startswith("Immich Job command sent resume=") and "403 Forbidden" in error
    )


def _display(file: str) -> str:
    """The log has "<zip or folder>:<path inside it>"."""
    return file.split(":", 1)[-1]


def _nobody_misses(file: str) -> bool:
    parts = _display(file).lower().split("/")
    return bool(_JUNK_FILE.search(parts[-1])) or any(
        p.startswith("._") or p in _JUNK_FOLDERS for p in parts
    )


class _Files:
    """What the log says about each file, as sets that keep their order."""

    def __init__(self, log: str) -> None:
        self.found: dict[str, None] = {}
        self.uploaded: dict[str, None] = {}
        self.already_there: dict[str, None] = {}
        self.failed: dict[str, None] = {}
        self.skipped: dict[str, None] = {}  # by a rule of immich-go
        self.unknown: dict[str, None] = {}  # not in the totals of its report
        self.in_google_trash: dict[str, None] = {}
        # Same folder and name as another file, which was sent instead.
        self.not_compared: dict[str, None] = {}
        self.filtered_twice: dict[str, None] = {}
        for line in log.splitlines():
            if m := _FAILED_FILE.match(line):
                self.failed[m[1] if m[1] is not None else m[2]] = None
            elif m := _FILTERED_TWICE.match(line):
                self.filtered_twice[m[1] if m[1] is not None else m[2]] = None
            elif m := _EVENT.match(line):
                file = m[2] if m[2] is not None else m[3]
                if (group := self._group(m[1], file, m[4] or "")) is not None:
                    group[file] = None

    def _group(self, event: str, file: str, reason: str) -> dict[str, None] | None:
        if event in ("discovered image", "discovered video"):
            return self.found
        if event.startswith("discovered "):
            return None if _nobody_misses(file) else self.unknown
        if event in _UPLOADED:
            return self.uploaded
        if reason == "duplicated in the directory":
            return self.not_compared
        if reason == "discarding trashed file":
            return self.in_google_trash
        return self.already_there if event in _ALREADY_THERE else self.skipped

    @property
    def unfinished(self) -> list[str]:
        """Found, but nothing is known to have happened to them."""
        done = (
            self.uploaded
            | self.already_there
            | self.failed
            | self.skipped
            | self.in_google_trash
        )
        return [f for f in self.found if f not in done]


def read(
    console_text: str, log_text: str, exit_code: int | None, cancelled: bool
) -> Result:
    console = _ANSI.sub("", console_text)
    counts: dict[str, int] = {}
    for name, n in _COUNT.findall(console):
        counts[name] = int(n)  # the last report on the screen counts
    has_report = (
        "Event Report" in console and "Errors" in counts and "Pending" in counts
    )
    files = _Files(log_text)

    def total(names: tuple[str, ...]) -> int:
        return sum(counts.get(n, 0) for n in names)

    if has_report:
        uploaded = total(_UPLOADED)
        # Those that were not compared are among the pending ones too.
        already_there = max(0, total(_ALREADY_THERE) - len(files.not_compared))
        skipped = max(0, total(_SKIPPED) - len(files.in_google_trash))
        pending = max(0, counts["Pending"] - len(files.filtered_twice))
        failed = counts["Errors"] + pending
    else:
        # Stopped, or it crashed: the log still says what was done until then.
        uploaded = len(files.uploaded)
        already_there = len(files.already_there)
        skipped = len(files.skipped)
        failed = len(files.failed)
    skipped += len(files.unknown)

    errors = _errors(log_text)
    all_errors = "\n".join(errors)
    refused = any(_not_an_admin(e) for e in errors)
    other_error = any(
        not _not_an_admin(e) and e.strip() != "context canceled" for e in errors
    ) or not (exit_code == 0 or (exit_code == 1 and refused))

    if cancelled:
        outcome = Outcome.STOPPED
    elif "Quota has been exceeded" in all_errors:
        outcome = Outcome.STORAGE_FULL
    elif "401 Unauthorized" in all_errors:
        outcome = Outcome.KEY_REJECTED
    elif not has_report:
        outcome = Outcome.FAILED if exit_code else Outcome.UNKNOWN
    elif failed or other_error:
        outcome = Outcome.DONE_WITH_PROBLEMS
    elif not uploaded and not already_there:
        outcome = Outcome.NOTHING_FOUND
    elif skipped:
        outcome = Outcome.DONE_WITH_PROBLEMS
    else:
        outcome = Outcome.DONE

    # After a run that broke off, the unfinished files are simply the rest.
    unfinished = files.unfinished if outcome is Outcome.DONE_WITH_PROBLEMS else []
    names = [*files.failed, *unfinished, *files.skipped, *files.unknown]
    return Result(
        outcome,
        uploaded,
        already_there,
        skipped,
        failed,
        tuple(dict.fromkeys(_display(n) for n in names)),
        len(files.in_google_trash),
        other_error,
    )
