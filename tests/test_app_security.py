"""The guard of the pages: host, origin and cookie; /mcp untouched."""

import httpx2
import pytest
from starlette.routing import Route

from colliculus_app.web import create_app
from colliculus_app.web.security import NO_FRAMING, allowed_hosts, cookie_name, matches

OWN = "http://127.0.0.1:8750"  # the app's origin (conftest.OWN)


async def test_helpers(web):
    state, _ = web
    assert cookie_name(state.instance) == f"colliculus_{state.instance.instance_id}"
    assert allowed_hosts(8750) == {"127.0.0.1:8750", "localhost:8750"}
    assert matches("abc", "abc") and not matches("abd", "abc") and not matches(None, "abc")
    assert not matches("äbc", "abc")  # not ASCII: refused, not an error


@pytest.mark.parametrize("address", ["192.168.1.7", "172.17.0.1", "not-an-address"])
async def test_a_request_from_another_computer_refused(web, login, address):
    """With `host = "0.0.0.0"` another computer reaches the port and may send any Host; /mcp is for it."""
    state, client = web
    await login(client, state)
    elsewhere = httpx2.ASGITransport(app=client._transport.app, client=(address, 5000))
    async with httpx2.AsyncClient(transport=elsewhere, base_url=OWN, cookies=client.cookies) as other:
        for path in ("/", "/questions", "/health", "/start", "/static/base.css"):
            r = await other.get(path)
            assert r.status_code == 403 and "from another computer" in r.text, path
        assert (await other.post("/mcp", json={})).status_code == 401  # only the token is missing


async def test_foreign_host_refused(web, login):
    state, client = web
    await login(client, state)
    r = await client.get("/questions", headers={"Host": "evil.example:8750"})
    assert r.status_code == 403 and r.headers["X-Frame-Options"] == "DENY"
    assert "another host name" in r.text
    # another port is another app
    r = await client.get("/questions", headers={"Host": "127.0.0.1:8751"})
    assert r.status_code == 403


async def test_post_from_foreign_origin_refused(web, login):
    state, client = web
    await login(client, state)
    data = {"lang": "de", "next": "/questions"}
    r = await client.post("/language", data=data, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403 and "did not come from a page of the app" in r.text
    # an opaque origin, such as a sandboxed frame or a local file
    r = await client.post("/language", data=data, headers={"Origin": "null", "Referer": OWN + "/questions"})
    assert r.status_code == 403
    # neither Origin nor Referer
    assert (await client.post("/language", data=data)).status_code == 403
    r = await client.post(
        "/language", data=data, headers={"Referer": "http://evil.example/questions"}
    )
    assert r.status_code == 403
    r = await client.post("/language", data=data, headers={"Referer": OWN + "/questions"})
    assert r.status_code == 303
    r = await client.post("/language", data=data, headers={"Origin": OWN})
    assert r.status_code == 303


async def test_without_cookie_locked(web):
    _, client = web
    r = await client.get("/questions")
    assert (
        r.status_code == 401
        and "Please open Colliculus" in r.text
        and "HX-Refresh" not in r.headers
    )
    assert r.headers["X-Frame-Options"] == "DENY"
    r = await client.get("/questions", headers={"HX-Request": "true"})
    assert r.status_code == 401 and r.headers["HX-Refresh"] == "true"
    r = await client.post("/quit", headers={"Origin": OWN})
    assert r.status_code == 401


async def test_wrong_cookie_locked(web):
    state, client = web
    # the secret is not the cookie's value
    client.cookies.set(cookie_name(state.instance), state.secret)
    assert (await client.get("/questions")).status_code == 401


async def test_open_paths_without_cookie(web):
    _, client = web
    assert (await client.get("/health")).status_code == 200
    for name in ("base.css", "app.css"):
        r = await client.get(f"/static/{name}")
        assert r.status_code == 200 and r.headers["X-Frame-Options"] == "DENY"
        assert r.headers["content-type"].startswith("text/css") and r.text.strip()
    for name in ("colliculus-logo.svg", "colliculus-day.svg", "colliculus-favicon.svg"):
        assert (await client.get(f"/static/{name}")).status_code == 200
    ico = await client.get("/static/colliculus.ico")
    # an icon file (ICONDIR)
    assert ico.status_code == 200 and ico.content[:4] == b"\x00\x00\x01\x00"


async def test_every_answer_forbids_framing(web, login):
    state, client = web
    await login(client, state)
    for path in ("/questions", "/done", "/connect", "/health", "/"):
        r = await client.get(path)
        assert all(r.headers[name] == value for name, value in NO_FRAMING.items()), path


async def test_mcp_not_guarded(web):
    _, client = web
    # foreign host, no cookie, no Origin
    r = await client.post("/mcp", json={}, headers={"Host": "evil.example"})
    assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Bearer")
    assert "X-Frame-Options" not in r.headers
    # below /mcp: FastMCP's answer too
    r = await client.get("/mcp/other", headers={"Host": "evil.example"})
    assert r.status_code == 404 and "X-Frame-Options" not in r.headers


async def test_other_scopes_refused(web):
    state, _ = web
    app = create_app(state)
    sent = []

    async def receive():
        return {"type": "websocket.connect"}

    async def send(message):
        sent.append(message)

    await app(
        {"type": "websocket", "path": "/questions", "headers": [], "query_string": b""},
        receive,
        send,
    )
    assert sent == [{"type": "websocket.close", "code": 1008}]


async def test_lifespan_passes(web):
    state, _ = web
    app = create_app(state)
    events = iter([{"type": "lifespan.startup"}, {"type": "lifespan.shutdown"}])
    sent = []

    async def receive():
        return next(events)

    async def send(message):
        sent.append(message["type"])

    await app({"type": "lifespan", "state": {}}, receive, send)
    assert sent == ["lifespan.startup.complete", "lifespan.shutdown.complete"]


async def test_server_error_forbids_framing(web):
    state, _ = web
    app = create_app(state)

    async def boom(request):
        raise RuntimeError("boom")

    app.router.routes.append(Route("/boom", boom))
    transport = httpx2.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx2.AsyncClient(transport=transport, base_url=OWN) as client:
        client.cookies.set(cookie_name(state.instance), state.token)
        r = await client.get("/boom")
    assert r.status_code == 500 and "boom" not in r.text
    assert all(r.headers[name] == value for name, value in NO_FRAMING.items())
