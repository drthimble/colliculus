import json

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from colliculus.chats import read_wiki
from colliculus.config import load_config
from colliculus.corrections import read_corrections
from colliculus.runner import Runner
from colliculus.store import Store
from colliculus.taste import read_taste, write_taste
from colliculus_app.mcp import INSTRUCTIONS, build_server
from tests.wiki_helpers import add_wiki, ask_about_shed, write_chat

NOW = "2026-09-10T10:00:00+02:00"
SPINE = '[sinks.own]\nprovider = "wiki"\nrepo = "home"\n[enrich]\nbase_url = "http://llm.test"\nmodel = "m"\n'


@pytest.fixture
async def mcp(tmp_path):
    (tmp_path / "spine.toml").write_text(SPINE, encoding="utf-8")
    (tmp_path / "colliculus.toml").write_text(
        'include = "spine.toml"\nlater_days = 5\n', encoding="utf-8"
    )
    for n in range(8):
        write_chat(
            tmp_path / "home",
            f"s:{n}",
            date=f"2026-0{n + 1}-01",
            title=f"Chat {n}",
            topics=(f"area{n % 3}/t{n}",),
        )
    store = Store(tmp_path / "colliculus.db")
    runner = Runner(lambda: load_config(tmp_path / "colliculus.toml"), store, tmp_path)
    async with Client(build_server(runner)) as client:
        client.store, client.folder = store, tmp_path
        client.chats = read_wiki(tmp_path / "home").chats
        client.ask = lambda tool, **args: call(client, tool, args)
        yield client
    store.close()


async def call(client, tool, args):
    return json.loads((await client.call_tool(tool, args)).content[0].text)


def fill(mcp, n=8):
    return [
        mcp.store.add(f"Question {i}?", f"about {i}", [mcp.chats[i]], now=NOW) for i in range(n)
    ]


async def test_next_questions_gives_more_than_asked_and_the_taste(mcp):
    fill(mcp)
    write_taste(mcp.folder / "taste", "mine", "Garden, please.")
    answer = await mcp.ask("next_questions", count=2)
    assert len(answer["questions"]) == 6 and answer["taste"] == "Garden, please."
    first = answer["questions"][0]
    assert (
        first["id"].startswith("q-")
        and first["question"].startswith("Question")
        and first["about"].startswith("about")
    )
    ((chat,), n) = first["chats"], first["question"][9]
    assert chat == {
        "title": f"Chat {n}",
        "date": f"2026-0{int(n) + 1}-01",
        "chat_id": f"s:{n}",
        "path": f"chats/2026/s-{n}.md",
    }


async def test_what_is_offered_is_not_offered_again_the_same_day(mcp):
    fill(mcp)
    first = await mcp.ask("next_questions")
    second = await mcp.ask("next_questions")
    assert not {q["id"] for q in first["questions"]} & {q["id"] for q in second["questions"][:3]}


async def test_a_recurring_question_says_how_often_and_what_came_out_last(mcp):
    id = mcp.store.add("Better drill?", "drilling", mcp.chats[:7], now=NOW)
    mcp.store.repeat(id, 30)
    mcp.store.answer(id, "The old one is fine.", NOW, followups=("Which bits?",))
    (shown,) = (await mcp.ask("next_questions", id=id))["questions"]
    assert shown["asked"] == {"days": 7, "first": "2026-01-01", "last": "2026-07-01"}
    assert shown["earlier_answers"] == [{"date": "2026-09-10", "result": "The old one is fine."}]
    assert len(shown["chats"]) == 5 and shown["chats"][-1]["title"] == "Chat 6"  # the latest ones


async def test_a_followup_brings_its_chain(mcp):
    (id,) = fill(mcp, 1)
    (child,) = mcp.store.answer(id, "Only for lemons.", NOW, followups=("Frost-free?",))
    (shown,) = (await mcp.ask("next_questions", id=child))["questions"]
    assert shown["came_from"] == [{"question": "Question 0?", "result": "Only for lemons."}]


