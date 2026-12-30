"""The session of one start: start URL, health check, quitting, language, sidebar and the frame of
every page."""

import re
from pathlib import Path

import colliculus
import colliculus_app
from colliculus_app.instance import health_proof
from colliculus_app.web.language import language_cookie, local_target
from colliculus_app.web.security import cookie_name
from colliculus_app.web.sidebar import sidebar_cookie

NONCE = "0123456789abcdef0123456789abcdef"


async def test_start_with_wrong_key_refused(web):
    state, client = web
    for query in ("?key=wrong", "", "?key=" + state.token):  # the cookie's value is no key
        r = await client.get("/start" + query)
        assert r.status_code == 403 and "does not match" in r.text, query
        assert "set-cookie" not in r.headers


async def test_start_sets_cookie_and_hides_key(web):
    state, client = web
    r = await client.get(f"/start?key={state.secret}")
    assert r.status_code == 303 and r.headers["location"] == "/overview"
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie and "Max-Age=31536000" in cookie
    assert (
        cookie.startswith(f"{cookie_name(state.instance)}={state.token};")
        and state.secret not in cookie
    )
    r = await client.get("/done")
    assert r.status_code == 200


async def test_root_leads_to_overview(web, login):
    state, client = web
    await login(client, state)
    r = await client.get("/")
    assert r.status_code == 303 and r.headers["location"] == "/overview"


async def test_health_proves_the_secret(web):
    state, client = web
    r = await client.get("/health")
    assert r.json() == {"app": "colliculus", "instance": state.instance.instance_id}
    r = await client.get(f"/health?nonce={NONCE}")
    assert r.json()["proof"] == health_proof(state.secret, NONCE)
    assert "proof" not in (await client.get("/health?nonce=xyz")).json()  # no nonce of the launcher


async def test_quit_shuts_down_after_the_page(web, login, post):
    state, client = web
    await login(client, state)
    state.shutdown.assert_not_called()
    page = (await client.get("/done")).text
    # more than this page
    assert 'title="Stops Colliculus: the pages and /mcp for every client."' in page
    r = await post(client, "/quit")
    assert r.status_code == 200 and "Colliculus has quit" in r.text
    state.shutdown.assert_called_once_with()


async def test_language_from_cookie_and_header(web, login, post):
    state, client = web
    await login(client, state)
    r = await client.get("/done", headers={"Accept-Language": "de-DE,de;q=0.9,en;q=0.8"})
    assert '<html lang="de">' in r.text and "Besprochen" in r.text
    r = await client.get("/done")
    assert '<html lang="en">' in r.text and "Discussed" in r.text
    r = await post(client, "/language", {"lang": "de", "next": "/connect"})
    assert r.status_code == 303 and r.headers["location"] == "/connect"
    cookie = r.headers["set-cookie"]
    assert (
        cookie.startswith(f"{language_cookie(state.instance)}=de;") and "SameSite=Strict" in cookie
    )
    r = await client.get("/done", headers={"Accept-Language": "en"})  # the cookie wins
    assert '<html lang="de">' in r.text and "Zugang" in r.text
    assert (await post(client, "/language", {"lang": "fr"})).status_code == 400


async def test_switch_returns_to_local_paths_only(web, login, post):
    state, client = web
    await login(client, state)
    r = await post(client, "/language", {"lang": "en", "next": "//evil.example/x"})
    assert r.headers["location"] == "/"
    assert local_target("/taste?x=y") == "/taste?x=y"
    for target in ("https://evil.example", "//evil", "/\\evil", "/\tx", "relative"):
        assert local_target(target) == "/", target


async def test_sidebar_fold(web, login, post):
    state, client = web
    await login(client, state)
    assert 'class="window"' in (await client.get("/done")).text
    r = await post(client, "/sidebar", {"folded": "1", "next": "/taste"})
    assert r.status_code == 303 and r.headers["location"] == "/taste"
    assert r.headers["set-cookie"].startswith(f"{sidebar_cookie(state.instance)}=1;")
    page = (await client.get("/taste")).text
    assert 'class="window folded"' in page and "Expand sidebar" in page
    await post(client, "/sidebar", {"folded": "0", "next": "/taste"})
    assert 'class="window"' in (await client.get("/taste")).text
    assert (await post(client, "/sidebar", {"folded": "x"})).status_code == 400


