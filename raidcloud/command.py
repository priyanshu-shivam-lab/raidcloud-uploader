"""The immich-go command for a source."""

import shlex
from collections.abc import Mapping
from pathlib import Path

from core.command_builder import build_plan_from_state
from core.models import CommandPlan
from raidcloud import options, settings
from raidcloud.source import Kind, Source


def build(
    source: Source,
    key: str,
    binary: str,
    log_file: Path,
    values: Mapping[str, options.Value] | None = None,
) -> CommandPlan:
    """The key only ends up in ``plan.env``, never in the command line.

    ``values`` are the advanced options, our defaults if left out.
    """
    if not source.paths:
        raise ValueError("nothing to upload")
    if values is None:
        values = options.defaults()
    if wrong := options.problems(source.kind, values, source.album_per_folder):
        raise ValueError("; ".join(wrong))
    plan = _plan(
        source.kind,
        source.album_per_folder,
        values,
        path="\n".join(str(p) for p in source.paths),
        key=key,
        binary=binary,
    )
    plan.argv.insert(2, f"--log-file={log_file}")
    return plan


def preview(
    kind: Kind, values: Mapping[str, options.Value], album_per_folder: bool = False
) -> str:
    """The command to show: every option, without the files and the key."""
    plan = _plan(kind, album_per_folder, values, path="x", key="x", binary="immich-go")
    return shlex.join(["immich-go", *plan.argv[:-1]])


def _plan(
    kind: Kind,
    album_per_folder: bool,
    values: Mapping[str, options.Value],
    *,
    path: str,
    key: str,
    binary: str,
) -> CommandPlan:
    simple, advanced = options.states(kind, values)
    if kind is Kind.FOLDER:
        simple["folder-album"] = "FOLDER" if album_per_folder else "NONE"
    plan = build_plan_from_state(
        options.TABS[kind],
        # Twelve hours: a large video on a slow line, and its conversion.
        {"server": settings.SERVER_URL, "api_key": key, "client_timeout_minutes": 720},
        {"path": path, **simple},
        binary_path=binary,
        advanced_state=advanced,
    )
    if plan.errors:
        raise ValueError("; ".join(plan.errors))
    # About an administrator's key, which customers do not have, and about what
    # stacking does in choices we do not offer.
    plan.warnings.clear()
    return plan
