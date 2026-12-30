import html
import re
from datetime import date, timedelta

import pytest

from colliculus.contradictions import sync
from colliculus.taste import read_taste
from tests.wiki_helpers import add_wiki, ask_about_shed, write_conflicts

NOW = "2026-05-10T10:00:00+02:00"


def add(state, text, *numbers, about="drilling"):
    chats = [chat for chat in state.runner.chats() if int(chat.chat_id[2:]) in numbers]
    return state.runner.store.add(text, about, chats, now=NOW)


def shown(page):
    return [
        html.unescape(text)
        for text in re.findall(r'data-question="[^"]+">\s*(?:<summary>)?<h[34]>([^<]*)</h', page)
    ]


async def test_the_questions_in_their_order_with_how_often_and_what_came_out(web, page):
    state, _ = web
    add(state, "Once?", 4)
    often = add(state, "Often?", 1, 2, 3, 4)
    state.runner.store.repeat(often, 30)
    state.runner.store.answer(often, "The old one is fine.", NOW, followups=("Which bits?",))
    state.runner.store.later(often, "2026-01-01")  # it has come back
    text = await page("/questions", "de")
    assert shown(text) == ["Often?", "Which bits?", "Once?"]
    assert (
        "an 4 Tagen gefragt, zuletzt am 1. April 2026" in text
        and "einmal gefragt, am 1. April 2026" in text
    )
    assert "Zuletzt herausgekommen, am 10. Mai 2026: The old one is fine." in text
    assert "Folgt aus: Often?" in text
    assert "Chat 1" in text and "1. Januar 2026" in text


async def test_only_the_first_ten_and_the_rest_without_a_number(web, page):
    state, _ = web
    for n in range(13):
        add(state, f"Question {n}?", 1)
    text = await page("/questions")
    assert (
        len(shown(text)) == 10
        and "Show all" in text
        and "13" not in re.sub(r"<[^>]*>|Question 1\d\?", "", text)
    )
    assert len(shown(await page("/questions?all=1"))) == 13


async def test_a_sentence_for_the_agent_instead_of_a_field_for_an_answer(web, page):
    state, _ = web
    id = add(state, "Once?", 1)
    text = await page("/questions", "de")
    assert f"Lass uns über die Frage {id} aus Colliculus sprechen." in text
    assert f'data-copy="talk-{id}"' in text and "<textarea" not in text


@pytest.mark.parametrize("mark", ["later", "delete", "never"])
async def test_putting_a_question_off_or_away(web, page, post, mark):
    state, client = web
    id = add(state, "Once?", 1)
    response = await post(client, f"/questions/{id}", {"state": mark})
    assert response.status_code == 303 and response.headers["location"] == f"/questions?said={mark}"
    assert shown(await page(response.headers["location"])) == []
    question = state.runner.store.get(id)
    if mark == "later":
        assert question.hidden_until == (date.today() + timedelta(days=14)).isoformat()
    else:
        assert question is None
    assert read_taste(state.runner.taste).never == (("Once?",) if mark == "never" else ())
    assert [r[1] for r in state.runner.store.reactions()] == [mark]


async def test_a_question_put_off_can_be_offered_again(web, page, post):
    state, client = web
    id = add(state, "Once?", 1)
    await post(client, f"/questions/{id}", {"state": "later"})
    assert "Offer again" in await page("/questions")
    await post(client, f"/questions/{id}/show")
    assert shown(await page("/questions")) == ["Once?"]


async def test_a_question_that_is_gone_and_a_state_that_is_none(web, page, post):
    state, client = web
    id = add(state, "Once?", 1)
    state.runner.store.delete(id, NOW)
    response = await post(client, f"/questions/{id}", {"state": "later"})
    assert response.headers["location"] == "/questions?said=gone"
    assert "gone already" in await page("/questions?said=gone")
    assert (await post(client, f"/questions/{id}", {"state": "x"})).status_code == 400
    assert "nonsense" not in await page("/questions?said=nonsense")


