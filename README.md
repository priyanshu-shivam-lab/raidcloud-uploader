# RaidCloud Uploader

A desktop app that moves a large photo collection into a RaidCloud account. You choose a Google Photos Takeout or a folder and press Start. The app runs [immich-go](https://github.com/simulot/immich-go) and shows it working.

It can be stopped and started again: photos that are already in the account are not sent a second time.

**This is a test version.** It uploads to RaidCloud's test server and says TEST in its title.

## Options and their defaults

**Advanced** on the choose screen lists immich-go's options. The ones it offers, and RaidCloud's defaults, are in [`raidcloud/options.toml`](raidcloud/options.toml):

- change `default` to change what everybody starts with
- add `shown = false` to hide an option; its default still applies

Changes a customer makes last until the app is closed. The next start uses RaidCloud's defaults again.

Not offered, because they could break an upload, falsify the summary or need an administrator: the server, timeouts, pausing the server's jobs, logging, overwriting, dry runs, and the `Keep…` choices that leave out one photo of a pair. The server, the timeout and the jobs setting are fixed in [`raidcloud/command.py`](raidcloud/command.py).

## What is where

| Folder | What it is |
|---|---|
| `raidcloud_app.py` | Starts the app |
| `raidcloud/` | The screens and what they decide |
| `core/` | Builds the immich-go command, keeps the key, downloads and runs immich-go |
| `gui/`, `crates/alacritty_pty/` | The terminal in the upload screen |
| `tests/` | Tests, with real output of immich-go 0.32.0 in `tests/raidcloud/fixtures/` |
| `scripts/raidcloud/` | A development container, so that uv, Rust and Qt need not be installed |

## Working on it

    scripts/raidcloud/dev.sh uv sync --locked --dev          # once
    scripts/raidcloud/dev.sh xvfb-run -a uv run --no-sync pytest -n 6 --dist loadscope
    scripts/raidcloud/dev.sh uv run --no-sync ruff check .

With uv and Rust installed on the computer: `uv sync --dev`, then `uv run raidcloud_app.py`. `RAIDCLOUD_UPLOADER_SERVER` points the test version to another server.

Every push to `main` tests and builds the Windows app. The finished app then uploads twice, with the real immich-go, to `tests/raidcloud/fake_immich.py`, a stand-in for Immich. The app is the artifact `RaidCloud-Uploader-TEST-Windows` of the run.

`tests/raidcloud/test_rehearsal.py` runs the whole app against a real, throwaway Immich. Its first lines say how.

## Good to know

- **It needs RaidCloud's optimizer in front of Immich**, in the version that shows immich-go the original checksums. With an older one, a second run sends converted files again.
- **immich-go always ends with exit code 1 for customers**: at the end it resumes the server's jobs, which only an administrator may do. `raidcloud/result.py` accepts that one error, and only when the report shows no failed or unfinished files.
- **The summary does not trust immich-go's totals alone.** Files of a kind it does not know are only in its log, files it dropped because another has the same folder and name count as "already there", and a photo in the account's trash counts as uploaded. `raidcloud/result.py` and `result_text` in `raidcloud/window.py` correct that.
- **One Takeout at a time.** immich-go merges everything it gets by folder and name, so two exports together would lose photos. `raidcloud/source.py` refuses that, leaves out second copies of a part, and passes every extracted part by itself.
- **A new immich-go version** needs new checksums in `raidcloud/installer.py`, new recordings in `tests/raidcloud/fixtures/`, a look at `core/flags.toml`, and a rehearsal: the app depends on the wording of its report and of its last screen.

## Licences

See [`NOTICE.md`](NOTICE.md) and [`LICENSE`](LICENSE).
