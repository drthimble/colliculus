from colliculus import recurring
from colliculus.chats import Chat
from colliculus.llm import InvalidAnswer, LLMTally, Unreachable
from colliculus.recurring import find_recurring
from colliculus.taste import Taste
from tests.fakes import FakeModel

NOW = "2026-09-10T10:00:00+02:00"
LATER = "2026-10-10T10:00:00+02:00"
DAYS = ("2026-06-01", "2026-07-01", "2026-08-01", "2026-09-01")


def chat(n, date, asked=("Is drill X better?",), topics=("diy/drill",)):
    return Chat(
        f"s:{n}", "s", f"Chat {n}", date, tuple(topics), "fp", f"chats/2026/s-{n}.md", asked
    )


CHATS = [chat(n, day) for n, day in enumerate(DAYS, 1)]


def found(*numbers, question="Better drill by now?", id=""):
    return {
        "questions": [
            {
                "id": id,
                "question": question,
                "about": "drilling",
                "chats": [str(n) for n in numbers],
            }
        ]
    }


NONE = {"questions": []}


def scan(store, model, chats=CHATS, now=NOW, likes=lambda: Taste("", "", ())):
    store.notice(chats, now)
    return find_recurring(
        store, model, chats, likes=likes, language="German", now=now, tally=LLMTally()
    )


def test_a_find_needs_three_days(store):
    two_days = [chat(7, "2026-06-01"), chat(8, "2026-06-01"), chat(9, "2026-06-02")]
    assert scan(store, FakeModel(found(1, 2, 3)), two_days).new == 0
    assert scan(store, FakeModel(found(1, 2, 3)), now=LATER).new == 1
    (question,) = store.questions()
    assert (question.text, question.recurring) == ("Better drill by now?", True)


def test_chats_without_a_question_are_not_sent(store):
    model = FakeModel(found(1, 2, 3))
    scan(store, model, [*CHATS, chat(8, "2026-08-08", ()), chat(9, "2026-08-09", None)])
    system, user = model.calls[0]
    assert "German" in system and "Chat 4" in user
    assert "Chat 8" not in user and "Chat 9" not in user


def test_no_chat_with_a_question_makes_no_call(store):
    assert scan(store, FakeModel(), [chat(8, "2026-08-08", ())]).new == 0
    assert store.get_meta("recurring_at") == NOW


def test_a_known_question_gets_the_new_chats_and_keeps_its_text(store):
    scan(store, FakeModel(found(1, 2, 3)))
    id = store.questions()[0].id
    model = FakeModel(found(1, 2, 3, 4, question="Another text?", id=id))
    outcome = scan(store, model, now=LATER)
    (question,) = store.questions()
    assert (outcome.new, outcome.again) == (0, 1)
    assert (question.text, len(question.asked_days)) == ("Better drill by now?", 4)
    assert f"[{id}] Better drill by now?" in model.calls[0][1]


def test_the_same_chats_under_another_text_are_no_second_question(store):
    scan(store, FakeModel(found(1, 2, 3)))
    assert (
        scan(store, FakeModel(found(2, 3, 4, question="Which drill is best?")), now=LATER).new == 0
    )
    assert [q.text for q in store.questions()] == ["Better drill by now?"]


def test_a_deleted_question_does_not_come_back_from_old_chats_only(store):
    scan(store, FakeModel(found(1, 2, 3)))
    store.delete(store.questions()[0].id, NOW)
    assert scan(store, FakeModel(found(1, 2, 3, 4)), now=LATER).new == 0
    # an old chat that Spine imported only now counts as new
    newer = [*CHATS, chat(5, "2026-08-15")]
    assert scan(store, FakeModel(found(1, 2, 3)), newer, now="2026-11-10T10:00:00+01:00").new == 0
    store.set_meta("recurring_at", LATER)
    # 4: chat 5
    assert scan(store, FakeModel(found(1, 2, 4)), newer, now="2026-12-10T10:00:00+01:00").new == 1


def test_unknown_and_double_numbers_and_an_empty_text_are_dropped(store):
    reply = {
        "questions": [
            {"id": "", "question": "A?", "about": "", "chats": ["1", "#1", "99", "x"]},
            {"id": "", "question": " ", "about": "", "chats": ["1", "2", "3"]},
            {"id": "q-none", "question": "B?", "about": "", "chats": ["#1", "[2]", "3"]},
        ]
    }
    assert scan(store, FakeModel(reply)).new == 1
    assert [q.text for q in store.questions()] == ["B?"]


MANY = CHATS + [chat(n, "2026-09-02") for n in range(5, 12)]