async def test_brand_and_nav(web, login):
    state, client = web
    await login(client, state)
    page = (await client.get("/connect", headers={"Accept-Language": "de"})).text
    assert "<b>Colliculus</b>" in page and "lokal" in page
    # the day icon light, the painted night logo dark (base.css scales and frames them)
    assert (
        '<picture><source srcset="/static/colliculus-logo.svg" media="(prefers-color-scheme: dark)">'
        '<img class="logo" src="/static/colliculus-day.svg" alt=""></picture>'
    ) in page
    # base.css (shared with Spine) first: app.css builds on its tokens, and a rule of the same
    # weight wins when later
    assert re.findall(r'<link rel="stylesheet" href="([^"]+)">', page) == [
        "/static/base.css",
        "/static/app.css",
    ]
    # for browsers without SVG favicons
    assert '<link rel="icon" href="/static/colliculus.ico" sizes="32x32">' in page
    # day or night itself
    assert '<link rel="icon" href="/static/colliculus-favicon.svg" type="image/svg+xml">' in page
    nav = re.search(r'<nav class="nav">(.*?)</nav>', page, re.DOTALL).group(1)
    assert re.findall(r'href="([^"]+)"', nav) == [
        "/overview",
        "/questions",
        "/done",
        "/taste",
        "/connect",
        "/settings",
        "/spine",
    ]
    assert re.findall(r'class="on" aria-current="page" href="([^"]+)"', nav) == ["/connect"]
    assert "Beenden" in page and 'name="next" value="/connect"' in page


async def test_the_sidebar_names_the_release(web, page, monkeypatch):
    monkeypatch.setattr(colliculus, "__version__", "0.1.0")
    assert '<small title="Release 0.1.0 of Colliculus.">0.1.0</small>' in await page("/done")
    monkeypatch.setattr(colliculus, "__version__", "")  # not installed: no number to explain
    assert (await page("/done")).split("</div>")[2].count("<small") <= 1


async def test_each_page_has_its_head(web, page):
    for path, title in (
        ("/questions", "Questions"),
        ("/done", "Discussed"),
        ("/taste", "What you like"),
        ("/connect", "Access"),
        ("/settings", "Settings"),
    ):
        text = await page(path)
        assert f"<h2>{title}</h2>" in text and f"<title>{title} · Colliculus</title>" in text


def test_every_colour_is_a_token():
    web = Path(colliculus_app.__file__).parent / "web"
    files = [web / "static" / "base.css", web / "static" / "app.css", web / "static" / "app.js",
             *sorted((web / "templates").glob("*.html"))]
    # Dark mode overrides base.css's tokens; a colour named anywhere else would stay light. So a
    # colour (hex, rgb(), hsl(), white, black) is only allowed inside a :root{…} block, the
    # tokens; currentColor and transparent are no colours of their own. A hex needs a value's
    # place: an anchor (href="#add") or an entity (&#160;) is none.
    colour = re.compile(r"(?<![&\w\"'/])#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})\b"
                        r"|\brgba?\(|\bhsla?\(|:\s*(?:white|black)\b(?!-)")
    roots = re.compile(r":root\{[^}]*\}")
    found = {
        path.name: colour.findall(roots.sub("", path.read_text(encoding="utf-8"))) for path in files
    }
    assert {name: hits for name, hits in found.items() if hits} == {}
    assert colour.findall("a{color:white}") and not colour.findall('<a href="#add">&#160;')

    # base.css names the tokens for light and for dark; bye.html, which loads no stylesheet, copies
    # the few it needs, with the same values.
    def tokens(text):
        light, dark = re.findall(r":root\{([^}]*)\}", text)
        return [dict(re.findall(r"(--[\w-]+):([^;]+)", block)) for block in (light, dark)]

    base, bye = (
        (web / name).read_text(encoding="utf-8")
        for name in ("static/base.css", "templates/bye.html")
    )
    for text in (base, bye):
        assert "color-scheme:light dark" in text and "@media (prefers-color-scheme:dark){" in text
    # Every page (bye.html too) tells the browser before the stylesheet comes, so it does not
    # flash light.
    head = (web / "templates" / "base.html").read_text(encoding="utf-8")
    assert '<meta name="color-scheme" content="light dark">' in head
    for base_mode, bye_mode in zip(tokens(base), tokens(bye)):
        assert bye_mode and {name: base_mode.get(name) for name in bye_mode} == bye_mode