async def test_text_is_never_markup(web, page, post):
    state, _ = web
    evil = "<script>alert(1)</script>"
    id = add(state, evil, 1, about=evil)
    state.runner.store.answer(id, evil, NOW, followups=(evil + "?",))
    for path in ("/questions", "/done"):
        assert "<script>alert" not in await page(path)


async def test_an_empty_list(web, page):
    text = await page("/questions", "de")
    assert "Gerade keine offene Frage." in text


async def test_what_spine_lacks_is_said_with_a_way_to_mend_it(web, page):
    state, _ = web
    (state.instance.home.parent / "spine.toml").write_text("", encoding="utf-8")
    text = await page("/questions", "de")
    assert "Spine hat noch kein Home-Wiki." in text and 'href="/settings"' in text
    state.instance.config_path.write_text("later_days = 0", encoding="utf-8")
    assert "colliculus.toml lässt sich nicht verwenden" in await page("/questions", "de")


async def test_chats_without_the_section_are_said(web, page):
    state, _ = web
    for file in (state.instance.home.parent / "home").glob("chats/*/*.md"):
        file.write_text(
            file.read_text(encoding="utf-8").replace("## Fragen des Nutzers", "## X"),
            encoding="utf-8",
        )
    assert "summarize your chats once more" in await page("/questions")


async def test_the_search_is_on_the_overview(web, page):
    text = await page("/questions")
    assert 'action="/run"' not in text and "Search now" not in text


async def test_settled_questions_with_what_came_out_and_what_followed(web, page, post):
    state, client = web
    assert "Nothing discussed yet." in await page("/done")
    id = add(state, "Which heater?", 1)
    state.runner.store.answer(id, "Only for lemons.", NOW, followups=("Frost-free?",))
    text = await page("/done")
    assert shown(text) == ["Which heater?"]
    assert "Only for lemons." in text and "10 May 2026" in text and "Frost-free?" in text
    assert (await post(client, f"/done/{id}/delete")).headers["location"] == "/done"
    assert state.runner.store.get(id) is None and state.runner.store.reactions() == []
    assert shown(await page("/questions")) == ["Frost-free?"]


async def test_an_answer_that_waits_for_the_run_stands_under_settled(web, page):
    state, _ = web
    id = add(state, "Which heater?", 1)
    state.runner.store.answer(id, "Only for lemons.", NOW)
    assert shown(await page("/questions")) == [] and shown(await page("/done")) == ["Which heater?"]


async def test_an_empty_wiki_and_an_unreadable_file_are_named(web, page):
    state, _ = web
    files = sorted((state.instance.home.parent / "home").glob("chats/*/*.md"))
    files[0].write_text("broken", encoding="utf-8")
    for path in ("/questions", "/settings"):
        text = await page(path)
        assert "chats/2026/s-1.md" in text and "1 file" in text
    for file in files:
        file.unlink()
    for path in ("/questions", "/settings"):
        assert "no chats yet" in await page(path)


async def test_each_wiki_has_its_list(web, page, post):
    state, client = web
    folder = state.instance.home.parent
    add(state, "Once?", 1)
    add_wiki(folder, folder / "spine.toml", "full")
    id = ask_about_shed(state.runner.store, "full", folder / "full", NOW)
    text = await page("/questions")
    assert shown(text) == ["Once?"] and 'class="tabs"' not in text
    path = state.instance.config_path
    path.write_text('contradictions = ["full"]\n' + path.read_text(encoding="utf-8"), encoding="utf-8")
    text = await page("/questions")
    assert shown(text) == ["Once?"] and 'href="/questions?wiki=full"' in text
    text = html.unescape(await page("/questions?wiki=full"))
    assert shown(text) == ["Heat the shed or not?"] and "It stays at 15 degrees." in text
    assert "1 January 2026" in text and "Search" not in text
    assert shown(await page("/questions?wiki=gone")) == ["Once?"]
    response = await post(client, f"/questions/{id}", {"state": "later"})
    assert response.headers["location"] == "/questions?wiki=full&said=later"
    text = await page("/questions?wiki=full")
    assert shown(text) == [] and "Put off" in text
    response = await post(client, f"/questions/{id}/show")
    assert response.headers["location"] == "/questions?wiki=full"