def test_an_endpoint_that_is_down_ends_the_search_and_the_next_one_goes_on_from_there(
    store, monkeypatch
):
    monkeypatch.setattr(recurring, "PACKET", 250)
    outcome = scan(store, FakeModel(found(1, 2, 3), Unreachable("down")), MANY)
    assert (outcome.new, outcome.errors, store.get_meta("recurring_at")) == (1, ["down"], None)
    store.delete(store.questions()[0].id, NOW)
    model = FakeModel(*[NONE] * 5)
    scan(store, model, MANY, now=LATER)
    # done, so what was deleted does not come back
    assert "Chat 1 " not in "".join(user for _, user in model.calls)
    assert store.get_meta("recurring_at") == LATER and store.questions() == []


def test_a_packet_the_model_cannot_answer_is_tried_in_halves_and_then_left(store):
    bad = InvalidAnswer("no valid answer")
    model = FakeModel(bad, found(1, 2, 3, question="A?"), found(6, 7, 8, question="B?"))
    days = [chat(n, f"2026-0{n}-01") for n in range(1, 9)]
    assert scan(store, model, days).errors == [] and len(model.calls) == 3
    model = FakeModel(*[bad] * 7)
    outcome = scan(store, model, days, now=LATER)
    assert outcome.errors == ["no valid answer"] * 4 and store.get_meta("recurring_at") == LATER


def test_a_question_deleted_during_the_call_does_not_come_back(store):
    scan(store, FakeModel(found(1, 2, 3)))
    id = store.questions()[0].id

    def reply(system, user):
        store.delete(id, NOW)
        return found(1, 2, 3, 4, id=id)

    newer = [*CHATS, chat(9, "2026-09-05")]
    assert scan(store, FakeModel(reply), newer, now=LATER).new == 0
    assert store.questions() == []


def test_never_again_said_during_the_search_holds_at_once(store, monkeypatch):
    monkeypatch.setattr(recurring, "PACKET", 250)
    never = []
    likes = lambda: Taste("", "", tuple(never))

    def first(system, user):
        never.append("Better drill, by now?")
        return found(1, 2, 3)

    model = FakeModel(first, *[NONE] * 5)
    assert scan(store, model, MANY, likes=likes).new == 0
    assert "Better drill, by now?" in model.calls[1][0]


def test_a_later_packet_sees_the_finds_of_an_earlier_one(store, monkeypatch):
    monkeypatch.setattr(recurring, "PACKET", 210)
    model = FakeModel(found(1, 2, 3), {"questions": []}, {"questions": []}, {"questions": []})
    scan(store, model, CHATS + [chat(n, "2026-09-02") for n in range(5, 8)])
    assert "Better drill by now?" not in model.calls[0][1]
    assert "Better drill by now?" in model.calls[1][1]


def test_a_settled_question_does_not_come_back_from_the_search(store):
    scan(store, FakeModel(found(1, 2, 3)))
    id = store.questions()[0].id
    store.answer(id, "The old one is fine.", NOW)
    store.settle(store.pending()[0][1].id, "The old one is fine.", [], NOW)
    newer = [*CHATS, chat(5, "2026-10-05")]
    for reply in (found(1, 2, 3, 5, id=id), found(1, 2, 3, 5, question="Which drill is best?")):
        model = FakeModel(reply)
        outcome = scan(store, model, newer, now=LATER)
        assert (outcome.new, outcome.again) == (0, 0)
        assert "Better drill by now?" in model.calls[0][1]
        store.set_meta("recurring_at", NOW)
    assert store.questions() == [] and store.get(id).state == "done"


def test_the_talk_about_a_question_does_not_count_as_asked_again(store):
    scan(store, FakeModel(found(1, 2, 3)))
    id = store.questions()[0].id
    store.repeat(id, 30)
    store.answer(id, "The old one is fine.", "2026-09-10T23:30:00+02:00")
    store.settle(store.pending()[0][1].id, "The old one is fine.", [], NOW)
    talk, noted, new = chat(5, "2026-09-11"), chat(6, "2026-09-05"), chat(7, "2026-10-05")
    store.mention(id, [noted])
    # nothing but the talk and what is noted already: not asked again
    outcome = scan(store, FakeModel(found(1, 2, 3, 4, 5, id=id)), [*CHATS[:3], noted, talk], now=LATER)
    assert (outcome.again, len(store.get(id).asked_days)) == (0, 3)
    chats = [*CHATS[:3], noted, talk, new]
    outcome = scan(store, FakeModel(found(1, 2, 3, 4, 5, 6, id=id)), chats, now=LATER)
    assert (outcome.again, store.get(id).asked_days) == (1, (*DAYS[:3], "2026-10-05"))
