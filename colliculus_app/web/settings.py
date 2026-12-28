"""The page Settings: which Spine Colliculus reads (shown, not edited: the start enters it,
`--include`) and what comes from there, the four numbers, the wikis read for contradictions, the
address, and a language model of one's own. It edits colliculus.toml, keeping its comments; a value
that is the default is left out of the file."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Mapping, Sequence
from typing import Any

from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from colliculus.config import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    LEAST,
    SETTINGS,
    Config,
    ConfigError,
    load_config,
)
from colliculus.config_edit import edit_config
from colliculus.recurring import SCANNED
from colliculus.spine import SpineError
from colliculus_app.web.render import render
from colliculus_app.web.state import AppState, app_state

HOSTS = ("127.0.0.1", "0.0.0.0")  # as app/launcher.py takes them
KEY_FILE = "llm.key"  # in the instance's secrets/


def _values(config: Config) -> dict[str, Any]:
    return {
        **{key: getattr(config, key) for key in SETTINGS},
        "thinking": config.thinking,
        "contradictions": config.contradictions,
        "host": DEFAULT_HOST if config.host == "localhost" else config.host,
        "port": config.port,
        "base_url": config.llm.get("base_url", ""),
        "model": config.llm.get("model", ""),
    }


def _check(state: AppState) -> dict[str, Any]:
    """What comes from Spine: `trouble` with its code, or the facts of the page's line."""
    try:
        spine, wiki = state.runner.spine(), state.runner.wiki()
    except SpineError as exc:
        return {"trouble": exc.code}
    noted = sum(chat.asked is not None for chat in wiki.chats)
    return {
        "home": spine.home.resolve(),
        "wikis": list(spine.wikis),
        "chats": len(wiki.chats),
        "noted": noted,
        "model": spine.llm.model,
        "unreadable": wiki.unreadable,
    }


async def _page(
    request: Request, *, status: int = 200, typed: Mapping[str, Any] | None = None, error: str = ""
) -> Response:
    state = app_state(request)
    try:
        config = load_config(state.instance.config_path)
    except ConfigError as exc:
        return render(
            request,
            "settings.html",
            nav="settings",
            path=state.instance.config_path,
            broken=str(exc),
        )
    return render(
        request,
        "settings.html",
        status=status,
        nav="settings",
        path=state.instance.config_path,
        include=None if config.include is None else config.include.resolve(),
        values=typed or _values(config),
        check=await asyncio.to_thread(_check, state),
        own={key: config.llm.get(key, "") for key in ("model", "base_url")}
        if config.llm.get("model") or config.llm.get("base_url")
        else None,
        key_set="api_key_file" in config.llm or "api_key_env" in config.llm,
        settings={key: LEAST.get(key, 1) for key in SETTINGS},
        whole=state.runner.store.get_meta(SCANNED),  # when the last whole search was
        busy=state.worker.busy,
        failed=error,
        said=request.query_params.get("said"),
    )


async def page(request: Request) -> Response:
    return await _page(request)


async def save(request: Request) -> Response:
    state = app_state(request)
    sent = await request.form()
    form = {key: str(value).strip() for key, value in sent.items()}
    ticked = tuple(str(name) for name in sent.getlist("contradictions"))
    typed = {**form, "thinking": "thinking" in form, "contradictions": ticked}
    async with state.edit_lock:
        try:
            before = load_config(state.instance.config_path)
            _store(state, form, ticked, before)
        except ConfigError as exc:
            return await _page(request, status=422, typed=typed, error=str(exc))
        after = load_config(state.instance.config_path)
    moved = (before.host, before.port) != (after.host, after.port)
    return RedirectResponse(f"/settings?said={'restart' if moved else 'saved'}", status_code=303)


def _store(
    state: AppState, form: Mapping[str, str], ticked: Sequence[str], before: Config
) -> None:
    host = form.get("host", DEFAULT_HOST)
    if host not in HOSTS:
        raise ConfigError("server.host: must be one of " + ", ".join(HOSTS))
    changes: dict[str, Any] = {}
    for key, default in SETTINGS.items():
        changes[key] = _unless(_number(form, key), default)
    changes["thinking"] = _unless("thinking" in form, True)
    if "contradictions_shown" in form:  # else the page had no wikis to tick
        wikis = _check(state).get("wikis", [])
        # one that was not offered stays: its folder may be on a disk that is away just now
        away = [name for name in before.contradictions if name not in wikis]
        changes["contradictions"] = [*(name for name in ticked if name in wikis), *away] or None
    changes["server.host"] = _unless(host, DEFAULT_HOST)
    changes["server.port"] = _number(form, "port", DEFAULT_PORT)
    changes["llm.base_url"] = form.get("base_url") or None
    changes["llm.model"] = form.get("model") or None
    key, key_file = form.get("key", ""), state.instance.secrets_dir / KEY_FILE
    # A key belongs to its address: it neither stays without a model of one's own nor follows to
    # another address.
    drop = "key_drop" in form or form.get("base_url", "") != before.llm.get("base_url", "")
    drop = drop or not (form.get("base_url") or form.get("model"))
    if key:
        changes |= {"llm.api_key_file": f"secrets/{KEY_FILE}", "llm.api_key_env": None}
    elif drop:
        changes |= {"llm.api_key_file": None, "llm.api_key_env": None}
    edit_config(state.instance.config_path, changes)
    if key:
        fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with open(fd, "w", encoding="utf-8") as file:
            file.write(key + "\n")
    elif drop:
        key_file.unlink(missing_ok=True)


def _unless(value: Any, default: Any) -> Any:
    """None, which takes the key out of the file, for a default."""
    return None if value == default else value


def _number(form: Mapping[str, str], key: str, default: int | None = None) -> int:
    text = form.get(key, "")
    if not text and default is not None:
        return default
    try:
        return int(text)
    except ValueError:
        raise ConfigError(f"{key}: must be a whole number") from None


routes = [Route("/settings", page), Route("/settings", save, methods=["POST"])]
