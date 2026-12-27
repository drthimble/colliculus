"""The overview, the start page: its tiles, the search, the card Server and Spine's row."""

import html
import json
import re
import threading
from datetime import datetime, timedelta
from pathlib import Path

from colliculus_app.web import spine
from tests.test_app_spine import forget_spine

EARLIER = "2026-05-10T10:00:00+02:00"
SPINE_APP = Path("/bin/spine-app")


def tile(text, name):
    """The words of the tile `name`, without its markup."""
    found = re.search(
        rf'<div class="stat" data-tile="{name}">(.*?)\n  </div>', text, re.DOTALL
    ).group(1)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", found)).split())


def add(state, text, *, now=EARLIER, chats=1):
    return state.runner.store.add(text, "drilling", state.runner.wiki().chats[:chats], now=now)


def last_run(state, at, **report):
    counts = {"new": 0, "again": 0, "answers": 0, "chats": 0, "tokens_in": 1, "tokens_out": 1}
    state.runner.store.set_meta(
        "last_run", json.dumps({"at": at, "report": {**counts, "errors": [], **report}})
    )


async def test_an_empty_start(web, page):
    text = await page("/overview", "de")
    assert "<h2>Übersicht</h2>" in text and "<title>Colliculus</title>" in text
    assert tile(text, "next") == "Nächste Frage Gerade keine offene Frage."
    assert tile(text, "born") == "Neue Fragen noch keine"
    assert tile(text, "answered") == "Zuletzt beantwortet noch keine"


async def test_the_question_that_comes_first(web, page):
    state, _ = web
    add(state, "Once <b>?")
    often = add(state, "Often?", chats=4)
    text = await page("/overview")
    assert tile(text, "next") == "Next question Often?"
    assert f'href="/questions#{often}"' in text
    state.runner.store.delete(often, EARLIER)
    assert tile(await page("/overview"), "next") == "Next question Once <b>?"


async def test_when_questions_last_came_up_and_when_one_was_answered(web, page):
    state, _ = web
    now = datetime.now().astimezone()
    answered = add(state, "First?")
    add(state, "Second?", now=now.isoformat())
    add(state, "Third?", now=now.isoformat())
    text = await page("/overview")
    assert tile(text, "born") == f"New questions today, {now:%H:%M} 2 questions"
    assert tile(text, "answered") == "Last answered none yet"
    state.runner.store.answer(answered, "It is fine.", "2026-06-01T09:00:00+02:00")
    text = await page("/overview", "de")
    # the day alone, without "five weeks ago" and without a colour: it is no reminder
    assert tile(text, "answered") == "Zuletzt beantwortet 1. Juni 2026" and 'href="/done"' in text


async def test_the_last_search_also_when_it_found_nothing_or_failed(web, page):
    state, _ = web
    add(state, "First?")
    last_run(state, "2026-06-01T09:00:00+02:00", chats=7)
    assert tile(await page("/overview"), "born") == (
        "New questions 10 May 2026 1 question Last search: 1 June 2026, finished, no errors"
    )
    gone = "the language model cannot be reached"
    last_run(state, "2026-06-02T09:00:00+02:00", errors=[gone, gone])
    text = await page("/overview")
    assert tile(text, "born").endswith(f"2 June 2026, finished, with errors {gone}")
    assert f'<div class="s err">{gone}</div>' in text


async def test_no_number_of_open_questions(web, page):
    state, _ = web
    today = datetime.now().astimezone()
    for n in range(37):
        add(state, "Which one?", now=(today - timedelta(days=n + 1)).isoformat())
    text = re.sub(r"<[^>]+>", " ", await page("/overview"))
    assert "37" not in text and "36" not in text


async def test_search_now(web, page, post):
    state, client = web
    text = await page("/overview")
    assert "Search now" in text and 'action="/run"' in text
    assert (await post(client, "/run")).headers["location"] == "/overview"
    assert state.worker.busy
    text = await page("/overview")
    assert "The first search reads all your chats" in text and 'hx-get="/run"' in text
    assert 'action="/run"' not in text
    assert 'hx-get="/run"' in await page("/questions")  # an empty list says why there, too
    assert (await post(client, "/run")).headers["location"] == "/overview?said=busy"
    assert "already in progress" in await page("/overview?said=busy")


async def test_the_panel_loads_the_page_anew_once_the_search_is_over(web, page):
    state, client = web
    await page("/overview")
    state.worker.ask()
    waiting = await client.get("/run")
    assert waiting.status_code == 200 and "HX-Refresh" not in waiting.headers
    state.worker._wanted = False
    assert (await client.get("/run")).headers["HX-Refresh"] == "true"


async def test_what_spine_lacks_is_said_and_nothing_can_be_searched(web, page):
    state, _ = web
    (state.instance.home.parent / "spine.toml").write_text("", encoding="utf-8")
    text = await page("/overview", "de")
    assert "Spine hat noch kein Home-Wiki." in text and 'action="/run"' not in text
    state.instance.config_path.write_text("later_days = 0", encoding="utf-8")
    assert "lässt sich nicht verwenden" in await page("/overview", "de")


