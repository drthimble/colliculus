import html
import os
import stat

from colliculus.config import load_config
from tests.wiki_helpers import add_wiki

FIELDS = {
    "search_every_minutes": "5", "later_days": "14", "recurring_every_weeks": "4", "recurring_months": "12", "thinking": "1", "host": "127.0.0.1",
    "port": "8750", "base_url": "", "model": "", "key": "",
}  # fmt: skip


def data(state, **changes):
    return {**FIELDS, **changes}


async def test_what_comes_from_spine_is_checked_and_shown(web, page):
    state, _ = web
    text = html.unescape(await page("/settings"))
    assert "4 chats, 4 of them with your questions" in text and "m-1" in text
    (state.instance.home.parent / "spine.toml").write_text("", encoding="utf-8")
    assert "Spine has no home wiki yet" in await page("/settings")


async def test_the_path_of_spine_is_shown_and_not_edited(web, page, post):
    state, client = web
    text = html.unescape(await page("/settings"))
    # as Spine knows it, not "own/../spine.toml"
    path = (state.instance.home.parent / "spine.toml").resolve()
    assert f"<code>{path}</code>" in text and 'name="include"' not in text
    before = load_config(state.instance.config_path).include
    await post(client, "/settings", data(state, include="/elsewhere/spine.toml"))
    await post(client, "/settings", data(state))
    assert load_config(state.instance.config_path).include == before


async def test_without_a_spine_the_page_says_how_to_name_it(web, page):
    state, _ = web
    state.instance.config_path.write_text("[server]\nport = 8750\n", encoding="utf-8")
    text = await page("/settings")
    assert "Start Colliculus with Spine" in text and "colli app --include" in text


async def test_saving_keeps_comments_and_leaves_defaults_out(web, page, post):
    state, client = web
    await page("/settings")
    path = state.instance.config_path
    path.write_text("# mine\n" + path.read_text(encoding="utf-8"), encoding="utf-8")
    response = await post(client, "/settings", data(state, later_days="7"))
    assert response.status_code == 303 and "Saved." in await page(response.headers["location"])
    text = path.read_text(encoding="utf-8")
    assert "# mine" in text and "recurring_months" not in text and "[llm]" not in text
    assert load_config(path).later_days == 7


async def test_a_wrong_number_changes_nothing_and_keeps_what_was_typed(web, page, post):
    state, client = web
    await page("/settings")
    before = state.instance.config_path.read_text(encoding="utf-8")
    for changes in (
        {"later_days": "0"},
        {"later_days": "x"},
        {"port": "99999"},
        {"host": "1.2.3.4"},
    ):
        response = await post(client, "/settings", data(state, recurring_months="7", **changes))
        assert (
            response.status_code == 422
            and "Not saved" in response.text
            and 'value="7"' in response.text
        )
    assert state.instance.config_path.read_text(encoding="utf-8") == before


async def test_address_and_port_hold_from_the_next_start(web, page, post):
    state, client = web
    await page("/settings")
    response = await post(client, "/settings", data(state, port="8751", host="0.0.0.0"))
    assert "take effect at the next start" in await page(response.headers["location"])
    config = load_config(state.instance.config_path)
    assert (config.port, config.host) == (8751, "0.0.0.0")
    response = await post(
        client, "/settings", data(state, port="8751", host="0.0.0.0", later_days="3")
    )
    assert "take effect at the next start" not in await page(response.headers["location"])


async def test_a_model_of_ones_own(web, page, post):
    state, client = web
    await page("/settings")
    own = {"base_url": "http://own.test/v1", "model": "big", "key": "s3cret"}
    await post(client, "/settings", data(state, **own))
    key = state.instance.secrets_dir / "llm.key"
    assert key.read_text(encoding="utf-8").strip() == "s3cret"
    if os.name != "nt":  # POSIX modes
        assert stat.S_IMODE(key.stat().st_mode) == 0o600
    llm = state.runner.spine().llm
    assert (llm.base_url, llm.model, llm.api_key) == ("http://own.test/v1", "big", "s3cret")
    text = await page("/settings")
    assert "s3cret" not in text and "Key set" in text
    await post(client, "/settings", data(state, **{**own, "key": ""}))
    assert state.runner.spine().llm.api_key == "s3cret"
    await post(client, "/settings", data(state, **{**own, "key": "", "key_drop": "1"}))
    assert state.runner.spine().llm.api_key is None and not key.exists()
    await post(client, "/settings", data(state))
    assert state.runner.spine().llm.model == "m-1"