@pytest.mark.parametrize("mark", ["delete", "never"])
async def test_putting_a_contradiction_away_says_that_it_leaves_the_wiki_too(web, page, post, mark):
    state, client = web
    folder, path = state.instance.home.parent, state.instance.config_path
    add(state, "Once?", 1)
    add_wiki(folder, folder / "spine.toml", "full")
    path.write_text('contradictions = ["full"]\n' + path.read_text(encoding="utf-8"), encoding="utf-8")
    id = ask_about_shed(state.runner.store, "full", folder / "full", NOW)
    assert "aus dem Wiki" not in await page("/questions", "de")
    assert (await page("/questions?wiki=full", "de")).count("aus dem Wiki") == 2
    response = await post(client, f"/questions/{id}", {"state": mark})
    assert response.headers["location"] == f"/questions?wiki=full&said={mark}_wiki"
    assert "aus dem Wiki" in await page(response.headers["location"], "de")


async def test_deleting_a_settled_contradiction_says_so_only_while_it_stands(web, page):
    state, _ = web
    folder = state.instance.home.parent
    add_wiki(folder, folder / "spine.toml", "full")
    id = ask_about_shed(state.runner.store, "full", folder / "full", NOW)
    state.runner.store.answer(id, "Off.", NOW)
    assert "aus dem Wiki" in await page("/done", "de")
    write_conflicts(folder / "full", "diy/shed")
    for now in (NOW, "2026-05-12T10:00:00+02:00"):
        sync(state.runner.store, "full", folder / "full", now)
    assert shown(await page("/done")) == ["Heat the shed or not?"]
    assert "aus dem Wiki" not in await page("/done", "de")


async def test_a_question_of_ones_own_is_entered_word_for_word(web, page, post):
    state, client = web
    text = "Better <drill> by now?"
    response = await post(client, "/questions", {"question": text, "days": "90"})
    assert response.status_code == 303
    listed = await page(response.headers["location"], "de")
    assert shown(listed) == [text] and "Eingetragen." in listed and "↻ alle 90 Tage" in listed
    assert "von dir eingetragen" in listed
    (question,) = state.runner.store.questions()
    assert (question.text, question.every, question.own) == (text, 90, True)
    again = await post(client, "/questions", {"question": text, "days": "0"})
    assert again.headers["location"] == "/questions?said=known"
    assert len(state.runner.store.questions()) == 1


async def test_a_repeated_question_has_no_way_to_delete_it(web, page, post):
    state, client = web
    id = add(state, "Once?", 1)
    assert 'value="never"' in await page("/questions")
    response = await post(client, f"/questions/{id}/repeat", {"days": "30"})
    text = await page(response.headers["location"])
    assert "Saved." in text and "↻ every 30 days" in text
    assert 'value="delete"' not in text and 'value="never"' not in text and 'value="later"' in text
    for mark in ("delete", "never"):
        response = await post(client, f"/questions/{id}", {"state": mark})
        assert response.headers["location"] == "/questions?said=kept"
        assert "Set its days to 0 first." in await page(response.headers["location"])
    assert read_taste(state.runner.taste).never == () and state.runner.store.reactions() == []


