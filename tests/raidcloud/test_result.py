import re
from pathlib import Path

import pytest

from raidcloud.result import Outcome, read

FIXTURES = Path(__file__).parent / "fixtures"


def rec(name):
    return tuple(
        (FIXTURES / f"{name}.{k}.txt").read_text(encoding="utf-8")
        for k in ("console", "log")
    )


def photos_only(name):
    """The recorded folder also had a notes.txt in it."""
    console, log = rec(name)
    return console, re.sub(r".*notes\.txt.*\n", "", log)


def test_ok_run():
    r = read(*photos_only("ok"), 0, False)
    assert (r.outcome, r.uploaded, r.already_there, r.skipped, r.failed) == (
        Outcome.DONE,
        2,
        0,
        0,
        0,
    )
    assert r.problem_files == ()


def test_second_run():
    r = read(*photos_only("again"), 0, False)
    assert (r.outcome, r.uploaded, r.already_there, r.failed) == (Outcome.DONE, 0, 2, 0)


@pytest.mark.parametrize("code", [0, 1])
def test_errors(code):
    r = read(*rec("errors"), code, False)
    assert (r.outcome, r.uploaded, r.failed) == (Outcome.DONE_WITH_PROBLEMS, 1, 1)
    assert r.problem_files == ("broken.jpg",)


def test_storage_full():
    r = read(*rec("quota"), 1, False)
    assert (r.outcome, r.failed) == (Outcome.STORAGE_FULL, 2)


def test_key_rejected():
    assert read(*rec("badkey"), 1, False).outcome is Outcome.KEY_REJECTED


def test_server_down():
    assert read(*rec("down"), 1, False).outcome is Outcome.FAILED


def test_no_report_is_never_done():
    assert read("", "", 0, False).outcome is Outcome.UNKNOWN
    assert read("", "", 1, False).outcome is Outcome.FAILED
    assert read("", "", None, False).outcome is Outcome.UNKNOWN


def test_half_a_report_is_never_done():
    console, log = rec("ok")
    assert (
        read(console.split("Event Report")[0], log, 0, False).outcome is Outcome.UNKNOWN
    )


def test_cancelled():
    assert read(*rec("ok"), 1, True).outcome is Outcome.STOPPED
    assert read("", "", None, True).outcome is Outcome.STOPPED


def test_pending_counts_as_failed():
    console, log = rec("ok")
    console = re.sub(r"Pending:\s+0", "Pending:             3", console)
    r = read(console, log, 0, False)
    assert (r.outcome, r.failed) == (Outcome.DONE_WITH_PROBLEMS, 3)


def test_skipped_files_are_a_problem():
    console, log = photos_only("ok")
    r = read(
        console + "  discarded unsupported              :       4  (1 KB)\n",
        log,
        0,
        False,
    )
    assert (r.outcome, r.skipped) == (Outcome.DONE_WITH_PROBLEMS, 4)


def test_terminal_colours_are_ignored():
    console, log = rec("ok")
    coloured = re.sub(r"(\d+)", "\x1b[1;32m\\1\x1b[0m", console)
    assert read(coloured, log, 0, False) == read(console, log, 0, False)


def test_names_of_problem_files():
    line = "2026-12-31 02:09:59 ERR {} file={} error=AssetUpload, POST, https://server/api/assets, 502\n"
    log = (
        line.format("server error", '"takeout-001.zip:Takeout/Google Photos/a b.jpg"')
        + line.format("upload failed", "photos:trip to = sea/c d.jpg")
        + line.format("file access error", "photos:e.jpg")
        + line.format("server error", "photos:e.jpg")
    )
    r = read(rec("errors")[0], log, 1, False)
    assert r.problem_files == (
        "Takeout/Google Photos/a b.jpg",
        "trip to = sea/c d.jpg",
        "e.jpg",
    )


def test_a_photo_named_after_an_error_is_only_a_photo():
    log = "2026-12-31 02:09:59 INF uploaded successfully file=photos:401 Unauthorized Quota has been exceeded.jpg\n"
    assert read(rec("ok")[0], log, 0, False).outcome is Outcome.DONE


def test_run_with_its_screen_on():
    """Every customer's run ends like this: exit code 1, because they may not
    resume the server's jobs, which only an administrator can."""
    r = read(*rec("screen"), 1, False)
    assert (r.outcome, r.already_there, r.failed) == (Outcome.DONE, 8, 0)


@pytest.mark.parametrize(
    "change",
    [
        # Another error next to the known one.
        lambda log: log + "2026-12-31 02:09:59 ERR can't create album error=502\n",
        # Stopped from the keyboard, inside the terminal.
        lambda log: log.replace(
            "ERR context canceled", "ERR interrupted: Ctrl+C or Ctrl+Q pressed"
        ),
        # Not the reason that is known to be harmless.
        lambda log: re.sub(r".* ERR Immich Job command sent.*\n", "", log),
        lambda log: "",
    ],
)
def test_other_exit_codes_are_not_explained_away(change):
    console, log = rec("screen")
    assert change(log) != log
    assert read(console, change(log), 1, False).outcome is Outcome.DONE_WITH_PROBLEMS


