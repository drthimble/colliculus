import html
import json
import re
import sys

from colliculus_app.web.connect import snippets


async def test_the_token_shows_only_on_a_click(web, page, post):
    state, client = web
    assert state.mcp_token.value not in await page("/connect")
    response = await post(client, "/connect/show")
    assert response.headers["Cache-Control"] == "no-store"
    text = html.unescape(response.text)
    assert text.count(state.mcp_token.value) == 4  # the token and every snippet but Hermes'
    add = "add --transport http" if sys.platform == "win32" else "add-json"
    assert f"claude mcp {add} colliculus" in text and "hermes mcp add colliculus" in text
    block = json.loads(re.search(r'<pre id="claude-desktop">(.*?)</pre>', text, re.DOTALL)[1])
    assert block["mcpServers"]["colliculus"]["args"][2] == "http://127.0.0.1:8750/mcp"


def test_the_notes_fit_the_system():
    def notes(platform):
        found = snippets("http://127.0.0.1:8750/mcp", "t", platform)
        return found["claude_code"][0].label, found["claude_desktop"][0].notes[0]

    assert notes("darwin") == ("connect.snippet.command", "connect.notes.desktop_path_macos")
    assert notes("win32") == ("connect.snippet.powershell", "connect.notes.desktop_path_windows")
    assert notes("linux") == ("connect.snippet.command", "connect.notes.desktop_path_other")


async def test_a_new_token_locks_the_old_one_out_at_once(web, page, post):
    state, client = web
    await page("/connect")
    old = state.mcp_token.value

    async def status(token):
        return (
            await client.post("/mcp", json={}, headers={"Authorization": f"Bearer {token}"})
        ).status_code

    assert state.mcp_token.matches(old)
    response = await post(client, "/connect/renew")
    assert "The old one no longer works" in response.text and state.mcp_token.value in response.text
    assert await status(old) == 401  # a real client gets in: tests/test_app_launcher.py


async def test_what_the_address_reaches_is_said(web, page):
    state, _ = web
    assert "Nur Clients auf diesem Rechner" in await page("/connect", "de")
    state.address = "0.0.0.0"
    assert "die Adresse dieses Rechners" in await page("/connect", "de")


def test_hermes_gets_one_command_without_the_token():
    (shown,) = snippets("http://127.0.0.1:8720/mcp", "tok", "darwin")["hermes"]
    assert shown.text == "hermes mcp add colliculus --url http://127.0.0.1:8720/mcp"
    assert shown.notes == (
        "connect.notes.hermes_app",
        "connect.notes.hermes_terminal",
        "connect.notes.hermes_address",
    )
