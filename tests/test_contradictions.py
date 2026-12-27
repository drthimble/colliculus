"""colliculus.contradictions: what Spine's topic pages list as open becomes questions, once each, and
leaves with its entry."""

import pytest

from colliculus.contradictions import find_contradictions, read_conflicts, sync
from colliculus.llm import InvalidAnswer, LLMTally, Unreachable
from colliculus.store import HOME
from colliculus.taste import Taste
from tests.fakes import FakeModel
from tests.wiki_helpers import write_chat, write_conflicts

NOW = "2026-09-10T10:00:00+02:00"
HEAT = ("Heating the shed", ("The shed stays at 15 degrees.", "2026/s-1"), ("No heating.", "2026/s-2"))
GLUE = ("Which glue", ("Wood glue.", "2026/s-1"), ("Epoxy.", "2026/s-3"))


@pytest.fixture
def wiki(tmp_path):
    folder = tmp_path / "full"
    for n in (1, 2, 3, 4):
        write_chat(folder, f"s:{n}", date=f"2026-0{n}-01", title=f"Chat {n}")
    return folder


def found(*numbers, text="Heat the shed or not?"):
    return {"questions": [{"number": n, "question": f"{text} {n}", "about": "you"} for n in numbers]}


def search(store, folder, *replies, never=()):
    model = FakeModel(*replies)
    outcome = find_contradictions(
        store,
        model,
        "full",
        sync(store, "full", folder),
        likes=lambda: Taste("", "", tuple(never)),
        language="English",
        now=NOW,
        tally=LLMTally(),
    )
    return outcome, model


def test_an_entry_is_read_with_its_sources(wiki):
    (wiki / "home").mkdir()
    (wiki / "home/shed.md").write_text(
        '---\nauthor: "ada"\ntitle: "Shed"\nupdated: 2026-05-05\n---\n\nText\n', encoding="utf-8"
    )
    write_conflicts(wiki, "diy/shed", ("Heating", ("15 degrees.", "@home/shed.md"), ("None.", "2026/s-2")))
    (conflict,) = read_conflicts(wiki).conflicts
    assert (conflict.topic, conflict.subject) == ("diy/shed", "Heating")
    page, chat = (claim.sources[0] for claim in conflict.claims)
    assert (page.path, page.date, page.title) == ("home/shed.md", "2026-05-05", "Shed")
    assert (chat.path, chat.date, chat.chat_id) == ("chats/2026/s-2.md", "2026-02-01", "s:2")


def test_a_source_outside_the_wiki_is_never_opened(wiki):
    (wiki.parent / "secret.md").write_text('---\ntitle: "Secret"\n---\nx\n', encoding="utf-8")
    write_conflicts(wiki, "a/b", ("S", ("One.", "@../secret.md"), ("Two.", "2026/s-1")))
    (conflict,) = read_conflicts(wiki).conflicts
    assert "Secret" not in repr(conflict)


def test_a_chosen_entry_becomes_a_question_the_others_are_not_shown_again(store, wiki):
    write_conflicts(wiki, "diy/shed", HEAT, GLUE)
    outcome, model = search(store, wiki, found(1))
    assert "Heating the shed" in model.calls[0][1] and "2026-02-01" in model.calls[0][1]
    assert (outcome.new, outcome.errors) == (1, [])
    (question,) = store.questions(wiki="full")
    assert question.text == "Heat the shed or not? 1" and question.wiki == "full"
    assert [claim["text"] for claim in question.claims] == ["The shed stays at 15 degrees.", "No heating."]
    assert question.topic == "diy/shed" and question.asked_days == ()
    assert store.questions(wiki=HOME) == []
    outcome, model = search(store, wiki)
    assert (outcome.new, model.calls) == (0, [])


def test_reworded_or_with_one_more_source_it_is_the_same_entry(store, wiki):
    write_conflicts(wiki, "diy/shed", HEAT)
    search(store, wiki, found(1))
    write_conflicts(
        wiki, "diy/shed", ("Shed heating", ("Kept at 15.", "2026/s-1"), ("Cold.", "2026/s-2", "2026/s-4"))
    )
    assert sync(store, "full", wiki) == []
    (question,) = store.questions(wiki="full")
    assert question.claims[0]["text"] == "Kept at 15."


