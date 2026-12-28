"""The page "Overview" (GET /overview), the start page, as Spine's and Thalamus' are theirs.
Tiles: the question that comes first, when questions last came up, with the last search, and when
one was last answered. They name no number of open questions: the list is an offer, not a to-do
list. "Search now" (POST /run) starts a search, whose panel stands on top while it runs. The card
Server: where the app listens and who reaches it, and "restart needed" while the file says
otherwise.

The card "Companion apps", only while colliculus.toml names a spine.toml (as the sidebar's item
"Spine"): its row loads on its own (GET /overview/companions, htmx), so the page never waits for
`spine-app --url`. The row says whether Spine is installed, running (with "Open ↗", GET /spine),
not running (with "Start"), starting (it loads itself again every second) or did not start (why, and
"Start" again). "Start" (POST /overview/spine/start) runs spine.start in a daemon thread, one at a
time; there is no "Stop": Spine is the base. A second row, Thalamus', is the module companion's."""

from __future__ import annotations

import asyncio
import logging
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from colliculus.config import ConfigError, load_config
from colliculus_app.launcher import APP_HOSTS
from colliculus_app.web import spine
from colliculus_app.web.questions import look
from colliculus_app.web.render import render
from colliculus_app.web.state import AppState, app_state

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Server:
    """The card Server: `listen` where the app listens (host:port), `everywhere` whether clients on
    other computers reach it, `restart` whether the file's host or port takes effect only at the
    next start."""

    listen: str
    everywhere: bool
    restart: bool


def server_card(state: AppState) -> Server:
    try:
        config = load_config(state.instance.config_path)
        restart = (APP_HOSTS.get(config.host), config.port) != (state.address, state.port)
    except ConfigError:  # the page says so on top
        restart = False
    return Server(
        listen=f"{state.address}:{state.port}",
        everywhere=state.address != "127.0.0.1",
        restart=restart,
    )


async def page(request: Request) -> Response:
    state = app_state(request)
    store = state.runner.store
    return render(
        request,
        "overview.html",
        nav="overview",
        day=datetime.now().astimezone().date(),
        view=await asyncio.to_thread(look, state, False),
        born=store.last_born(),
        answered=store.last_answered(),
        last=state.runner.last(),
        busy=state.worker.busy,
        said=request.query_params.get("said"),
        server=server_card(state),
        companions=spine.spine_config(state) is not None,
    )


async def run(request: Request) -> Response:
    asked = app_state(request).worker.ask()
    return RedirectResponse("/overview" if asked else "/overview?said=busy", status_code=303)


async def run_whole(request: Request) -> Response:
    # "Whole search now" on the page Settings; the overview shows how it goes.
    asked = app_state(request).worker.ask(whole=True)
    return RedirectResponse("/overview" if asked else "/overview?said=busy", status_code=303)


async def panel(request: Request) -> Response:
    # The poll of the page while a search is under way: the page anew once it is over.
    if app_state(request).worker.busy:
        return render(request, "_run.html", poll=True)
    return Response(headers={"HX-Refresh": "true"})


def _spine_config(request: Request) -> Path:
    """The spine.toml of the config; 404 without one (no card)."""
    config = spine.spine_config(app_state(request))
    if config is None:
        raise HTTPException(404)
    return config


async def companions(request: Request) -> Response:
    """The card's row of Spine (_companions.html), in one of its states (`row`): not_installed,
    starting, running, no_file (its spine.toml is gone: a start could only fail), failed (`reason`:
    what the last start wrote, "" for nothing) or not_running."""
    config = _spine_config(request)
    task = app_state(request).spine_start
    exe = spine.find_spine_app()
    reason = None
    if exe is None:
        row = "not_installed"
    elif task is not None and not task.done():
        row = "starting"
    elif not config.is_file():
        row = "no_file"
    elif await asyncio.to_thread(spine.running_url, exe, config) is not None:
        row = "running"
    elif task is not None and not task.cancelled() and task.result() is not None:
        row, reason = "failed", task.result()
    else:
        row = "not_running"
    return render(request, "_companions.html", row=row, reason=reason)


async def start_spine(request: Request) -> Response:
    """ "Start": spine.start in a thread unless a start runs already (a double click, a second tab),
    then back to the overview, whose row says "starting" until it has ended. Without spine-app or
    the spine.toml nothing starts; the row says why."""
    config = _spine_config(request)
    state = app_state(request)
    exe = spine.find_spine_app()
    idle = state.spine_start is None or state.spine_start.done()
    if exe is not None and config.is_file() and idle:
        loop = asyncio.get_running_loop()
        state.spine_start = loop.create_future()
        log_path = state.instance.logs_dir / spine.LOG_NAME
        args = (loop, state.spine_start, exe, config, log_path)
        threading.Thread(target=_run_start, args=args, name="spine-start", daemon=True).start()
    return RedirectResponse("/overview", status_code=303)


def _run_start(
    loop: asyncio.AbstractEventLoop, done: asyncio.Future, exe: Path, config: Path, log_path: Path
) -> None:
    """spine.start in a daemon thread of its own: quitting Colliculus never waits for it. Its result
    goes to `done` on the loop; a start that raises is logged and its result says what it raised. A
    loop that has closed meanwhile (Colliculus quit) gets nothing."""
    try:
        result = spine.start(exe, config, log_path)
    except Exception as exc:
        log.exception("cannot start Spine")
        result = f"{type(exc).__name__}: {exc}"
    try:
        loop.call_soon_threadsafe(_settle, done, result)
    except RuntimeError:  # the loop has closed
        pass


def _settle(done: asyncio.Future, result: str | None) -> None:
    if not done.done():
        done.set_result(result)


routes = [
    Route("/overview", page),
    Route("/overview/companions", companions),
    Route("/overview/spine/start", start_spine, methods=["POST"]),
    Route("/run", run, methods=["POST"]),
    Route("/run/whole", run_whole, methods=["POST"]),
    Route("/run", panel),
]