async def test_a_number_on_settled_brings_a_question_back_and_0_settles_it(web, page, post):
    state, client = web
    store, id = state.runner.store, add(state, "Once?", 1)
    store.answer(id, "Fine.", date.today().isoformat() + "T10:00:00+02:00")
    store.settle(store.pending()[0][1].id, "Fine.", [], NOW)
    assert f'action="/done/{id}/repeat"' in await page("/done")
    await post(client, f"/done/{id}/repeat", {"days": "30"})
    text = await page("/questions")
    assert "Once?" in text and "↻ every 30 days" in text  # among those put off
    await post(client, f"/questions/{id}/repeat", {"days": "0"})
    assert shown(await page("/done")) == ["Once?"]


async def test_settled_shows_a_repeated_question_until_it_comes_back(web, page):
    state, _ = web
    store, id = state.runner.store, add(state, "Often?", 1)
    store.repeat(id, 30)
    assert shown(await page("/done")) == []  # nobody talked about it yet
    store.answer(id, "The old one is fine.", NOW)
    for _ in range(2):  # before the run thought about the answer, and after it
        store.later(id, "2999-01-31")
        text = await page("/done", "de")
        assert shown(text) == ["Often?"] and "The old one is fine." in text
        assert "↻ alle 30 Tage" in text and "kommt am 31. Januar 2999 wieder" in text
        assert f'action="/done/{id}/delete"' not in text
        for _, answer in store.pending():
            store.settle(answer.id, "Fine.", [], NOW)
    store.later(id, "2026-01-01")  # it is back: open again
    assert shown(await page("/done")) == [] and shown(await page("/questions")) == ["Often?"]


def settle(state, text, date, *, answer="Fine.", every=0):
    id = add(state, text, 1)
    state.runner.store.repeat(id, every)
    state.runner.store.answer(id, answer, f"{date}T10:00:00+02:00")
    return id


async def test_settled_is_folded_by_month_and_in_pages(web, page):
    state, _ = web
    for n in range(1, 29):
        settle(state, f"May {n}?", f"2026-05-{n:02}")
    settle(state, "April?", "2026-04-30")
    first, second = await page("/done", "de"), await page("/done?page=2", "de")
    assert shown(first) == [f"May {n}?" for n in range(28, 3, -1)]
    assert shown(second) == ["May 3?", "May 2?", "May 1?", "April?"]
    assert re.findall(r"<h3>([^<]*)</h3>", second) == ["Mai 2026", "April 2026"]
    assert "Seite 1 von 2" in first and 'href="/done?page=2"' in first
    assert "Seite 2 von 2" in second and 'href="/done"' in second and "page=3" not in second
    assert "<details" in first and " open>" not in first
    for odd in ("0", "-1", "x", "²", "9" * 5000):
        assert shown(await page(f"/done?page={odd}"))
    assert shown(await page("/done?page=99")) == shown(second)


async def test_settled_filters_what_is_closed_and_what_comes_back(web, page):
    state, _ = web
    settle(state, "Once?", "2026-05-01")
    settle(state, "Far?", "2999-01-01", every=90)
    settle(state, "Soon?", "2999-01-02", every=30)
    assert shown(await page("/done?show=closed")) == ["Once?"]
    text = await page("/done?show=back")
    assert shown(text) == ["Soon?", "Far?"]  # the next one first, under the month it comes back
    assert re.findall(r"<h3>([^<]*)</h3>", text) == ["February 2999", "April 2999"]
    assert len(shown(await page("/done?show=x"))) == 3


async def test_deleting_keeps_the_view_and_goes_to_the_question_beside(web, page, post):
    state, client = web
    ids = [settle(state, f"May {n}?", f"2026-05-{n:02}") for n in range(28, 0, -1)]
    path = "/done?show=closed&q=may&page=2"
    for id, beside in ((ids[25], ids[26]), (ids[27], ids[26]), (ids[26], "")):
        form = re.search(
            rf'action="(/done/{id}/delete[^"]*)"><input type="hidden" name="beside" value="([^"]*)"',
            await page(path),
        )
        assert form[2] == beside
        response = await post(client, html.unescape(form[1]), {"beside": form[2]})
        assert response.headers["location"] == path + (f"#{beside}" if beside else "")
    text = await page(path)  # page 2 is empty now: the last one there is
    assert len(shown(text)) == 25 and f'id="{ids[0]}"' in text
    response = await post(client, f"/done/{ids[0]}/delete?show=//evil.test", {"beside": "a\r\nb"})
    assert response.headers["location"] == "/done#a%0D%0Ab"


