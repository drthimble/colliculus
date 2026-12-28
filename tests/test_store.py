import os
import sqlite3
import time
from contextlib import closing

import pytest

from colliculus import store as module
from colliculus.chats import Chat
from colliculus.store import Store, clean_id

NOW = "2026-09-10T10:00:00+02:00"


def chat(n, date="2026-06-01", topics=("diy/drill/bits",), fingerprint="fp"):
    return Chat(
        f"s:{n}", "s", f"Chat {n}", date, tuple(topics), fingerprint, f"chats/2026/s-{n}.md", ()
    )


def recurring(store, *dates):
    return store.add(
        "Better drill?", "drilling", [chat(i, date) for i, date in enumerate(dates)], now=NOW
    )


def test_a_question_comes_back_as_it_was_stored(store):
    id = store.add("Better drill?", "drilling", [chat(2, "2026-07-01"), chat(1)], now=NOW)
    (question,) = store.questions()
    assert question == store.get(id)
    assert (question.text, question.about, question.state, question.parent, question.depth) == (
        "Better drill?", "drilling", "open", None, 1
    )  # fmt: skip
    assert [e.chat_id for e in question.evidence] == ["s:1", "s:2"]
    assert (question.asked_days, question.topic) == (("2026-06-01", "2026-07-01"), "diy/drill")
    assert (question.evidence[0].title, question.evidence[0].path) == (
        "Chat 1",
        "chats/2026/s-1.md",
    )


def test_when_questions_last_came_up_and_when_one_was_answered(store):
    assert (store.last_born(), store.last_answered()) == (None, None)
    later = "2026-09-11T10:00:00+02:00"
    old = store.add("a?", "", [chat(1)], now=NOW)
    new = [store.add(text, "", [chat(1)], now=later) for text in ("b?", "c?")]
    assert store.last_born() == (later, 2)
    store.answer(old, "Fine.", "2026-09-12T10:00:00+02:00")
    store.answer(new[0], "Fine too.", "2026-09-13T10:00:00+02:00")
    assert store.last_answered() == "2026-09-13T10:00:00+02:00"
    for id in new:
        store.delete(id, NOW)
    # nothing is kept of what was deleted
    assert (store.last_born(), store.last_answered()) == ((NOW, 1), "2026-09-12T10:00:00+02:00")


def test_ids_are_short_and_taken_as_people_write_them(store):
    id = store.add("a?", "", [chat(1)], now=NOW)
    assert id.startswith("q-") and len(id) == 6
    assert store.get(id.upper()) == store.get(id[2:]) == store.get(f" {id} ") == store.get(id)
    assert (clean_id("Q-7F3K"), clean_id("7f3k")) == ("q-7f3k", "q-7f3k")
    assert store.get("q-none") is None


def test_a_taken_id_is_drawn_again(store, monkeypatch):
    draws = iter(["q-aaaa", "q-aaaa", "q-bbbb"])
    monkeypatch.setattr(module, "_draw", lambda: next(draws))
    assert [store.add("a?", "", [chat(1)], now=NOW) for _ in range(2)] == ["q-aaaa", "q-bbbb"]


def test_three_days_make_a_question_recurring_three_chats_of_one_day_do_not(store):
    assert store.get(recurring(store, "2026-06-01", "2026-06-01", "2026-06-01")).recurring is False
    assert store.get(recurring(store, "2026-06-01", "2026-06-02", "2026-06-03")).recurring is True


def test_asking_again_adds_the_chat_once_and_keeps_the_text(store):
    id = recurring(store, "2026-06-01")
    assert store.ask_again(id, [chat(7, "2026-08-01"), chat(7, "2026-08-01")]) is True
    assert store.ask_again(id, [chat(7, "2026-08-01")]) is True
    question = store.get(id)
    assert (question.text, question.asked_days) == ("Better drill?", ("2026-06-01", "2026-08-01"))


