"""The pages of `colli app`: Starlette routes and Jinja templates behind the guard of a web app on
127.0.0.1, in the look and structure of Spine's and Thalamus' apps. Each page has a module with its
`routes`. security, session, language, sidebar and companion are the same files as Thalamus'
(src/thalamus/interfaces/web/), names holds what is Colliculus' own in them; overview, spine and render
are copies with changes."""

from __future__ import annotations

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.routing import Mount
from starlette.staticfiles import StaticFiles

from colliculus_app.web import (
    companion,
    connect,
    done,
    language,
    overview,
    questions,
    session,
    settings,
    sidebar,
    spine,
    taste,
)
from colliculus_app.web.security import WebGuard
from colliculus_app.web.state import AppState

PAGE_MODULES = (
    session, language, sidebar, overview, questions, done, taste, connect, settings, spine, companion
)  # fmt: skip


def create_app(state: AppState, mcp_app: Starlette | None = None) -> Starlette:
    """The app of the pages on `state`, behind WebGuard; with `mcp_app` (FastMCP's
    http_app(path="/mcp")) mounted last, so /mcp reaches it, and its lifespan as the app's. The app
    logs no request URL: the start URL carries the secret."""
    routes = [route for module in PAGE_MODULES for route in module.routes]
    routes.append(
        Mount(
            "/static",
            StaticFiles(packages=[("colliculus_app.web", "static")]),
            name="static",
        )
    )
    if mcp_app is not None:
        routes.append(Mount("/", app=mcp_app))
    app = Starlette(
        routes=routes,
        middleware=[Middleware(WebGuard, state=state)],
        lifespan=mcp_app.lifespan if mcp_app is not None else None,
    )
    app.state.web = state
    return app
