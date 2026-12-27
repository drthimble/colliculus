from colliculus.core import recurring
from colliculus.core.chats import Chat
from colliculus.core.llm import LlmError, Tally
from colliculus.core.recurring import find_recurring
from fakes import FakeModel

NOW = "2026-09-10T10:00:00+02:00"
LATER = "2026-10-10T10:00:00+02:00"
DAYS = ("2026-06-01", "2026-07-01", "2026-08-01", "2026-09-01")


def chat(n, date, asked=("Is drill X better?",), topics=("diy/drill",)):
    return Chat(f"s:{n}", "s", f"Chat {n}", date, tuple(topics), "fp", f"chats/2026/s-{n}.md", asked)


CHATS = [chat(n, day) for n, day in enumerate(DAYS, 1)]


def found(*numbers, question="Better drill by now?", id=""):
    return {"questions": [{"id": id, "question": question, "about": "drilling", "chats": [str(n) for n in numbers]}]}


def scan(store, model, chats=CHATS, now=NOW):
    store.notice(chats, now)
    return find_recurring(store, model, chats, never="", taste="", language="German", now=now, tally=Tally())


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
    assert scan(store, FakeModel(found(2, 3, 4, question="Which drill is best?")), now=LATER).new == 0
    assert [q.text for q in store.questions()] == ["Better drill by now?"]


def test_a_deleted_question_does_not_come_back_from_old_chats_only(store):
    scan(store, FakeModel(found(1, 2, 3)))
    store.delete(store.questions()[0].id)
    assert scan(store, FakeModel(found(1, 2, 3, 4)), now=LATER).new == 0
    newer = [*CHATS, chat(5, "2026-08-15")]  # an old chat that Spine imported only now counts as new
    assert scan(store, FakeModel(found(1, 2, 3)), newer, now="2026-11-10T10:00:00+01:00").new == 0
    store.set_meta("recurring_at", LATER)
    assert scan(store, FakeModel(found(1, 2, 4)), newer, now="2026-12-10T10:00:00+01:00").new == 1  # 4: chat 5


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


def test_a_failed_packet_keeps_the_others_and_the_scan_stays_due(store, monkeypatch):
    monkeypatch.setattr(recurring, "PACKET", 250)
    outcome = scan(store, FakeModel(found(1, 2, 3), LlmError("down"), found(1)), CHATS * 1 + [chat(n, "2026-09-02") for n in range(5, 12)])
    assert (outcome.new, outcome.errors[:1]) == (1, ["down"])
    assert store.get_meta("recurring_at") is None


def test_a_later_packet_sees_the_finds_of_an_earlier_one(store, monkeypatch):
    monkeypatch.setattr(recurring, "PACKET", 210)
    model = FakeModel(found(1, 2, 3), {"questions": []}, {"questions": []}, {"questions": []})
    scan(store, model, CHATS + [chat(n, "2026-09-02") for n in range(5, 8)])
    assert "Better drill by now?" not in model.calls[0][1]
    assert "Better drill by now?" in model.calls[1][1]
