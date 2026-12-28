"""colliculus.contradictions: what Spine's topic pages list as open becomes questions, once each, and
leaves with its entry."""

import json
from itertools import permutations
from pathlib import Path

import pytest

from colliculus.contradictions import Claim, Conflict, Source, _fit, find_contradictions, read_conflicts, sync
from colliculus.corrections import read_corrections
from colliculus.llm import InvalidAnswer, LLMTally, Unreachable
from colliculus.store import HOME
from colliculus.taste import Taste
from tests.fakes import FakeModel
from tests.wiki_helpers import write_chat, write_conflicts

NOW = "2026-09-10T10:00:00+02:00"
NEXT_DAY = "2026-09-11T10:00:00+02:00"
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
        sync(store, "full", folder, NOW),
        likes=lambda: Taste("", "", tuple(never)),
        language="English",
        now=NOW,
        tally=LLMTally(),
    )
    return outcome, model


def leave(store, folder):
    """What is missing now is missing a day later too."""
    for now in (NOW, NEXT_DAY):
        sync(store, "full", folder, now)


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
    assert sync(store, "full", wiki, NOW) == []
    (question,) = store.questions(wiki="full")
    assert question.claims[0]["text"] == "Kept at 15."


def test_a_question_leaves_with_its_entry_but_not_once_answered(store, wiki):
    write_conflicts(wiki, "diy/shed", HEAT, GLUE)
    search(store, wiki, found(1, 2))
    heat, glue = store.questions(wiki="full")
    store.answer(glue.id, "Epoxy.", NOW)
    write_conflicts(wiki, "diy/shed")
    leave(store, wiki)
    assert store.get(heat.id) is None and store.get(glue.id) is not None


def test_nothing_leaves_while_a_page_cannot_be_read_or_all_are_gone(store, wiki):
    path = write_conflicts(wiki, "diy/shed", HEAT)
    search(store, wiki, found(1))
    path.write_text("{", encoding="utf-8")
    assert read_conflicts(wiki).unreadable == ("_meta/pages/diy/shed.json",)
    leave(store, wiki)
    path.unlink()
    leave(store, wiki)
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
    assert sync(store, "full", wiki, NOW) == []
    # subject, topic and sources stay for Spine until the entry has left its page
    assert b"15 degrees" not in files() and b"Heat the shed" not in files()
    assert b"Heating the shed" in files() and b"s-1" in files()
    write_conflicts(wiki, "diy/shed")
    leave(store, wiki)
    assert b"Heating the shed" not in files() and b"s-1" not in files()


def test_never_again_holds(store, wiki):
    write_conflicts(wiki, "diy/shed", HEAT)
    outcome, _ = search(store, wiki, found(1), never=["heat the shed or not 1"])
    assert outcome.new == 0 and store.questions(wiki="full") == []


def test_unreachable_leaves_it_for_the_next_run_no_usable_answer_leaves_it_out(store, wiki):
    write_conflicts(wiki, "diy/shed", HEAT)
    outcome, _ = search(store, wiki, Unreachable("away"))
    assert outcome.errors == ["away"] and len(sync(store, "full", wiki, NOW)) == 1
    outcome, _ = search(store, wiki, InvalidAnswer("nonsense"))
    assert outcome.errors == ["nonsense"] and sync(store, "full", wiki, NOW) == []


def test_tidying_the_home_wiki_does_not_touch_the_others(store, wiki):
    write_conflicts(wiki, "diy/shed", HEAT)
    search(store, wiki, found(1))
    store.forget_missing(["other:1"])
    (question,) = store.questions(wiki="full")
    assert len(question.evidence) == 2
    (wiki / "chats/2026/s-1.md").unlink()
    sync(store, "full", wiki, NOW)
    (question,) = store.questions(wiki="full")
    assert [e.chat_id for e in question.evidence] == ["s:2"]


def test_a_follow_up_stays_in_the_list_of_its_wiki(store, wiki):
    write_conflicts(wiki, "diy/shed", HEAT)
    search(store, wiki, found(1))
    (question,) = store.questions(wiki="full")
    (new,) = store.answer(question.id, "No heating.", NOW, ["Where does the glue go in winter?"])
    assert store.get(new).wiki == "full" and store.get(question.id).state == "done"


THREE = tuple(
    (subject, (f"{subject}: yes.", "2026/s-1"), (f"{subject}: no.", "2026/s-2"))
    for subject in ("Heating", "Glue", "Lamp")
)


