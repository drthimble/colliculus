"""What Colliculus needs of Spine's spine.toml: the home wiki's folder and the language model of
[enrich]. Spine owns that file and may add keys and blocks at any time, so everything else is passed
over without a word."""
# Counterparts of _key: Spine's read_secret in spine/secret.py, Thalamus' resolve_secret in src/thalamus/core/config.py.

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from colliculus.config import SAMPLING, Config, ConfigError, anchored, read_toml

# Spine's shipped language packs; another id goes into the prompt as it is
LANGUAGES = {"de": "German", "en": "English"}
TIMEOUT = 900.0
MAX_OUTPUT_TOKENS = 8192
ROOM_TO_THINK = 32768  # the least max_output_tokens of a model that thinks: its thoughts count
# How an extra_body turns a model's thinking off (Spine's spine/enrich/thinking_off.json). For
# summaries that is right; finding questions got much worse without: three recurring ones instead of
# eleven.
THINKING_OFF = {"chat_template_kwargs": {"enable_thinking": False, "thinking": False}}
NO_EFFORT = ("none", "minimal")


class SpineError(Exception):
    """Something is missing in Spine; `code` says what: no_include, unreadable, no_home_wiki,
    home_missing, no_enrich or no_key."""

    def __init__(self, code: str, text: str) -> None:
        super().__init__(text)
        self.code = code


@dataclass(frozen=True)
class LLMConfig:
    base_url: str
    model: str
    api_key: str | None
    timeout: float
    max_output_tokens: int
    sampling: dict[str, Any]
    extra_body: dict[str, Any]


@dataclass(frozen=True)
class Spine:
    home: Path  # the working copy of the home wiki
    wikis: dict[str, Path]  # the others by the name of their sink, those whose folder is there
    language: str  # as the prompts name it: "German"
    llm: LLMConfig


def read_spine(config: Config, environ: Mapping[str, str]) -> Spine:
    if config.include is None:
        raise SpineError("no_include", "colliculus.toml names no spine.toml")
    try:
        data = read_toml(config.include)
    except ConfigError as exc:
        raise SpineError("unreadable", str(exc)) from None
    folder = config.include.parent
    home = _home(data.get("sinks"), folder)
    enrich = data.get("enrich")
    if not isinstance(enrich, dict):
        raise SpineError("no_enrich", "spine.toml has no [enrich]")
    language = str(enrich.get("language", "de"))
    return Spine(
        home=home,
        wikis=_wikis(data.get("sinks"), folder, home),
        language=LANGUAGES.get(language, language),
        llm=_llm(enrich, folder, config, environ),
    )


def _home(sinks: object, folder: Path) -> Path:
    tables = list(sinks.values()) if isinstance(sinks, dict) else []
    wikis = [
        s
        for s in tables
        if isinstance(s, dict) and s.get("provider") == "wiki" and isinstance(s.get("repo"), str)
    ]
    marked = [s for s in wikis if s.get("home") is True] or (wikis if len(wikis) == 1 else [])
    if not marked:
        raise SpineError("no_home_wiki", "spine.toml has no home wiki")
    home = anchored(marked[0]["repo"], folder)
    if not home.is_dir():
        raise SpineError("home_missing", "the folder of the home wiki does not exist")
    return home


def _wikis(sinks: object, folder: Path, home: Path) -> dict[str, Path]:
    found = {
        name: anchored(sink["repo"], folder)
        for name, sink in (sinks.items() if isinstance(sinks, dict) else ())
        if isinstance(sink, dict)
        and sink.get("provider") == "wiki"
        and isinstance(sink.get("repo"), str)
    }
    return {name: path for name, path in found.items() if path != home and path.is_dir()}


def _llm(
    enrich: Mapping[str, Any], folder: Path, config: Config, environ: Mapping[str, str]
) -> LLMConfig:
    own = config.llm
    both = {**enrich, **own}
    if not isinstance(both.get("base_url"), str) or not isinstance(both.get("model"), str):
        raise SpineError("no_enrich", "neither [enrich] nor [llm] names base_url and model")
    # A key belongs to its address: with an address of its own, Spine's key is never sent there.
    alone = own.keys() & {"base_url", "api_key_file", "api_key_env"}
    source, anchor = (own, config.path.parent) if alone else (enrich, folder)
    try:
        timeout, room = (
            float(both.get("timeout", TIMEOUT)),
            int(both.get("max_output_tokens", MAX_OUTPUT_TOKENS)),
        )
    except TypeError, ValueError:
        raise SpineError(
            "no_enrich", "[enrich] of spine.toml has a value that is no number"
        ) from None
    if config.thinking and "max_output_tokens" not in own:
        room = max(room, ROOM_TO_THINK)
    extra = both.get("extra_body")
    if config.thinking and "extra_body" not in own and isinstance(extra, dict):
        extra = _thinking(extra)
    return LLMConfig(
        base_url=both["base_url"].rstrip("/"),
        model=both["model"],
        api_key=_key(source, anchor, environ),
        timeout=timeout,
        max_output_tokens=room,
        sampling={key: both[key] for key in SAMPLING if both.get(key) is not None},
        extra_body=dict(extra) if isinstance(extra, dict) else {},
    )


def _thinking(extra: Mapping[str, Any]) -> dict[str, Any]:
    """`extra` without what turns thinking off; the model's own default holds then."""
    kept = dict(extra)
    if kept.get("reasoning_effort") in NO_EFFORT:
        del kept["reasoning_effort"]
    for block, switches in THINKING_OFF.items():
        if isinstance(kept.get(block), dict):
            kept[block] = {
                key: value
                for key, value in kept[block].items()
                if switches.get(key, ...) is not value
            }
            if not kept[block]:
                del kept[block]
    return kept


def _key(table: Mapping[str, Any], anchor: Path, environ: Mapping[str, str]) -> str | None:
    file, variable = table.get("api_key_file"), table.get("api_key_env")
    if isinstance(file, str):
        try:
            key = anchored(file, anchor).read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            key = ""
    elif isinstance(variable, str):
        key = environ.get(variable, "").strip()
    else:
        return None
    if not key:
        raise SpineError("no_key", "the key of the language model cannot be read")
    if not (key.isascii() and key.isprintable()):  # it goes into a header
        raise SpineError("no_key", "the key of the language model holds a character no key has")
    return key
