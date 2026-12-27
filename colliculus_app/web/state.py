"""What the routes of one app share: its instance, the secret and the cookie value of this start,
its port, the run and its worker, the token of /mcp and how it quits. create_app keeps one AppState
in `app.state.web`; a route reads it through app_state(request)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field

from starlette.requests import Request

from colliculus.runner import Runner
from colliculus.worker import Worker
from colliculus_app.instance import Instance
from colliculus_app.token import McpToken


@dataclass
class AppState:
    instance: Instance
    secret: str  # the app's secret: the start URL's key
    # the cookie's value for this start of the app (secrets.token_urlsafe(32)), never the secret
    token: str
    # the guard's allowed hosts; a server started on port 0 sets it once it knows its port
    port: int
    runner: Runner
    worker: Worker
    mcp_token: McpToken
    shutdown: Callable[[], None]  # runs once the page of POST /quit has gone out
    # where the app listens: 127.0.0.1, or 0.0.0.0 for /mcp from other computers too
    address: str = "127.0.0.1"
    edit_lock: asyncio.Lock = field(default_factory=asyncio.Lock)  # one change of a file at a time
    # the start of Spine from the overview (overview.start_spine): None once it answers, else why
    # it does not
    spine_start: asyncio.Future[str | None] | None = None


def app_state(request: Request) -> AppState:
    """The AppState of the app that handles `request`."""
    return request.app.state.web