def test_an_answered_question_is_done_and_its_followups_take_its_place(store):
    id = store.add("Which heater?", "greenhouse", [chat(1)], now=NOW)
    assert store.answer(id, "only for lemons", NOW) == []
    (pending,) = store.pending()
    assert (pending[0].id, pending[1].text) == (id, "only for lemons")
    ids = store.settle(
        pending[1].id, "Only lemons.", [("Frost-free?", "lemons"), ("Keep it?", "effort")], NOW
    )
    assert [q.id for q in store.questions()] == ids and store.pending() == []
    first = store.get(ids[0])
    assert (first.text, first.about, first.parent, first.depth) == ("Frost-free?", "lemons", id, 2)
    assert [e.chat_id for e in first.evidence] == ["s:1"]
    assert [(q.id, q.answers[0].result) for q in store.questions("done")] == [(id, "Only lemons.")]


def test_followups_from_the_talk_become_questions_at_once(store):
    id = store.add("Which heater?", "greenhouse", [chat(1)], now=NOW)
    ids = store.answer(id, "only for lemons", NOW, followups=("Frost-free?", " "))
    assert store.pending() == []
    (followup,) = store.questions()
    assert ids == [followup.id]
    assert (followup.text, followup.about, followup.parent) == ("Frost-free?", "greenhouse", id)
    assert store.get(id).answers[0].result == "only for lemons"


def test_an_often_asked_question_is_settled_with_its_answer_too(store):
    id = recurring(store, "2026-06-01", "2026-07-15", "2026-08-31")
    store.answer(id, "still fine", NOW)
    (followup,) = store.settle(store.pending()[0][1].id, "Still fine.", [("Bits?", "")], NOW)
    assert store.get(id).state == "done"
    # what it inherits is background, not a day on which the user asked it
    assert (store.get(followup).asked_days, store.get(followup).recurring) == ((), False)
    assert len(store.get(followup).evidence) == 3


@pytest.mark.parametrize("followups", [(), ("Which bits?",)])
def test_a_repeated_question_comes_back_so_many_days_after_each_answer(store, followups):
    id = recurring(store, "2026-06-01")
    assert store.repeat(id, 90) is True
    assert (store.get(id).every, store.get(id).hidden_until) == (90, None)
    store.answer(id, "fine", NOW, followups)
    assert store.get(id).hidden_until == "2026-12-09"
    # the run settles it days later: the answer's day counts
    for _, answer in store.pending():
        store.settle(answer.id, "Fine.", [], "2026-09-20T10:00:00+02:00")
    assert (store.get(id).state, store.get(id).hidden_until) == ("open", "2026-12-09")


@pytest.mark.parametrize("settled", [True, False])
def test_a_number_set_after_the_answer_brings_the_question_back(store, settled):
    id = recurring(store, "2026-06-01")
    store.answer(id, "fine", NOW)
    if settled:
        store.settle(store.pending()[0][1].id, "Fine.", [], NOW)
    store.repeat(id, 30)
    if not settled:
        store.settle(store.pending()[0][1].id, "Fine.", [], NOW)
    assert (store.get(id).state, store.get(id).hidden_until) == ("open", "2026-10-10")
    store.repeat(id, 10)
    assert store.get(id).hidden_until == "2026-09-20"
    store.repeat(id, 0)
    assert (store.get(id).state, store.get(id).hidden_until, store.get(id).every) == (
        "done",
        None,
        0,
    )


def test_a_number_taken_back_while_the_answer_waits_does_not_settle_the_question(store):
    id = recurring(store, "2026-06-01")
    store.repeat(id, 30)
    store.answer(id, "fine", NOW)
    store.repeat(id, 0)
    assert store.get(id).state == "open" and len(store.pending()) == 1  # the run still settles it
    store.settle(store.pending()[0][1].id, "Fine.", [], NOW)
    assert store.get(id).state == "done"