async def test_next_questions_with_an_id_gives_that_one_also_when_hidden(mcp):
    ids = fill(mcp)
    mcp.store.later(ids[3], "2099-01-01")
    assert [q["id"] for q in (await mcp.ask("next_questions", id=ids[3].upper()))["questions"]] == [
        ids[3]
    ]
    unknown = await mcp.ask("next_questions", id="q-none")
    assert unknown["questions"] == [] and "q-none" in unknown["note"]


async def test_a_topic_wanted(mcp):
    fill(mcp)
    shown = (await mcp.ask("next_questions", count=5, topic="area1"))["questions"]
    assert {q["topic"].split("/")[0] for q in shown} == {"area1"}


async def test_answer_question_stores_the_result_and_a_reaction(mcp):
    (id,) = fill(mcp, 1)
    assert (await mcp.ask("answer_question", id=id[2:], result="Yes, still."))["ok"] is True
    ((question, answer),) = mcp.store.pending()
    assert (question.id, answer.text) == (id, "Yes, still.")
    assert [r[1:] for r in mcp.store.reactions()] == [("answer", "Question 0?")]


async def test_followups_of_the_talk_come_back_with_their_ids(mcp):
    (id,) = fill(mcp, 1)
    done = await mcp.ask(
        "answer_question", id=id, result="Lemons.", followups=["Frost-free?", "Keep it?"]
    )
    assert [q["question"] for q in done["followups"]] == ["Frost-free?", "Keep it?"]
    assert {q["id"] for q in done["followups"]} == {q.id for q in mcp.store.questions()}


async def test_a_followup_never_wanted_or_there_already_is_left_out_and_named(mcp):
    a, _ = fill(mcp, 2)
    write_taste(mcp.folder / "taste", "never", "- Sell the shed?")
    wanted = ["sell the shed", "Question 1?", "question 0", " ", "Paint it?", "Paint  it!"]
    done = await mcp.ask("answer_question", id=a, result="Lemons.", followups=wanted)
    assert [q["question"] for q in done["followups"]] == ["Paint it?"]
    assert [left["question"] for left in done["left_out"]] == ["sell the shed", "Question 1?", "question 0", "Paint it!"]
    assert "never" in done["left_out"][0]["why"] and "already" in done["left_out"][1]["why"]
    assert {q.text for q in mcp.store.questions()} == {"Question 1?", "Paint it?"}


async def test_without_a_followup_left_the_answer_waits_for_the_run(mcp):
    a, _ = fill(mcp, 2)
    done = await mcp.ask("answer_question", id=a, result="Lemons.", followups=["Question 1?"])
    assert done["ok"] is True and done["followups"] == [] and len(done["left_out"]) == 1
    assert len(mcp.store.pending()) == 1


async def test_an_empty_result_is_refused(mcp):
    (id,) = fill(mcp, 1)
    assert (await mcp.ask("answer_question", id=id, result=" "))["ok"] is False
    assert mcp.store.pending() == []


async def test_mark_question_later_delete_never(mcp):
    a, b, c = fill(mcp, 3)
    for id, state in ((a, "later"), (b, "delete"), (c, "never")):
        assert (await mcp.ask("mark_question", id=id, state=state))["ok"] is True
    assert mcp.store.get(a).hidden_until is not None and mcp.store.get(b) is None is mcp.store.get(
        c
    )
    assert read_taste(mcp.folder / "taste").never == ("Question 2?",)
    assert [r[1] for r in mcp.store.reactions()] == ["later", "delete", "never"]


async def test_later_never_brings_a_question_back_sooner(mcp):
    (id,) = fill(mcp, 1)
    mcp.store.later(id, "2099-01-01")
    assert (await mcp.ask("mark_question", id=id, state="later"))["ok"] is True
    assert mcp.store.get(id).hidden_until == "2099-01-01"


async def test_an_unknown_or_deleted_id_says_so_and_changes_nothing(mcp):
    (id,) = fill(mcp, 1)
    mcp.store.delete(id, NOW)
    for tool, args in (("answer_question", {"result": "x"}), ("mark_question", {"state": "never"})):
        said = await mcp.ask(tool, id=id, **args)
        assert said["ok"] is False and id in said["note"]
    assert mcp.store.reactions() == [] and read_taste(mcp.folder / "taste").never == ()


