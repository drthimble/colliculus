"""The app's own file, colliculus.toml: where Spine's spine.toml lies, the address of the app, four
settings and, if wanted, keys for the language model that win over Spine's. Errors name the key,
never its value."""

from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8750
SETTINGS = {
    "search_every_minutes": 5,
    "later_days": 14,
    "recurring_every_weeks": 4,
    "recurring_months": 12,
}
LEAST = {"search_every_minutes": 0}  # the others: 1
MOST = {
    "search_every_minutes": 10080,  # a week
    "later_days": 3650,
    "recurring_every_weeks": 520,
    "recurring_months": 1200,
}
SAMPLING = ("temperature", "top_p", "top_k", "min_p", "presence_penalty", "repetition_penalty")


class ConfigError(Exception):
    """The file cannot be used; the text names the file or the key and the reason."""


@dataclass(frozen=True)
class Config:
    path: Path
    include: Path | None  # Spine's spine.toml, absolute
    host: str
    port: int
    search_every_minutes: int  # how often the app looks whether something is due; 0: never
    later_days: int  # "later" hides a question this long
    recurring_every_weeks: int  # how often the whole history is searched for recurring questions
    recurring_months: int  # how far back that search looks
    thinking: bool  # let the model think, also when Spine turned it off for its summaries
    contradictions: tuple[str, ...]  # the wikis (sinks of spine.toml) read for contradictions
    llm: dict[str, Any]  # the keys of [llm]; each wins over the same key of Spine's [enrich]


def load_config(path: Path) -> Config:
    data = read_toml(path)
    unknown = sorted(set(data) - {"include", "server", "llm", "thinking", "contradictions", *SETTINGS})
    if unknown:
        raise ConfigError(f"unknown key: {', '.join(unknown)}")
    include = data.get("include")
    if include is not None and (not isinstance(include, str) or not include.strip()):
        raise ConfigError("include: must be the path of a spine.toml")
    server = _table(data, "server")
    host = server.get("host", DEFAULT_HOST)
    if not isinstance(host, str) or not host:
        raise ConfigError("server.host: must be an address")
    thinking = data.get("thinking", True)
    if not isinstance(thinking, bool):
        raise ConfigError("thinking: must be true or false")
    names = data.get("contradictions", [])
    if not isinstance(names, list) or not all(isinstance(n, str) and n.strip() for n in names):
        raise ConfigError("contradictions: must be a list of names")
    return Config(
        path=path,
        include=None if include is None else anchored(include, path.parent),
        host=host,
        port=_number(server.get("port", DEFAULT_PORT), "server.port", 1, 65535),
        thinking=thinking,
        contradictions=tuple(dict.fromkeys(names)),
        llm=_llm(_table(data, "llm")),
        **{
            key: _number(data.get(key, default), key, LEAST.get(key, 1), MOST[key])
            for key, default in SETTINGS.items()
        },
    )


def read_toml(path: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"{path.name} cannot be read ({type(exc).__name__})") from None
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path.name}, line {exc.lineno}: no valid TOML") from None


def anchored(value: str, folder: Path) -> Path:
    """`value` as an absolute path; a relative one starts at `folder`, also one with a ~user nobody
    knows, which is then missing there."""
    return folder / os.path.expanduser(value)  # Path.expanduser raises for that one


def _table(data: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    value = data.get(key, {})
    if not isinstance(value, dict):
        raise ConfigError(f"{key}: must be a table")
    return value


def _llm(table: Mapping[str, Any]) -> dict[str, Any]:
    for key, value in table.items():
        number = isinstance(value, int | float) and not isinstance(value, bool)
        if key in ("base_url", "model", "api_key_file", "api_key_env"):
            fine, wanted = isinstance(value, str) and bool(value.strip()), "a text"
        elif key == "max_output_tokens":
            fine, wanted = isinstance(value, int) and number and value > 0, "a whole number from 1"
        elif key == "timeout":
            fine, wanted = number and value > 0, "a number of seconds"
        elif key in SAMPLING:
            fine, wanted = number, "a number"
        elif key == "extra_body":
            fine, wanted = isinstance(value, dict), "a table"
        else:
            raise ConfigError(f"unknown key: llm.{key}")
        if not fine:
            raise ConfigError(f"llm.{key}: must be {wanted}")
    return dict(table)


def _number(value: object, key: str, low: int, high: int | None = None) -> int:
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or value < low
        or (high is not None and value > high)
    ):
        raise ConfigError(
            f"{key}: must be a whole number from {low}" + ("" if high is None else f" to {high}")
        )
    return value