def test_known_exit_code_does_not_hide_failed_files():
    console, log = rec("screen")
    console = re.sub(r"Pending:\s+0", "Pending:             3", console)
    assert read(console, log, 1, False).outcome is Outcome.DONE_WITH_PROBLEMS


def test_other_exit_code_than_1():
    assert read(*rec("screen"), 2, False).outcome is Outcome.DONE_WITH_PROBLEMS


# ── Real runs that must not look better than they were ───────


def test_files_immich_go_does_not_know_are_skipped():
    r = read(*rec("unknown_ext"), 1, False)
    assert (r.outcome, r.uploaded, r.skipped, r.failed) == (
        Outcome.DONE_WITH_PROBLEMS,
        1,
        3,
        0,
    )
    assert r.problem_files == ("IMG.nrw", "clip.xyz", "holiday.zip")


def test_nothing_to_upload_is_not_done():
    r = read(*rec("only_zip_in_folder"), 1, False)
    assert (r.outcome, r.skipped) == (Outcome.NOTHING_FOUND, 1)
    assert r.problem_files == ("holiday-photos.zip",)


@pytest.mark.parametrize(
    "name",
    [
        "z:Takeout/Google Photos/user-generated-memory-titles.json",
        "z:Takeout/Google Photos/Goa trip/PXL_20230101.MP",
        "z:Takeout/Google Photos/Goa trip/PXL_20230101.MP~2",
        "z:Takeout/archive_browser.html",
        "photos:trip/Thumbs.db",
        "photos:desktop.ini",
        "photos:.DS_Store",
        "photos:trip/._a.jpg",
        "photos:trip/@eaDir/a.jpg/x.dat",
        "photos:IMG_0001.AAE",
    ],
)
def test_files_nobody_misses(name):
    console, log = rec("screen")
    log += f"2026-12-31 02:09:59 WRN discovered unknown file file={name} reason=useless file\n"
    r = read(console, log, 1, False)
    assert (r.outcome, r.skipped, r.problem_files) == (Outcome.DONE, 0, ())


def test_folder_left_out_by_its_name():
    console, log = rec("screen")
    log += "2026-12-31 02:09:59 WRN discovered banned file file=photos:thumbnails reason=banned folder\n"
    r = read(console, log, 1, False)
    assert (r.outcome, r.problem_files) == (
        Outcome.DONE_WITH_PROBLEMS,
        ("thumbnails",),
    )


def test_googles_trash_is_not_a_problem():
    r = read(*rec("google_trash"), 1, False)
    assert (r.outcome, r.uploaded, r.skipped, r.in_google_trash) == (
        Outcome.DONE,
        1,
        0,
        1,
    )
    assert r.problem_files == ()


def test_photo_with_the_same_name_in_another_takeout():
    """immich-go sends one of the two and never looks at the other."""
    r = read(*rec("two_exports"), 1, False)
    assert (r.outcome, r.uploaded, r.already_there, r.failed) == (
        Outcome.DONE_WITH_PROBLEMS,
        1,
        0,
        1,
    )
    assert r.problem_files == ("Takeout/Google Photos/Photos from 2020/IMG_0001.jpg",)


def test_damaged_file_in_a_zip_is_named():
    r = read(*rec("corrupt"), 1, False)
    assert (r.outcome, r.uploaded, r.failed) == (Outcome.DONE_WITH_PROBLEMS, 2, 1)
    assert r.problem_files == ("Takeout/Google Photos/Photos from 2020/1.jpg",)


def test_stopped_run_counts_what_was_sent():
    console, log = rec("stopped")
    assert "Event Report" not in console
    r = read(console, log, None, True)
    sent = log.count(" INF uploaded successfully ")
    assert sent > 0
    assert (r.outcome, r.uploaded, r.failed, r.problem_files) == (
        Outcome.STOPPED,
        sent,
        0,
        (),
    )


def test_logged_error_with_exit_code_0():
    r = read(*rec("unreadable_subfolder_admin"), 0, False)
    assert (r.outcome, r.failed, r.other_error) == (Outcome.DONE_WITH_PROBLEMS, 0, True)


def test_photo_outside_the_dates_is_skipped_not_failed():
    """immich-go counts it as filtered and as pending."""
    console, log = rec("date_range")
    assert "Pending:             1" in console
    r = read(console, log, 1, False)
    assert (r.uploaded + r.already_there, r.skipped, r.failed) == (1, 1, 0)
    assert r.outcome is Outcome.DONE_WITH_PROBLEMS
    assert r.problem_files == ("IMG_20190101_101010.jpg",)


def test_other_pending_files_still_count_next_to_filtered_ones():
    console, log = rec("date_range")
    console = console.replace("Pending:             1", "Pending:             2")
    assert read(console, log, 1, False).failed == 1
