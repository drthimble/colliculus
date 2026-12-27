"""The page Connect: the token of /mcp and the snippets that connect an agent with it. The page
shows them only on a click, since whoever has the token can read the questions. The snippets are
those of Thalamus' page Access."""

from __future__ import annotations

import json
import shlex
import sys

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from colliculus.interfaces.web.render import render
from colliculus.interfaces.web.state import web_state

NAME = "colliculus"


def snippets(url: str, token: str, platform: str = sys.platform) -> dict[str, list[str]]:
    """What to put where, by agent."""
    bearer = f"Bearer {token}"
    if platform == "win32":
        code = f'claude mcp add --transport http {NAME} {url} --header "Authorization: {bearer}"'
    else:
        config = {"type": "http", "url": url, "headers": {"Authorization": bearer}}
        code = (
            f"claude mcp add-json {NAME} {shlex.quote(json.dumps(config, separators=(',', ':')))}"
        )
    desktop = {
        "command": "npx",
        # -y: npx installs mcp-remote without asking; Claude Desktop has no terminal to answer, it
        # would hang.
        "args": [
            "-y",
            "mcp-remote",
            url,
            "--allow-http",
            "--header",
            "Authorization:${COLLICULUS_AUTH}",
        ],
        "env": {"COLLICULUS_AUTH": bearer},
    }
    hermes = (
        f"mcp_servers:\n  {NAME}:\n    url: {url}\n    headers:\n"
        "      Authorization: Bearer ${MCP_COLLICULUS_API_KEY}\n    enabled: true"
    )
    return {
        "claude_code": [code],
        "claude_desktop": [json.dumps({"mcpServers": {NAME: desktop}}, indent=2)],
        "hermes": [hermes, f"MCP_COLLICULUS_API_KEY={token}"],
        "other": [f"URL: {url}\nAuthorization: {bearer}"],
    }


def _page(request: Request, *, token: bool = False, renewed: bool = False) -> Response:
    state = web_state(request)
    url = f"http://127.0.0.1:{state.port}/mcp"
    return render(
        request,
        "connect.html",
        headers={"Cache-Control": "no-store"},
        nav="connect",
        token=state.mcp_token.value if token else None,
        snippets=snippets(url, state.mcp_token.value) if token else {},
        everywhere=state.address != "127.0.0.1",
        renewed=renewed,
    )


async def page(request: Request) -> Response:
    return _page(request)


async def show(request: Request) -> Response:
    return _page(request, token=True)


async def renew(request: Request) -> Response:
    web_state(request).mcp_token.renew()
    return _page(request, token=True, renewed=True)


routes = [
    Route("/connect", page),
    Route("/connect/show", show, methods=["POST"]),
    Route("/connect/renew", renew, methods=["POST"]),
]