async def test_thinking_can_be_turned_off(web, page, post):
    state, client = web
    await page("/settings")
    without = data(state)
    del without["thinking"]
    await post(client, "/settings", without)
    assert load_config(state.instance.config_path).thinking is False
    await post(client, "/settings", data(state))
    assert "thinking =" not in state.instance.config_path.read_text(encoding="utf-8")


async def test_a_file_in_error_says_where_and_offers_no_form(web, page):
    state, _ = web
    state.instance.config_path.write_text("later_days = 0\n", encoding="utf-8")
    text = await page("/settings")
    assert "later_days: must be a whole number from 1" in text and 'action="/settings"' not in text


async def test_a_stored_key_does_not_follow_to_another_address(web, page, post):
    state, client = web
    await page("/settings")
    await post(
        client, "/settings", data(state, base_url="http://own.test/v1", model="big", key="s3cret")
    )
    await post(client, "/settings", data(state, base_url="http://other.test/v1", model="big"))
    assert (
        state.runner.spine().llm.api_key is None
        and not (state.instance.secrets_dir / "llm.key").exists()
    )


async def test_removing_the_key_also_removes_a_variable(web, page, post):
    state, client = web
    path = state.instance.config_path
    path.write_text(
        path.read_text(encoding="utf-8")
        + '\n[llm]\nbase_url = "http://o.test"\napi_key_env = "X"\n',
        encoding="utf-8",
    )
    assert "Key set" in await page("/settings")
    await post(client, "/settings", data(state, base_url="http://o.test", key_drop="1"))
    assert "api_key_env" not in path.read_text(encoding="utf-8")


async def test_the_wikis_to_read_for_contradictions_are_ticked(web, page, post):
    state, client = web
    assert 'name="contradictions"' not in await page("/settings")  # there is only the home wiki
    folder = state.instance.home.parent
    add_wiki(folder, folder / "spine.toml", "full", "other")
    text = await page("/settings")
    assert 'value="full"' in text and 'value="other"' in text and 'value="own"' not in text
    path = state.instance.config_path
    ticked = data(state, contradictions=["full"], contradictions_shown="1")
    await post(client, "/settings", ticked)
    assert load_config(path).contradictions == ("full",)
    assert 'value="full" checked' in await page("/settings")
    await post(client, "/settings", data(state))  # a page that could not show them changes nothing
    assert load_config(path).contradictions == ("full",)
    await post(client, "/settings", data(state, contradictions=["nope"], contradictions_shown="1"))
    assert load_config(path).contradictions == ()
    assert "contradictions" not in path.read_text(encoding="utf-8")


async def test_a_wiki_whose_folder_is_missing_right_now_stays_ticked(web, page, post):
    state, client = web
    folder = state.instance.home.parent
    add_wiki(folder, folder / "spine.toml", "full", "other")
    await page("/settings")
    both = data(state, contradictions=["full", "other"], contradictions_shown="1")
    await post(client, "/settings", both)
    (folder / "other").rename(folder / "unmounted")
    assert 'value="other"' not in await page("/settings")
    await post(client, "/settings", data(state, contradictions_shown="1"))
    assert load_config(state.instance.config_path).contradictions == ("other",)


async def test_how_often_to_look_can_be_0(web, page, post):
    state, client = web
    assert 'name="search_every_minutes" min="0" value="5"' in await page("/settings")
    response = await post(client, "/settings", data(state, search_every_minutes="0"))
    assert response.status_code == 303
    assert load_config(state.instance.config_path).search_every_minutes == 0
    assert 'min="0" value="0"' in await page("/settings")


async def test_the_whole_search_starts_from_the_settings(web, page, post, monkeypatch):
    state, client = web
    text = await page("/settings")
    assert "Whole search now" in text and "Last on" not in text and 'form="whole">' in text
    asked = []
    monkeypatch.setattr(state.worker, "ask", lambda *, whole=False: asked.append(whole) or True)
    assert (await post(client, "/run/whole")).headers["location"] == "/overview"
    await post(client, "/run")
    assert asked == [True, False]
    monkeypatch.undo()
    state.runner.store.set_meta("recurring_at", "2026-12-27T16:46:16+01:00")
    assert "Last on 27 December 2026." in await page("/settings")
    await post(client, "/run/whole")  # the worker does not run by itself here: it stays asked for
    assert 'form="whole" disabled' in await page("/settings")
    assert (await post(client, "/run/whole")).headers["location"] == "/overview?said=busy"