def test_the_same_number_again_and_a_question_without_an_answer_keep_what_was_put_off(store):
    id = recurring(store, "2026-06-01")
    store.later(id, "2026-09-24")
    store.repeat(id, 30)
    assert store.get(id).hidden_until == "2026-09-24"
    store.repeat(id, 0)
    assert (store.get(id).state, store.get(id).hidden_until) == ("open", "2026-09-24")
    store.repeat(id, 30)
    store.answer(id, "fine", NOW)
    store.later(id, "2026-12-24")
    store.repeat(id, 30)
    assert store.get(id).hidden_until == "2026-12-24"


def test_a_repeated_question_cannot_be_deleted(store):
    id = recurring(store, "2026-06-01")
    store.repeat(id, 30)
    assert store.delete(id, NOW) is None and store.get(id) is not None
    assert store.forget_missing(["s:9"]) == 0 and store.get(id) is not None
    store.repeat(id, 0)
    assert store.delete(id, NOW) == "Better drill?" and store.get(id) is None


def test_what_cannot_be_repeated(store):
    wiki = store.add("Heat it?", "", [chat(1)], now=NOW, wiki="garden")
    assert store.repeat(wiki, 30) is False and store.get(wiki).every == 0
    assert store.repeat("q-none", 30) is False
    id = recurring(store, "2026-06-01")
    for days in (-1, 366):
        with pytest.raises(ValueError):
            store.repeat(id, days)


def test_a_question_of_the_users_own_stays_without_a_chat(store):
    id, new = store.add_own("  Better   drill? ", "", 0, NOW)
    question = store.get(id)
    assert (new, question.text, question.own, question.every) == (True, "Better drill?", True, 0)
    assert store.forget_missing([]) == 0 and store.get(id) is not None
    # the same once more is no second one, but its number counts
    assert store.add_own("better drill?", "", 0, NOW) == (id, False)
    assert store.add_own("Better drill?", "", 60, NOW) == (id, False)
    assert store.get(id).every == 60 and store.get(id).own
    store.repeat(id, 0)
    assert store.get(id).own and store.delete(id, NOW) == "Better drill?"


def test_two_answers_before_a_run_are_both_kept(store):
    id = recurring(store, "2026-06-01", "2026-06-02", "2026-06-03")
    store.answer(id, "one", NOW)
    store.answer(id, "two", NOW)
    assert [answer.text for _, answer in store.pending()] == ["one", "two"]


def test_later_hides_and_offered_is_noted(store):
    id = recurring(store, "2026-06-01")
    assert store.later(id, "2026-09-24") is True
    store.offered([id, "q-gone"], NOW)
    assert (store.get(id).hidden_until, store.get(id).offered_at) == ("2026-09-24", NOW)


def test_deleting_leaves_nothing_of_the_question(store, tmp_path):
    id = store.add("secret drill?", "drilling", [chat(1)], now=NOW)
    store.answer(id, "secret answer", NOW, followups=("next?",))
    child = store.questions()[0].id
    assert store.delete(id, NOW) == "secret drill?"
    assert (store.get(id), store.delete(id, NOW), store.get(child).parent) == (None, None, None)
    rows = sqlite3.connect(tmp_path / "colliculus.db")
    dump = "\n".join(rows.iterdump())
    rows.close()
    assert "secret" not in dump and id not in dump


def test_a_result_for_a_deleted_question_changes_nothing(store):
    id = store.add("a?", "", [chat(1)], now=NOW)
    store.answer(id, "x", NOW)
    answer = store.pending()[0][1].id
    store.delete(id, NOW)
    assert store.ask_again(id, [chat(2)]) is False
    assert store.settle(answer, "x", [("b?", "")], NOW) == []
    assert store.answer(id, "x", NOW) is None
    assert store.later(id, "2026-10-01") is False
    assert store.questions() == []