async def test_an_empty_notebook_says_so_and_is_no_error(mcp):
    answer = await mcp.ask("next_questions")
    assert answer["questions"] == [] and "no open question" in answer["note"].lower()


async def test_it_still_answers_when_the_wiki_is_gone(mcp):
    fill(mcp, 2)
    (mcp.folder / "home").rename(mcp.folder / "away")
    assert len((await mcp.ask("next_questions"))["questions"]) == 2


async def test_both_rules_are_in_the_instructions_the_tool_and_every_result(mcp):
    fill(mcp)
    (tool,) = [t for t in await mcp.list_tools() if t.name == "next_questions"]
    answer = await mcp.ask("next_questions")
    for text in (INSTRUCTIONS, tool.description, " ".join(answer["rules"])):
        flat = " ".join(text.lower().split())
        assert "look first" in flat and "never start a web search" in flat and "exact text" in flat


async def test_five_tools_and_no_more(mcp):
    assert {t.name for t in await mcp.list_tools()} == {
        "next_questions",
        "answer_question",
        "mark_question",
        "repeat_question",
        "add_question",
    }


async def test_every_tool_says_whether_it_writes_or_deletes(mcp):
    hints = {
        tool.name: (a.read_only_hint, a.destructive_hint, a.idempotent_hint, a.open_world_hint)
        for tool in await mcp.list_tools()
        if (a := tool.annotations)
    }
    assert hints == {
        "next_questions": (True, False, True, False),
        "answer_question": (False, False, False, False),
        "mark_question": (False, True, False, False),
        "repeat_question": (False, False, True, False),
        "add_question": (False, False, True, False),
    }


async def test_what_was_just_answered_is_not_offered_again(mcp):
    ids = fill(mcp, 2)
    await mcp.ask("answer_question", id=ids[0], result="Yes.")
    assert [q["id"] for q in (await mcp.ask("next_questions"))["questions"]] == [ids[1]]


async def test_later_works_although_the_own_file_is_broken(mcp):
    (id,) = fill(mcp, 1)
    (mcp.folder / "colliculus.toml").write_text("later_days = 0", encoding="utf-8")
    assert (await mcp.ask("mark_question", id=id, state="later"))["ok"] is True


async def test_a_contradiction_comes_with_both_sides_and_the_order_to_check_them(mcp):
    mcp.store.add("Drill?", "", [mcp.chats[0]], now=NOW)
    plain = await mcp.ask("next_questions")
    assert len(plain["rules"]) == 2 and "contradiction" not in plain["questions"][0]
    add_wiki(mcp.folder, mcp.folder / "spine.toml", "full")
    id = ask_about_shed(mcp.store, "full", mcp.folder / "full", NOW)
    # a wiki the user has not chosen (or no longer) is not asked about
    assert [q["question"] for q in (await mcp.ask("next_questions"))["questions"]] == ["Drill?"]
    config = mcp.folder / "colliculus.toml"
    config.write_text(
        'contradictions = ["full"]\n' + config.read_text(encoding="utf-8"), encoding="utf-8"
    )
    both = await mcp.ask("next_questions")
    assert {q["wiki"] for q in both["questions"]} == {"home", "full"}
    answer = await mcp.ask("next_questions", wiki="full")
    (question,) = answer["questions"]
    assert question["id"] == id and "read both sources" in answer["rules"][-1]
    assert question["contradiction"] == {
        "subject": "Heating",
        "claims": [
            {"text": "It stays at 15 degrees.", "sources": [{"date": "2026-01-01", "title": "Glue", "path": "chats/2026/s-1.md"}]},
            {"text": "No heating.", "sources": [{"date": "2026-02-01", "title": "Power bill", "path": "chats/2026/s-2.md"}]},
        ],
    }  # fmt: skip
    note = (await mcp.ask("next_questions", wiki="nope"))["note"]
    assert "home, full" in note