async def test_the_server_card(web, page):
    state, _ = web
    text = await page("/overview")
    assert "<code>127.0.0.1:8750</code>" in text and "Only this computer reaches it." in text
    assert "restart needed" not in text
    path = state.instance.config_path
    path.write_text(
        path.read_text(encoding="utf-8") + 'host = "0.0.0.0"\n', encoding="utf-8"
    )
    assert "restart needed" in await page("/overview")
    state.address = "0.0.0.0"
    text = await page("/overview")
    assert "restart needed" not in text and "Clients on other computers reach it too." in text


# --- the card Companion apps ---


def spine_is(monkeypatch, *, installed=True, running=False):
    monkeypatch.setattr(spine, "find_spine_app", lambda: SPINE_APP if installed else None)
    url = "http://127.0.0.1:47117/start?key=k"
    monkeypatch.setattr(spine, "running_url", lambda exe, config: url if running else None)


def row(text):
    found = re.search(r'data-companion="spine" data-state="([a-z_]+)"(.*)', text, re.DOTALL)
    return found.group(1), found.group(2)


async def test_the_card_loads_its_row_by_itself(web, page, monkeypatch):
    asked = []
    monkeypatch.setattr(spine, "find_spine_app", lambda: SPINE_APP)
    monkeypatch.setattr(spine, "running_url", lambda *args: asked.append(args))
    text = await page("/overview")
    assert 'hx-get="/overview/companions" hx-trigger="load" hx-swap="outerHTML"' in text
    assert not asked  # the page does not wait for `spine-app --url`


async def test_no_card_without_a_spine_toml(web, page, post):
    state, client = web
    await page("/overview")
    forget_spine(state)
    assert 'data-card="companions"' not in await page("/overview")
    assert (await client.get("/overview/companions")).status_code == 404
    assert (await post(client, "/overview/spine/start")).status_code == 404


async def test_the_row_in_each_state(web, page, monkeypatch):
    state, _ = web
    spine_is(monkeypatch, installed=False)
    name, rest = row(await page("/overview/companions"))
    assert name == "not_installed" and "<button" not in rest and "<a " not in rest
    spine_is(monkeypatch, running=True)
    name, rest = row(await page("/overview/companions", "de"))
    assert name == "running" and "Spine läuft." in rest and "key=k" not in rest
    assert 'href="/spine" target="_blank" rel="noreferrer">Öffnen ↗</a>' in rest
    assert "<button" not in rest  # no "Stop": Spine is the base
    spine_is(monkeypatch)
    name, rest = row(await page("/overview/companions", "de"))
    assert name == "not_running" and 'action="/overview/spine/start"' in rest
    # Its spine.toml is gone: a start could only fail, so none is offered.
    (state.instance.home.parent / "spine.toml").unlink()
    name, rest = row(await page("/overview/companions"))
    assert name == "no_file" and "<button" not in rest


async def test_start_runs_once_and_the_row_says_so(web, page, post, monkeypatch):
    state, client = web
    await page("/overview")
    spine_is(monkeypatch)
    calls, release = [], threading.Event()

    def start(*args):
        calls.append(args)
        release.wait(10)

    monkeypatch.setattr(spine, "start", start)
    for _ in range(2):  # a double click
        response = await post(client, "/overview/spine/start")
        assert response.status_code == 303 and response.headers["location"] == "/overview"
    text = await page("/overview/companions")
    assert row(text)[0] == "starting"
    assert 'hx-get="/overview/companions" hx-trigger="every 1s" hx-swap="outerHTML"' in text
    release.set()
    assert await state.spine_start is None
    config = (state.instance.home.parent / "spine.toml").resolve()
    assert calls == [(SPINE_APP, config, state.instance.logs_dir / "spine.log")]
    spine_is(monkeypatch, running=True)
    assert row(await page("/overview/companions"))[0] == "running"


async def test_a_failed_start_shows_what_it_wrote(web, page, post, monkeypatch):
    state, client = web
    await page("/overview")
    spine_is(monkeypatch)
    monkeypatch.setattr(spine, "start", lambda *args: "boom <b>")
    await post(client, "/overview/spine/start")
    await state.spine_start
    name, rest = row(await page("/overview/companions"))
    assert name == "failed" and "boom &lt;b&gt;" in rest and ">Start</button>" in rest

    def raises(*args):
        raise RuntimeError("no such thing")

    monkeypatch.setattr(spine, "start", raises)
    await post(client, "/overview/spine/start")
    await state.spine_start
    assert "RuntimeError: no such thing" in row(await page("/overview/companions"))[1]


async def test_start_without_spine_or_its_file_starts_nothing(web, page, post, monkeypatch):
    state, client = web
    await page("/overview")
    monkeypatch.setattr(spine, "start", lambda *args: "started")
    spine_is(monkeypatch, installed=False)
    await post(client, "/overview/spine/start")
    spine_is(monkeypatch)
    (state.instance.home.parent / "spine.toml").unlink()
    await post(client, "/overview/spine/start")
    assert state.spine_start is None