def test_a_changed_chat_waits_again_a_rewritten_summary_does_not(store):
    store.notice([chat(1), chat(2)], "2026-09-01T00:00:00+02:00")
    store.notice([chat(1)], "2026-09-05T00:00:00+02:00")
    assert store.waiting() == {
        "s:1": "2026-09-01T00:00:00+02:00",
        "s:2": "2026-09-01T00:00:00+02:00",
    }
    store.mark_read([chat(1), chat(2)])
    store.notice([chat(1)], NOW)
    assert store.waiting() == {}
    store.notice([chat(1, fingerprint="grown")], NOW)
    assert store.waiting() == {"s:1": NOW}


def test_forget_missing_drops_evidence_and_a_question_without_any(store):
    lost = store.add("a?", "", [chat(1)], now=NOW)
    partly = store.add("b?", "", [chat(1), chat(2)], now=NOW)
    answered = store.add("c?", "", [chat(1)], now=NOW)
    store.answer(answered, "x", NOW, followups=("d?",))
    store.notice([chat(1), chat(2)], NOW)
    assert store.forget_missing({"s:2"}) == 1
    assert store.get(lost) is None
    assert [e.chat_id for e in store.get(partly).evidence] == ["s:2"]
    assert store.get(answered) is not None and [q.text for q in store.questions()] == ["b?", "d?"]
    assert list(store.waiting()) == ["s:2"]


def test_a_failing_transaction_changes_nothing(store):
    with pytest.raises(ZeroDivisionError), store.transaction():
        store.add("a?", "", [chat(1)], now=NOW)
        store.mark_read([chat(1)])
        1 / 0  # noqa: B018
    assert store.questions() == []
    store.add("b?", "", [chat(1)], now=NOW)
    assert len(store.questions()) == 1


def test_reactions_and_meta(store):
    store.react("delete", "a?", NOW)
    store.react("later", "b?", NOW)
    first, second = store.reactions()
    assert (first[1:], second[1:]) == (("delete", "a?"), ("later", "b?"))
    store.drop_reactions(first[0])
    assert store.reactions() == [second]
    assert store.get_meta("x") is None
    store.set_meta("x", "1")
    store.set_meta("x", "2")
    assert store.get_meta("x") == "2"


def test_what_is_stored_survives_a_restart(tmp_path):
    for _ in range(2):
        store = Store(tmp_path / "colliculus.db")
        store.add("a?", "", [chat(1)], now=NOW)
        store.close()
    store = Store(tmp_path / "colliculus.db")
    assert len(store.questions()) == 2
    store.close()


def test_an_answer_is_settled_only_once(store):
    id = store.add("a?", "", [chat(1)], now=NOW)
    store.answer(id, "x", NOW)
    answer = store.pending()[0][1].id
    assert len(store.settle(answer, "x", [("b?", "")], NOW)) == 1
    assert store.settle(answer, "x", [("b?", "")], NOW) == [] and len(store.questions()) == 1


def test_a_deleted_text_is_gone_from_the_files_at_once(store, tmp_path):
    id = store.add("Uniquely secret?", "", [chat(1)], now=NOW)
    store.delete(id, NOW)
    assert not [f.name for f in tmp_path.iterdir() if b"Uniquely secret" in f.read_bytes()]


def test_background_is_no_day_on_which_it_was_asked(store):
    id = store.add("a?", "", [chat(1)], now=NOW)
    store.mention(id, [chat(2, "2026-08-01"), chat(1)])
    assert store.get(id).asked_days == ("2026-06-01",) and len(store.get(id).evidence) == 2


def test_a_commit_that_fails_does_not_block_the_store(store, monkeypatch):
    class Full:
        """The connection, whose next COMMIT finds the disk full."""

        def __init__(self, con):
            self.con, self.failed = con, False

        def execute(self, sql, *args):
            if sql == "COMMIT" and not self.failed:
                self.failed = True
                raise sqlite3.OperationalError("disk full")
            return self.con.execute(sql, *args)

        def __getattr__(self, name):
            return getattr(self.con, name)

    monkeypatch.setattr(store, "_con", Full(store._con))
    with pytest.raises(sqlite3.OperationalError, match="disk full"):
        store.set_meta("a", "1")
    assert store.get_meta("a") is None
    store.set_meta("a", "2")
    assert store.get_meta("a") == "2"


