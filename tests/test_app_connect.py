import html
import json
import re


async def test_the_token_shows_only_on_a_click(web, page, post):
    state, client = web
    assert state.mcp_token.value not in await page("/connect")
    response = await post(client, "/connect/show")
    assert response.headers["Cache-Control"] == "no-store"
    text = html.unescape(response.text)
    assert text.count(state.mcp_token.value) == 5  # the token and four snippets
    assert "claude mcp add-json colliculus" in text and "MCP_COLLICULUS_API_KEY=" in text
    block = json.loads(re.search(r'<pre id="claude-desktop">(.*?)</pre>', text, re.DOTALL)[1])
    assert block["mcpServers"]["colliculus"]["args"][2] == "http://127.0.0.1:8750/mcp"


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
    assert "Nur Agenten auf diesem Rechner" in await page("/connect", "de")
    state.address = "0.0.0.0"
    assert "die Adresse dieses Rechners" in await page("/connect", "de")