@pytest.mark.parametrize("order", [o for n in (2, 3) for o in permutations(range(n))])
def test_entries_with_the_same_sources_keep_their_questions_in_any_order(store, wiki, order):
    write_conflicts(wiki, "diy/shed", *THREE[: len(order)])
    search(store, wiki, found(*range(1, len(order) + 1)))
    ids = {q.subject: q.id for q in store.questions(wiki="full")}
    store.answer(ids["Heating"], "Off.", NOW)
    store.delete(ids["Glue"], NOW)
    # the subject is the same whatever its case and blanks
    write_conflicts(
        wiki, "diy/shed", *((THREE[n][0].upper() + "  ", *THREE[n][1:]) for n in order)
    )
    assert sync(store, "full", wiki, NOW) == []
    assert store.get(ids["Heating"]).subject == "HEATING"
    assert store.get(ids["Heating"]).claims[0]["text"] == "Heating: yes."
    if len(order) == 3:
        assert store.get(ids["Lamp"]).claims[0]["text"] == "Lamp: yes."
    path = store._con.execute("PRAGMA database_list").fetchone()["file"]
    assert {(c["id"], c["subject"], c["text"]) for c in read_corrections(Path(path), ("full",))} == {
        (ids["Heating"], "HEATING", "Off."),
        (ids["Glue"], "GLUE", None),
    }


@pytest.mark.parametrize("numbers", [(1,), (2,)])
def test_one_that_leaves_does_not_take_the_entry_of_one_that_was_left_out(store, wiki, numbers):
    # both have the same sources; only one of them became a question
    write_conflicts(wiki, "diy/shed", *THREE[:2])
    search(store, wiki, found(*numbers))
    (question,) = store.questions(wiki="full")
    write_conflicts(wiki, "diy/shed", THREE[2 - numbers[0]])
    sync(store, "full", wiki, NOW)
    assert store.get(question.id).subject == question.subject
    leave(store, wiki)
    assert store.get(question.id) is None and sync(store, "full", wiki, NEXT_DAY) == []


def test_one_source_in_common_is_enough_with_the_same_subject_only(store, wiki):
    write_conflicts(wiki, "diy/shed", HEAT)
    search(store, wiki, found(1))
    claims = (("Kept at 15.", "2026/s-1"), ("Cold.", "2026/s-3"))
    write_conflicts(wiki, "diy/shed", ("Another", *claims))
    assert len(sync(store, "full", wiki, NOW)) == 1
    write_conflicts(wiki, "diy/shed", ("heating  the shed", *claims))
    assert sync(store, "full", wiki, NOW) == []


@pytest.mark.parametrize("act", ["answer", "delete"])
@pytest.mark.parametrize("suffix", ["", "-2"])
def test_an_entry_that_cites_the_correction_of_a_question_is_its_entry(store, wiki, act, suffix):
    write_conflicts(wiki, "diy/shed", HEAT)
    search(store, wiki, found(1))
    (question,) = store.questions(wiki="full")
    if act == "answer":
        store.answer(question.id, "Off.", NOW)
    else:
        store.delete(question.id, NOW)
    ref = f"corrections/2026-09-10-colliculus-{question.id[2:]}{suffix}"
    entry = ("Warmth", ("15.", "@home/shed.md"), ("Off.", ref))
    write_conflicts(wiki, "diy/shed", entry)
    assert sync(store, "full", wiki, NOW) == []
    write_conflicts(wiki, "diy/shed", ("Cold", ("16.", "@home/shed.md"), ("Off.", ref)))
    leave(store, wiki)
    assert sync(store, "full", wiki, NEXT_DAY) == [] and len(store.judged("full")) == 1


def test_a_correction_is_no_sign_of_the_entry_in_another_topic_or_of_another_known_one(store, wiki):
    write_conflicts(wiki, "diy/shed", HEAT, GLUE)
    search(store, wiki, found(1, 2))
    heat, glue = store.questions(wiki="full")
    store.answer(heat.id, "Off.", NOW)
    ref = f"corrections/2026-09-10-colliculus-{heat.id[2:]}"
    write_conflicts(wiki, "diy/garden", ("Hose", ("Long.", ref), ("Short.", "2026/s-4")))
    assert [c.subject for c in sync(store, "full", wiki, NOW)] == ["Hose"]
    write_conflicts(wiki, "diy/shed", (*GLUE, ("Neither.", ref)))
    sync(store, "full", wiki, NOW)
    assert (store.get(heat.id).subject, store.get(glue.id).subject) == (HEAT[0], GLUE[0])


def test_an_entry_is_gone_only_after_a_day_of_looks_without_it(store, wiki):
    def there(moment, *entries):
        write_conflicts(wiki, "diy/shed", *entries)
        new = sync(store, "full", wiki, moment)
        return store.get(question.id) is not None, len(new)

    write_conflicts(wiki, "diy/shed", HEAT)
    search(store, wiki, found(1))
    (question,) = store.questions(wiki="full")
    assert there("2026-09-10T11:00:00+02:00") == (True, 0)
    assert there("2026-09-11T10:59:00+02:00") == (True, 0)
    # a look that finds it starts the day anew
    assert there("2026-09-11T10:59:30+02:00", HEAT) == (True, 0)
    assert there("2026-09-11T12:00:00+02:00") == (True, 0)
    # a clock that went back does too; the offset does not matter
    assert there("2026-09-01T12:00:00+02:00") == (True, 0)
    assert there("2026-09-02T10:59:00+01:00") == (True, 0)
    assert there("2026-09-02T11:00:00+01:00") == (False, 0)