async def test_saving_the_days_keeps_the_view_unless_the_question_is_open_again(web, page, post):
    state, client = web
    today = date.today().isoformat()
    id, other = settle(state, "One?", today), settle(state, "Two?", today)
    old = settle(state, "Old?", "2026-01-01")
    view = "?show=closed&q=one"
    assert f'action="/done/{id}/repeat{html.escape(view)}"' in await page("/done" + view)

    async def save(id, days, view=""):
        data = {"days": days, "beside": other}
        return (await post(client, f"/done/{id}/repeat{view}", data)).headers["location"]

    assert await save(id, "30", "?q=one") == f"/done?q=one#{id}"
    assert await save(id, "60", view) == f"/done{view}#{other}"  # it left this view
    assert await save(id, "0", "?show=back") == f"/done?show=back#{other}"
    assert shown(await page("/done?show=closed")) == ["One?", "Two?", "Old?"]
    assert await save(old, "30") == "/questions?said=repeat"  # due already: open again
    assert await save("q-aaaa", "30") == "/questions?said=gone"
    assert (await post(client, f"/done/{id}/repeat", {"days": "x"})).status_code == 400


async def test_settled_finds_words_on_all_pages_within_the_filter(web, page):
    state, _ = web
    settle(state, "Which heater?", "2026-01-01", answer="Only for LEMONS, <b>frost-free</b>.")
    settle(state, "Lemons again?", "2999-01-01", every=30)
    for n in range(1, 29):
        settle(state, f"May {n}?", f"2026-05-{n:02}")
    assert shown(await page("/done?q=lemon")) == ["Lemons again?", "Which heater?"]
    assert shown(await page("/done?q=frost++HEATER")) == ["Which heater?"]
    assert shown(await page("/done?show=back&q=lemon")) == ["Lemons again?"]
    text = await page("/done?show=closed&q=may")
    assert 'href="/done?show=closed&amp;q=may&amp;page=2"' in text
    assert 'href="/done?show=back&amp;q=may"' in text and 'name="show" value="closed"' in text
    text = await page("/done?q=%22%3E%3Cb%3E")
    assert "Nothing found." in text and 'name="q" value="&#34;&gt;&lt;b&gt;"' in text


@pytest.mark.parametrize(
    ("path", "data"),
    [
        ("/questions", {"question": " ", "days": "0"}),
        ("/questions", {"question": "a?", "days": "366"}),
        ("/questions/q-aaaa/repeat", {"days": "-1"}),
        ("/questions/q-aaaa/repeat", {"days": "x"}),
    ],
)
async def test_a_form_that_makes_no_sense_is_refused(web, page, post, path, data):
    state, client = web
    await page("/questions")
    assert (await post(client, path, data)).status_code == 400
    assert state.runner.store.questions() == []


async def test_a_contradiction_has_no_number(web, page, post):
    state, client = web
    add_wiki(state.instance.home.parent, state.instance.home.parent / "spine.toml", "garden")
    text = state.instance.config_path.read_text(encoding="utf-8")
    state.instance.config_path.write_text('contradictions = ["garden"]\n' + text, encoding="utf-8")
    id = ask_about_shed(state.runner.store, "garden", state.instance.home.parent / "garden", NOW)
    text = await page("/questions?wiki=garden")
    assert shown(text) == ["Heat the shed or not?"] and 'name="days"' not in text
    response = await post(client, f"/questions/{id}/repeat", {"days": "30"})
    assert response.headers["location"] == "/questions?said=gone"
    assert state.runner.store.get(id).every == 0
