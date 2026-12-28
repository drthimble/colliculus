from dataclasses import replace

from colliculus.chats import Chat
from colliculus.choose import activity, candidates, ranked
from colliculus.store import Answer, Evidence, Question

TODAY = "2026-09-10"


def question(id, days=("2026-09-01",), topic="diy/drill", **changes):
    evidence = tuple(Evidence(f"{id}:{day}", day, "T", "p", (topic,), True) for day in days)
    made = Question(
        id, f"{id}?", "", "open", None, 1, f"{max(days)}T10:00:00+02:00", None, None, evidence, ()
    )
    return replace(made, **changes)


def ids(questions):
    return [q.id for q in questions]


def chat(n, date, topic):
    return Chat(f"s:{n}", "s", "T", date, (topic,), "fp", "p", ())


def test_often_asked_beats_fresh_and_untouched_ones_sink():
    often = question(
        "often", ("2026-03-01", "2026-04-01", "2026-05-01", "2026-06-01", "2026-07-01")
    )
    fresh, old = question("fresh"), question("old", ("2026-01-01",))
    assert ids(ranked([old, fresh, often], {}, TODAY)) == ["often", "fresh", "old"]


def test_a_busy_topic_lifts_its_questions():
    a, b = question("a", topic="diy/fence"), question("b", topic="garden/tomato")
    assert ids(ranked([a, b], {"garden/tomato": 25}, TODAY)) == ["b", "a"]


def test_a_followup_is_as_fresh_as_the_day_it_was_made():
    follow = question(
        "follow", ("2026-01-01",), parent="q-old1", created="2026-09-09T10:00:00+02:00"
    )
    assert ids(ranked([question("old", ("2026-01-01",)), follow], {}, TODAY)) == ["follow", "old"]


def test_a_followup_counts_as_much_as_a_question_asked_twice():
    follow = question("follow", (TODAY,), parent="q-old1", evidence=())
    assert ids(
        ranked(
            [
                question("once", (TODAY,)),
                follow,
                question("thrice", ("2026-09-08", "2026-09-09", TODAY)),
            ],
            {},
            TODAY,
        )
    ) == [
        "thrice",
        "follow",
        "once",
    ]


def test_hidden_ones_are_left_out_and_just_offered_ones_come_last():
    now = "2026-09-10T09:00:00+02:00"
    asked = [
        question("hidden", hidden_until="2026-09-11"),
        question("back", ("2026-08-01",), hidden_until="2026-09-10"),
        question("offered", ("2026-08-01", "2026-09-01"), offered_at=now),
        question("offered_long_ago", offered_at="2026-09-01T09:00:00+02:00"),
    ]
    assert ids(ranked(asked, {}, TODAY)) == ["offered_long_ago", "back", "offered"]


def test_no_two_of_one_topic_in_a_row_while_there_are_others():
    asked = [question(f"d{n}") for n in range(4)] + [
        question("t", topic="garden/tomato"),
        question("f", topic="diy/fence"),
    ]
    chosen = ids(candidates(asked, {}, TODAY, count=2))
    assert len(chosen) == 6 and chosen[0].startswith("d")
    assert {chosen[1], chosen[3]} == {"t", "f"}


def test_a_few_more_than_wanted_and_never_more_than_nine():
    asked = [question(f"q{n}") for n in range(20)]
    assert [len(candidates(asked, {}, TODAY, count=n)) for n in (1, 2, 9, 50)] == [5, 6, 9, 9]
    assert candidates([], {}, TODAY, count=1) == []


def test_a_topic_wanted_is_found_in_topic_and_text():
    asked = [
        question("a"),
        question("b", topic="garden/tomato"),
        question("c", topic="", text="Which DRILL?"),
    ]
    assert set(ids(candidates(asked, {}, TODAY, count=1, topic="drill"))) == {"a", "c"}


def test_activity_counts_the_chats_of_the_last_90_days():
    chats = [
        chat(1, "2026-09-01", "diy/drill/bits"),
        chat(2, "2026-07-01", "diy/drill"),
        chat(3, "2026-01-01", "diy/drill"),
    ]
    assert activity([*chats, chat(4, "2026-09-01", "garden/x")], TODAY) == {
        "diy/drill": 2,
        "garden/x": 1,
    }


def test_asked_four_times_beats_a_new_one_even_on_the_busiest_topic():
    old = ("2025-04-01", "2025-05-01", "2025-06-01", "2025-07-01")
    asked = [question("new", ("2026-09-09",)), question("four", old, "garden/fence")]
    assert ids(ranked(asked, {"diy/drill": 500}, TODAY)) == ["four", "new"]


def test_one_area_does_not_fill_the_top_alone():
    asked = [question(f"d{n}", ("2026-08-01", "2026-09-01"), f"diy/{n}") for n in range(6)]
    order = ids(ranked([*asked, question("g", ("2026-09-01",), "garden/fence")], {}, TODAY))
    assert "g" in order[1:4]


def test_what_was_just_answered_is_not_asked_again():
    waiting = question("answered", answers=(Answer(1, TODAY, "x", "", False),))
    settled = question("recurring", answers=(Answer(2, TODAY, "x", "x", True),))
    assert ids(ranked([waiting, settled], {}, TODAY)) == ["recurring"]


def test_a_followup_does_not_sink_because_the_user_asks_it():
    asked = question("asked", (TODAY,), parent="q-old1", created=f"{TODAY}T10:00:00+02:00")
    quiet = question(
        "quiet", (TODAY,), parent="q-old1", created=f"{TODAY}T10:00:00+02:00", evidence=()
    )
    assert ids(ranked([quiet, asked], {}, TODAY)) == ["asked", "quiet"]


def test_what_the_user_entered_or_has_repeated_stands_with_the_often_asked():
    twice = question("twice", ("2026-09-09", TODAY))
    own = question("own", ("2026-01-01",), own=True, evidence=())
    # it is as fresh as the day it came back
    back = question("back", ("2026-01-01",), every=90, hidden_until=TODAY)
    assert ids(ranked([twice, own, back], {}, TODAY)) == ["back", "own", "twice"]