async def test_what_is_said_of_a_contradiction_reaches_the_wiki_and_the_agent_knows(mcp):
    add_wiki(mcp.folder, mcp.folder / "spine.toml", "full")
    first = ask_about_shed(mcp.store, "full", mcp.folder / "full", NOW)
    (tool,) = [t for t in await mcp.list_tools() if t.name == "mark_question"]
    rules = (await mcp.ask("next_questions", id=first))["rules"]
    for text in (INSTRUCTIONS, tool.description, rules[-1]):
        assert "what holds and what is overtaken" in text
        assert "off the page without saying what holds" in text
        assert "only when the user says so" in text
    assert (await mcp.ask("answer_question", id=first, result=" Off. "))["ok"] is True
    (reported,) = read_corrections(mcp.folder / "colliculus.db", ("full",))
    assert (reported["id"], reported["text"]) == (first, "Off.")


async def test_never_reports_a_contradiction_without_text(mcp):
    add_wiki(mcp.folder, mcp.folder / "spine.toml", "full")
    id = ask_about_shed(mcp.store, "full", mcp.folder / "full", NOW)
    await mcp.ask("mark_question", id=id, state="later")
    assert read_corrections(mcp.folder / "colliculus.db", ("full",)) == []
    await mcp.ask("mark_question", id=id, state="never")
    (reported,) = read_corrections(mcp.folder / "colliculus.db", ("full",))
    assert (reported["id"], reported["text"]) == (id, None)


async def test_a_repeated_question_comes_back_and_an_agent_cannot_end_that(mcp):
    (id,) = fill(mcp, 1)
    assert await mcp.ask("repeat_question", id=id, days=90) == {"ok": True, "repeats_every_days": 90}
    (question,) = (await mcp.ask("next_questions"))["questions"]
    assert question["repeats_every_days"] == 90
    for state in ("delete", "never"):
        answer = await mcp.ask("mark_question", id=id, state=state)
        assert not answer["ok"] and "setting its days to 0" in answer["note"]
    assert read_taste(mcp.folder / "taste").never == ()
    for days in (0, -1, 366):
        assert not (await mcp.ask("repeat_question", id=id, days=days))["ok"]
    assert mcp.store.get(id).every == 90
    answer = await mcp.ask("answer_question", id=id, result="Still fine.")
    assert answer["comes_back"] == mcp.store.get(id).hidden_until and "note" not in answer
    assert not (await mcp.ask("repeat_question", id="q-none", days=9))["ok"]


async def test_the_agent_is_told_to_ask_about_an_often_asked_question(mcp):
    id = mcp.store.add("Better drill?", "", mcp.chats[:3], now=NOW)
    answer = await mcp.ask("answer_question", id=id, result="Fine.", followups=["Bits?"])
    assert "on 3 days" in answer["note"] and "repeat_question" in answer["note"]
    assert mcp.store.get(id).state == "done"
    answer = await mcp.ask("repeat_question", id=id, days=30)
    assert answer["comes_back"] == mcp.store.get(id).hidden_until
    assert mcp.store.get(id).state == "open"


async def test_a_question_of_the_users_own(mcp):
    answer = await mcp.ask("add_question", question="Better drill by now?", days=60)
    assert answer["ok"] and "note" not in answer
    question = mcp.store.get(answer["id"])
    assert (question.text, question.every, question.own) == ("Better drill by now?", 60, True)
    (shown,) = (await mcp.ask("next_questions"))["questions"]
    assert shown["entered_by_the_user"] and shown["chats"] == []
    again = await mcp.ask("add_question", question="better drill by now")
    assert again["id"] == answer["id"] and "already" in again["note"]
    for args in ({"question": " "}, {"question": "a?", "days": 366}):
        assert not (await mcp.ask("add_question", **args))["ok"]
    assert len(mcp.store.questions()) == 1


async def test_a_contradiction_is_asked_once(mcp):
    add_wiki(mcp.folder, mcp.folder / "spine.toml", "garden")
    id = ask_about_shed(mcp.store, "garden", mcp.folder / "garden", NOW)
    answer = await mcp.ask("repeat_question", id=id, days=30)
    assert not answer["ok"] and "asked once" in answer["note"]


async def test_an_unforeseen_error_does_not_tell_the_agent_its_text(mcp, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("Secret question?")

    monkeypatch.setattr(mcp.store, "add_own", fail)
    with pytest.raises(ToolError) as refused:
        await mcp.ask("add_question", question="Which fence?")
    assert "Secret" not in str(refused.value)
