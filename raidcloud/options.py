"""The immich-go options under "Advanced". Which ones, and our defaults, are in options.toml."""

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from core.flag_registry import REGISTRY, FlagDef
from core.validation import clean_date_range, validate_date_range
from raidcloud.source import Kind

Value = str | int | bool

TABS = {Kind.TAKEOUT: "upload-gp", Kind.FOLDER: "upload-folder"}

# immich-go 0.32.0 takes a part of a date alone, but only whole days as a pair.
_DATES = re.compile(r"\d{4}(-\d\d(-\d\d)?)?|\d{4}-\d\d-\d\d,\d{4}-\d\d-\d\d")
_ON_ERRORS = re.compile(r"stop|continue|\d+")


@dataclass(frozen=True)
class Option:
    flag: str
    label: str
    default: Value
    type: str  # bool, int, enum, text, date_range, extensions, csv_repeat, lines_repeat
    definitions: Mapping[Kind, FlagDef]
    choices: tuple[str, ...] = ()
    placeholder: str = ""
    shown: bool = True
    leaves_out: bool = False
    minimum: int = 0
    maximum: int = 0

    def problem(self, value: Value) -> str:
        """Why immich-go would refuse this value, or nothing."""
        if self.flag == "on-errors" and not _ON_ERRORS.fullmatch(str(value).strip()):
            return "Errors: enter a number, stop or continue."
        if self.type == "date_range" and (dates := clean_date_range(str(value))):
            if not _DATES.fullmatch(dates) or not validate_date_range(dates)[0]:
                return (
                    "The date is not valid. Enter a year, month or day, such as 2023 or "
                    "2023-05, or two full days, such as 2023-01-01,2023-06-30."
                )
        return ""


def read(text: str) -> tuple[Option, ...]:
    """The options in the text of options.toml. ValueError when one is not right."""
    return tuple(_option(dict(entry)) for entry in tomllib.loads(text)["option"])


def _option(entry: dict) -> Option:
    flag = entry.pop("flag")
    definitions = {
        kind: d
        for kind, tab in TABS.items()
        for d in REGISTRY.flags[tab]
        if d.flag == flag
    }
    if not definitions:
        raise ValueError(f"immich-go has no option {flag}")
    any_kind = next(iter(definitions.values()))
    choices = tuple(entry.pop("choices", any_kind.options))
    option = Option(
        flag=flag,
        label=entry.pop("label"),
        default=entry.pop("default"),
        type=any_kind.kind,
        definitions=definitions,
        choices=choices,
        placeholder=entry.pop("placeholder", ""),
        shown=entry.pop("shown", True),
        leaves_out=entry.pop("leaves_out", False),
        minimum=any_kind.min_val or 0,
        maximum=any_kind.max_val or 0,
    )
    if entry:
        raise ValueError(f"{flag}: unknown setting {', '.join(entry)}")
    if not set(choices) <= set(any_kind.options):
        raise ValueError(f"{flag}: a choice immich-go does not have")
    wanted = {"bool": bool, "int": int}.get(option.type, str)
    default = option.default
    if type(default) is not wanted or option.problem(default):
        raise ValueError(f"{flag}: wrong default {default!r}")
    if choices and default not in choices:
        raise ValueError(f"{flag}: the default is not one of the choices")
    if isinstance(default, int) and not isinstance(default, bool):
        if not option.minimum <= default <= option.maximum:
            raise ValueError(f"{flag}: the default is out of range")
    return option


ALL = read(Path(__file__).with_name("options.toml").read_text(encoding="utf-8"))


def defaults() -> dict[str, Value]:
    return {o.flag: o.default for o in ALL}


def for_kind(kind: Kind) -> list[Option]:
    return [o for o in ALL if kind in o.definitions]


def changed(kind: Kind, values: Mapping[str, Value]) -> list[Option]:
    """The options the customer set to something else than we did."""
    return [o for o in for_kind(kind) if values[o.flag] != o.default]


def leaves_files_out(kind: Kind, values: Mapping[str, Value]) -> bool:
    return any(o.leaves_out for o in changed(kind, values))


def problems(
    kind: Kind, values: Mapping[str, Value], album_per_folder: bool = False
) -> list[str]:
    """What immich-go would refuse to start with."""
    found = [p for o in for_kind(kind) if (p := o.problem(values[o.flag]))]
    if (
        kind is Kind.FOLDER
        and album_per_folder
        and str(values.get("into-album", "")).strip()
    ):
        found.append(
            "Choose either an album for each folder, or one album for everything."
        )
    return found


def states(kind: Kind, values: Mapping[str, Value]) -> tuple[dict, dict]:
    """The options as the command builder wants them: its simple and its advanced ones.

    What immich-go does by itself is left out.
    """
    simple: dict = {}
    advanced: dict = {}
    for option in for_kind(kind):
        definition, value = option.definitions[kind], values[option.flag]
        if isinstance(value, str):
            value = value.strip()
        if value in ("", definition.default):
            continue
        if definition.mode == "simple":
            simple[definition.key] = value
        else:
            advanced[definition.key] = {"enabled": True, "value": value}
    return simple, advanced