def test_what_goes_with_its_chats_or_was_taken_note_of_is_gone_from_the_files_too(store, tmp_path):
    def files():
        return b"".join(path.read_bytes() for path in tmp_path.glob("colliculus.db*"))

    store.add("Uniquely worded?", "", [chat(1)], now=NOW)
    assert b"Uniquely worded" in files()
    store.forget_missing([])
    assert b"Uniquely worded" not in files()
    store.react("later", "Peculiar text?", NOW)
    store.drop_reactions(store.reactions()[-1][0])
    assert b"Peculiar text" not in files()
    id = store.add("b?", "", [chat(2)], now=NOW, wiki="full")
    store.forget_sources("full", lambda path: False)
    assert store.get(id).evidence == () and b"Chat 2" not in files()


def test_a_followup_stays_without_its_chats_and_its_parent(store):
    parent = store.add("Which heater?", "", [chat(1)], now=NOW)
    (id,) = store.answer(parent, "Lemons.", NOW, ("Frost-free?",))
    store.delete(parent, NOW)
    store.forget_missing([])
    assert store.get(id) is not None


def test_a_full_database_does_not_block_the_store(store):
    # SQLite has rolled back by itself then
    pages = store._con.execute("PRAGMA page_count").fetchone()[0]
    store._con.execute(f"PRAGMA max_page_count = {pages}")
    with pytest.raises(sqlite3.OperationalError, match="full"):
        store.set_meta("a", "x" * 1_000_000)
    assert store.get_meta("a") is None
    store._con.execute("PRAGMA max_page_count = 1000000")
    store.set_meta("a", "1")
    assert store.get_meta("a") == "1"


def test_a_deletion_does_not_wait_for_a_reader_and_leaves_the_log_after_it(store, tmp_path):
    def log():
        return (tmp_path / "colliculus.db-wal").read_bytes()

    id = store.add("Uniquely worded?", "", [], now=NOW)
    with closing(sqlite3.connect(tmp_path / "colliculus.db", isolation_level=None)) as reader:
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM question").fetchall()
        start = time.monotonic()
        assert store.delete(id, NOW) == "Uniquely worded?"
        assert store.questions() == []
        assert time.monotonic() - start < 2  # SQLite would wait five seconds each time
        assert b"Uniquely worded" in log()
    assert store.questions() == [] and b"Uniquely worded" not in log()


def test_a_log_that_cannot_be_emptied_is_no_failed_deletion(store, tmp_path, monkeypatch):
    class Failing:
        def __init__(self, con):
            self.con = con

        def execute(self, sql, *args):
            if "wal_checkpoint" in sql:
                raise sqlite3.OperationalError("disk I/O error")
            return self.con.execute(sql, *args)

        def __getattr__(self, name):
            return getattr(self.con, name)

    id = store.add("Uniquely worded?", "", [], now=NOW)
    with monkeypatch.context() as patch:
        patch.setattr(store, "_con", Failing(store._con))
        assert store.delete(id, NOW) == "Uniquely worded?"
    assert store.get(id) is None
    assert b"Uniquely worded" not in (tmp_path / "colliculus.db-wal").read_bytes()


@pytest.mark.skipif(os.name == "nt", reason="POSIX modes")
def test_a_new_database_is_the_users_alone_and_one_that_is_there_keeps_its_mode(tmp_path):
    path = tmp_path / "x.db"
    before = os.umask(0o022)
    try:
        for mode in (0o600, 0o640):
            with closing(Store(path)):
                assert path.stat().st_mode & 0o777 == mode
            path.chmod(0o640)
    finally:
        os.umask(before)
