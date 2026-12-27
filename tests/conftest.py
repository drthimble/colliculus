"""Fixtures for the tests of several modules: `store` is an empty one, `web` is (state, client) of
an app on a small wiki in tmp_path; the worker does not run by itself. `await login(client, state)`
opens the start URL, `await post(client, path, data)` sends a form as the app's own pages do (with
Origin). A page that renders a key without a text fails its test."""

from unittest.mock import Mock

import httpx2
import pytest

from colliculus.app.instance import open_instance
from colliculus.app.token import McpToken
from colliculus.core.config import load_config
from colliculus.core.runner import Runner
from colliculus.core.store import Store
from colliculus.core.worker import Worker
from colliculus.interfaces.mcp import build_server
from colliculus.interfaces.web import build_app, render
from colliculus.interfaces.web.state import WebState
from tests.fakes import FakeModel
from tests.wiki_helpers import write_chat

PORT = 8750
OWN = f"http://127.0.0.1:{PORT}"
SECRET = "test-secret"
SPINE = '[sinks.own]\nprovider = "wiki"\nrepo = "home"\n[enrich]\nbase_url = "http://llm.test"\nmodel = "m-1"\n'


@pytest.fixture(autouse=True)
def strict_texts(monkeypatch):
    monkeypatch.setattr(render, "STRICT", True)


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / "colliculus.db")
    yield store
    store.close()


@pytest.fixture
async def web(tmp_path):
    (tmp_path / "spine.toml").write_text(SPINE, encoding="utf-8")
    for n in range(1, 5):
        write_chat(
            tmp_path / "home",
            f"s:{n}",
            date=f"2026-0{n}-01",
            title=f"Chat {n}",
            asked=["Is drill X better?"],
        )
    folder = tmp_path / "own"
    folder.mkdir()
    (folder / "colliculus.toml").write_text(
        'include = "../spine.toml"\n[server]\nport = 8750\n', encoding="utf-8"
    )
    instance = open_instance(str(folder / "colliculus.toml"))
    store = Store(instance.db_path)
    runner = Runner(
        lambda: load_config(instance.config_path), store, instance.home, lambda llm: FakeModel()
    )
    state = WebState(
        instance=instance,
        secret=SECRET,
        token="cookie-of-this-start",
        port=PORT,
        runner=runner,
        worker=Worker(runner),
        mcp_token=McpToken(instance),
        shutdown=Mock(),
    )
    mcp_app = build_server(runner, state.mcp_token.matches).http_app(path="/mcp")
    app = build_app(state, mcp_app)
    async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url=OWN) as client:
        yield state, client
    store.close()


@pytest.fixture
async def page(web):
    """`await page(path, lang="en")`: the text of a page, logged in."""
    state, client = web
    await _login(client, state)

    async def get(path, lang="en"):
        response = await client.get(path, headers={"Accept-Language": lang})
        assert response.status_code == 200, path
        return response.text

    return get


async def _login(client, state):
    response = await client.get(f"/start?key={state.secret}")
    assert response.status_code == 303
    return response


async def _post(client, path, data=None, **kwargs):
    headers = {"Origin": OWN, **kwargs.pop("headers", {})}
    return await client.post(path, data=data or {}, headers=headers, **kwargs)


@pytest.fixture
def login():
    return _login


@pytest.fixture
def post():
    return _post