def test_a_day_without_a_whole_wiki_does_not_count_as_gone(store, wiki):
    path = write_conflicts(wiki, "diy/shed", HEAT)
    search(store, wiki, found(1))
    path.write_text("{", encoding="utf-8")
    leave(store, wiki)
    write_conflicts(wiki, "diy/shed")
    sync(store, "full", wiki, NEXT_DAY)
    assert len(store.questions(wiki="full")) == 1


@pytest.mark.parametrize("act", ["open", "answer", "delete"])
@pytest.mark.parametrize("more", [(), ("2026/s-4",)])
def test_another_contradiction_from_the_same_chats_is_a_new_one(store, wiki, act, more):
    write_conflicts(wiki, "diy/shed", THREE[0])
    search(store, wiki, found(1))
    (question,) = store.questions(wiki="full")
    if act == "answer":
        store.answer(question.id, "Off.", NOW)
    elif act == "delete":
        store.delete(question.id, NOW)
    lamp = ("Lamp", ("Lamp: yes.", "2026/s-1"), ("Lamp: no.", "2026/s-2", *more))
    write_conflicts(wiki, "diy/shed", lamp)
    assert [c.subject for c in sync(store, "full", wiki, NOW)] == ["Lamp"]
    if act != "delete":
        assert store.get(question.id).subject == "Heating"
    path = Path(store._con.execute("PRAGMA database_list").fetchone()["file"])
    reported = [c["subject"] for c in read_corrections(path, ("full",))]
    assert reported == ([] if act == "open" else ["Heating"])
    # the old one is missing from then on
    assert len(sync(store, "full", wiki, NEXT_DAY)) == 1
    assert store.judged("full") == []


@pytest.mark.parametrize(
    ("before", "after", "claim", "same"),
    [
        ("Heating the shed", "Warmth", "Heated, the shed stays dry; heating is on.", True),  # in the claims
        ("Heating the shed", "The shed", "Paint.", False),  # one of two is not more than half
        ("Port 80", "Which port", "80 it is.", True),
        ("Port 80", "Which port", "81 it is.", False),
        ("Oil", "Oil or gas", "Oil.", False),  # nothing significant: the same subject only
        ("Oil", "OIL", "Gas.", True),
        ("K\u00fcche streichen", "Streichen der Ku\u0308che", "Bald.", True),
    ],
)
def test_worded_anew_it_shares_more_than_half_of_its_words(
    store, wiki, before, after, claim, same
):
    write_conflicts(wiki, "diy/shed", (before, ("One.", "2026/s-1"), ("Two.", "2026/s-2")))
    search(store, wiki, found(1))
    write_conflicts(wiki, "diy/shed", (after, (claim, "2026/s-1"), ("Two.", "2026/s-2")))
    assert (sync(store, "full", wiki, NOW) == []) is same


def test_an_entry_that_was_left_out_is_known_by_its_sources_alone(store, wiki):
    write_conflicts(wiki, "diy/shed", THREE[0])
    search(store, wiki, found())
    write_conflicts(wiki, "diy/shed", THREE[2])
    assert sync(store, "full", wiki, NOW) == []


def test_likeness_counts_more_than_the_sources_of_one_that_was_left_out(store, wiki):
    write_conflicts(wiki, "diy/shed", *THREE[:2])
    search(store, wiki, found(2))
    (glue,) = store.questions(wiki="full")
    write_conflicts(wiki, "diy/shed", ("Which glue", *THREE[1][1:]))
    assert sync(store, "full", wiki, NOW) == []
    assert store.get(glue.id).subject == "Which glue"