def test_a_question_leaves_with_its_entry_but_not_once_answered(store, wiki):
    write_conflicts(wiki, "diy/shed", HEAT, GLUE)
    search(store, wiki, found(1, 2))
    heat, glue = store.questions(wiki="full")
    store.answer(glue.id, "Epoxy.", NOW)
    write_conflicts(wiki, "diy/shed")
    sync(store, "full", wiki)
    assert store.get(heat.id) is None and store.get(glue.id) is not None


def test_nothing_leaves_while_a_page_cannot_be_read_or_all_are_gone(store, wiki):
    path = write_conflicts(wiki, "diy/shed", HEAT)
    search(store, wiki, found(1))
    path.write_text("{", encoding="utf-8")
    assert read_conflicts(wiki).unreadable == ("_meta/pages/diy/shed.json",)
    sync(store, "full", wiki)
    path.unlink()
    sync(store, "full", wiki)
    assert len(store.questions(wiki="full")) == 1


def test_a_correction_as_a_source(wiki):
    folder = wiki / "_corrections"
    folder.mkdir()
    (folder / "shed.md").write_text(
        '---\nauthor: "ada"\ntitle: "Heat"\nchat_date: "2026-05-05"\n---\n\nOff.\n', encoding="utf-8"
    )
    (folder / "2026-06-06-shed.md").write_text("Off again.\n", encoding="utf-8")
    write_conflicts(
        wiki, "diy/shed", ("S", ("Off.", "corrections/shed"), ("On.", "corrections/2026-06-06-shed"))
    )
    (conflict,) = read_conflicts(wiki).conflicts
    first, second = (claim.sources[0] for claim in conflict.claims)
    assert (first.path, first.date, first.title) == ("_corrections/shed.md", "2026-05-05", "Heat")
    assert (second.path, second.date) == ("_corrections/2026-06-06-shed.md", "2026-06-06")


def test_a_deleted_question_does_not_come_back_and_leaves_no_text(store, wiki, tmp_path):
    def files():
        return b"".join(p.read_bytes() for p in tmp_path.glob("colliculus.db*"))

    write_conflicts(wiki, "diy/shed", HEAT)
    search(store, wiki, found(1))
    (question,) = store.questions(wiki="full")
    store.delete(question.id, NOW)
    assert sync(store, "full", wiki) == []
    # subject, topic and sources stay for Spine until the entry has left its page
    assert b"15 degrees" not in files() and b"Heat the shed" not in files()
    assert b"Heating the shed" in files() and b"s-1" in files()
    write_conflicts(wiki, "diy/shed")
    sync(store, "full", wiki)
    assert b"Heating the shed" not in files() and b"s-1" not in files()


def test_never_again_holds(store, wiki):
    write_conflicts(wiki, "diy/shed", HEAT)
    outcome, _ = search(store, wiki, found(1), never=["heat the shed or not 1"])
    assert outcome.new == 0 and store.questions(wiki="full") == []


def test_unreachable_leaves_it_for_the_next_run_no_usable_answer_leaves_it_out(store, wiki):
    write_conflicts(wiki, "diy/shed", HEAT)
    outcome, _ = search(store, wiki, Unreachable("away"))
    assert outcome.errors == ["away"] and len(sync(store, "full", wiki)) == 1
    outcome, _ = search(store, wiki, InvalidAnswer("nonsense"))
    assert outcome.errors == ["nonsense"] and sync(store, "full", wiki) == []


def test_tidying_the_home_wiki_does_not_touch_the_others(store, wiki):
    write_conflicts(wiki, "diy/shed", HEAT)
    search(store, wiki, found(1))
    store.forget_missing(["other:1"])
    (question,) = store.questions(wiki="full")
    assert len(question.evidence) == 2
    (wiki / "chats/2026/s-1.md").unlink()
    sync(store, "full", wiki)
    (question,) = store.questions(wiki="full")
    assert [e.chat_id for e in question.evidence] == ["s:2"]


def test_a_follow_up_stays_in_the_list_of_its_wiki(store, wiki):
    write_conflicts(wiki, "diy/shed", HEAT)
    search(store, wiki, found(1))
    (question,) = store.questions(wiki="full")
    (new,) = store.answer(question.id, "No heating.", NOW, ["Where does the glue go in winter?"])
    assert store.get(new).wiki == "full" and store.get(question.id).state == "done"