SAME = json.loads((Path(__file__).parent / "fixtures/same-contradiction.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("act", ["answer", "delete"])
@pytest.mark.parametrize("case", SAME, ids=[case["name"] for case in SAME])
def test_the_rule_for_the_same_contradiction_is_spines(store, case, act):
    def conflict(subject, claims):
        made = (Claim(c["text"], tuple(Source(ref, ref, ref, day, "") for ref, day in c["sources"])) for c in claims)
        return Conflict("diy/shed", subject, tuple(made))

    note = case["note"]
    noted = conflict(note["subject"], [{"text": "x", "sources": [(ref, "") for ref in note["sources"]]}])
    id = store.add("Heat it?", "", [], now=NOW, wiki="full")
    store.judge("full", noted.marks, id, noted.data)
    moment = f"{note['day']}T12:00:00+00:00"
    store.answer(id, "Off.", moment) if act == "answer" else store.delete(id, moment)
    (judged,) = store.judged("full")
    assert (_fit(judged, conflict(**case["entry"])) is not None) is case["same"]


def reopened(store, wiki, act, day, *more):
    """Whether HEAT, decided on at the end of 10 September (UTC), is a new entry once a chat of `day`
    has joined it."""
    write_conflicts(wiki, "diy/shed", HEAT)
    search(store, wiki, found(1))
    (question,) = store.questions(wiki="full")
    moment = "2026-09-11T01:30:00+02:00"
    store.answer(question.id, "Off.", moment) if act == "answer" else store.delete(question.id, moment)
    write_chat(wiki, "s:9", date=day)
    more = [ref.format(question.id[2:]) for ref in more]
    write_conflicts(wiki, "diy/shed", (*HEAT, ("On again.", "2026/s-9", *more)))
    return len(sync(store, "full", wiki, "2026-09-12T10:00:00+02:00")) == 1


@pytest.mark.parametrize("act", ["answer", "delete"])
def test_a_newer_source_opens_a_settled_contradiction_again(store, wiki, act):
    assert reopened(store, wiki, act, "2026-09-11")
    # the same text as before is no reason not to ask
    assert search(store, wiki, found(1))[0].new == 1
    (question,) = (q for q in store.questions(wiki="full") if not q.answers)
    for now in ("2026-09-12T10:00:00+02:00", "2026-09-14T10:00:00+02:00"):
        assert sync(store, "full", wiki, now) == []
    assert [judged.question for judged in store.judged("full")] == [question.id]
    # settled again it stays settled
    store.answer(question.id, "On.", "2026-09-14T10:00:00+02:00")
    assert sync(store, "full", wiki, "2026-09-14T11:00:00+02:00") == []


@pytest.mark.parametrize("act", ["answer", "delete"])
def test_neither_a_source_of_the_same_day_nor_the_correction_itself_does(store, wiki, act):
    assert not reopened(store, wiki, act, "2026-09-10", "corrections/2026-09-11-colliculus-{}")


def test_an_open_question_keeps_its_entry_whatever_joins_it(store, wiki):
    write_conflicts(wiki, "diy/shed", HEAT)
    search(store, wiki, found(1))
    write_chat(wiki, "s:9", date="2026-12-01")
    write_conflicts(wiki, "diy/shed", (*HEAT, ("On again.", "2026/s-9")))
    assert sync(store, "full", wiki, NEXT_DAY) == []


def test_later_chats_that_agree_with_the_answer_do_not_ask_again_one_against_it_does(store, wiki):
    def look(day, against=(), agree=()):
        page = ("It is heated.", "@home/shed.md", *against)
        write_conflicts(wiki, "diy/shed", ("Heating the shed", page, ("It is not.", "2026/s-2", *agree)))
        return len(sync(store, "full", wiki, f"{day}T10:00:00+02:00"))

    # a page of a person: Spine keeps the entry, also against the user's answer
    write_conflicts(wiki, "diy/shed", ("Heating the shed", ("It is heated.", "@home/shed.md"), ("It is not.", "2026/s-2")))
    search(store, wiki, found(1))
    (question,) = store.questions(wiki="full")
    store.answer(question.id, "Not heated.", NOW)
    agree = [f"corrections/2026-09-10-colliculus-{question.id[2:]}"]
    assert look("2026-09-11", agree=agree) == 0
    for n in (12, 13, 14):
        write_chat(wiki, f"s:{n}", date=f"2026-09-{n}")
        agree.append(f"2026/s-{n}")
        assert look(f"2026-09-{n}", agree=agree) == 0
    write_chat(wiki, "s:15", date="2026-09-15")
    assert look("2026-09-15", against=["2026/s-15"], agree=agree) == 1


def test_beside_the_answer_a_newer_source_opens_what_was_deleted_afterwards(store, wiki):
    def look(day, *refs):
        write_conflicts(wiki, "diy/shed", ("Heating the shed", ("Heated.", "@home/shed.md"), ("Not.", "2026/s-2", *refs)))
        return len(sync(store, "full", wiki, f"{day}T10:00:00+02:00"))

    look("2026-09-10")
    search(store, wiki, found(1))
    (question,) = store.questions(wiki="full")
    store.answer(question.id, "Not heated.", NOW)
    ref = f"corrections/2026-09-10-colliculus-{question.id[2:]}"
    assert look("2026-09-11", ref) == 0
    # Spine keeps the entry then: a deletion says nothing a newer source could agree with
    store.delete(question.id, "2026-09-12T10:00:00+02:00")
    assert look("2026-09-12", ref) == 0
    write_chat(wiki, "s:14", date="2026-09-14")
    assert look("2026-09-14", ref, "2026/s-14") == 1
