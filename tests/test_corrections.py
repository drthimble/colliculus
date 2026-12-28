"""colliculus.corrections: what became of the questions from contradictions, for Spine to fetch, until
the entry has left its page."""

import json

import pytest

from colliculus.contradictions import sync
from colliculus.corrections import read_corrections
from colliculus.store import Store
from tests.wiki_helpers import ask_about_shed, write_chat, write_conflicts

NOW = "2026-09-10T10:00:00+02:00"
LATER = "2026-09-12T10:00:00+02:00"
HEAT = ("Heating", ("It stays at 15 degrees.", "2026/s-1"), ("No heating.", "2026/s-2", "2026/s-1"))


@pytest.fixture
def wiki(tmp_path):
    folder = tmp_path / "full"
    for n in (1, 2, 3):
        write_chat(folder, f"s:{n}", date=f"2026-0{n}-01", title=f"Chat {n}")
    write_conflicts(folder, "home/diy/shed", HEAT)
    return folder


@pytest.fixture
def id(store, wiki):
    return ask_about_shed(store, "full", wiki, NOW)


@pytest.fixture
def reported(tmp_path):
    return lambda *wikis: read_corrections(tmp_path / "colliculus.db", wikis or ("full",))


@pytest.fixture
def entry(wiki):
    return lambda id, date, text, **others: _entry(wiki, id, date, text) | others


def _entry(wiki, id, date, text):
    return {
        "id": id,
        "wiki": "full",
        "repo": str(wiki.resolve()),
        "topic": "home/diy/shed",
        "subject": "Heating",
        "sources": ["2026/s-1", "2026/s-2"],
        "date": date,
        "text": text,
    }


def as_before(store, *, table=True):
    """Bring the database into the form the version before the reports left it in."""
    if table:
        store._con.execute("DROP TABLE correction")
        store._con.execute("DROP TABLE look")
    for row in store._con.execute("SELECT id, data FROM conflict WHERE data <> ''").fetchall():
        data = json.loads(row["data"])
        del data["topic"], data["sources"]
        store._con.execute("UPDATE conflict SET data = ? WHERE id = ?", (json.dumps(data), row["id"]))


def test_an_answer_is_reported_as_the_agent_said_it(store, id, reported, entry):
    assert reported() == []
    (followup,) = store.answer(id, "Off „for good“.", NOW, ["Where does the glue go?"])
    assert reported() == [entry(id, NOW, "Off „for good“.")]
    store.answer(followup, "Into the cellar.", LATER)
    store.settle(store.pending()[0][1].id, "Cellar.", [], LATER)
    store.delete(followup, LATER)
    assert reported() == [entry(id, NOW, "Off „for good“.")]


def test_a_second_answer_takes_the_place_of_the_first(store, id, reported, entry):
    store.answer(id, "Off.", NOW)
    store.answer(id, "On.", LATER)
    assert reported() == [entry(id, LATER, "On.")]


def test_a_deleted_question_is_reported_without_text(store, id, reported, entry):
    store.delete(id, NOW)
    assert reported() == [entry(id, NOW, None)]


def test_deleting_an_answered_question_takes_its_text_at_once(store, id, reported, entry, tmp_path):
    store.answer(id, "Uniquely off.", NOW)
    store.delete(id, LATER)
    assert reported() == [entry(id, LATER, None)]
    assert not [f for f in tmp_path.glob("colliculus.db*") if b"Uniquely off" in f.read_bytes()]


def test_later_and_other_questions_are_not_reported(store, id, reported):
    store.later(id, "2026-10-01")
    other = store.add("a?", "", [], now=NOW)
    store.answer(other, "x", NOW)
    store.delete(other, NOW)
    assert reported() == []


@pytest.mark.parametrize("act", ["answer", "delete"])
def test_it_is_reported_until_the_entry_has_left_its_page(store, wiki, id, reported, entry, act):
    store.answer(id, "Off.", NOW) if act == "answer" else store.delete(id, NOW)
    # worded anew it is the same entry, reported as the page has it now
    write_conflicts(
        wiki, "home/diy/shed", ("Heating it", ("15.", "2026/s-1"), ("None.", "2026/s-2", "2026/s-3"))
    )
    sync(store, "full", wiki, NOW)
    text = "Off." if act == "answer" else None
    sources = ["2026/s-1", "2026/s-2", "2026/s-3"]
    assert reported() == [entry(id, NOW, text, subject="Heating it", sources=sources)]
    write_conflicts(wiki, "home/diy/shed")
    sync(store, "full", wiki, NOW)
    assert len(reported()) == 1  # Spine may be rebuilding the page
    sync(store, "full", wiki, LATER)
    assert reported() == []
    assert store._con.execute("SELECT COUNT(*) FROM correction").fetchone()[0] == 0


def test_an_entry_that_leaves_before_anything_was_said_is_not_reported(store, wiki, id, reported):
    write_conflicts(wiki, "home/diy/shed")
    for now in (NOW, LATER):
        sync(store, "full", wiki, now)
    assert store.get(id) is None and reported() == []


def test_only_the_wikis_named(store, id, reported):
    store.delete(id, NOW)
    assert reported("other") == [] and len(reported("other", "full")) == 1


def test_an_answer_from_before_is_reported_after_the_next_sync(store, wiki, id, reported, entry, tmp_path):
    store.answer(id, "Off.", NOW)
    store.settle(store.pending()[0][1].id, "The result as the model put it.", [], LATER)
    as_before(store)
    assert reported() == []  # nor does the missing table matter
    store.close()
    store = Store(tmp_path / "colliculus.db")
    assert reported() == []
    for _ in range(2):
        sync(store, "full", wiki, NOW)
        assert reported() == [entry(id, NOW, "Off.")]
    store.close()


@pytest.mark.parametrize("act", ["answer", "delete"])
def test_a_row_from_before_is_reported_once_its_entry_is_read_again(store, wiki, id, reported, entry, act):
    as_before(store, table=False)
    store.answer(id, "Off.", NOW) if act == "answer" else store.delete(id, NOW)
    assert reported() == []
    sync(store, "full", wiki, NOW)
    assert reported() == [entry(id, NOW, "Off." if act == "answer" else None)]


def test_a_question_deleted_before_is_not_known_any_more(store, wiki, id, reported):
    store.delete(id, NOW)
    store._con.execute("DELETE FROM correction")
    sync(store, "full", wiki, NOW)
    assert reported() == []


def test_the_id_of_a_reported_question_is_not_given_again(store, id, monkeypatch):
    store.delete(id, NOW)
    draws = iter([id, "q-bbbb"])
    monkeypatch.setattr("colliculus.store._draw", lambda: next(draws))
    assert store.add("b?", "", [], now=NOW) == "q-bbbb"


def test_reading_creates_nothing_whether_the_app_runs_or_not(store, id, reported, tmp_path):
    def files():
        return sorted(path.name for path in tmp_path.iterdir())

    store.delete(id, NOW)
    before = files()
    assert len(reported()) == 1 and files() == before
    store.close()
    before = files()
    assert "colliculus.db-wal" not in before
    assert len(reported()) == 1 and files() == before
    assert read_corrections(tmp_path / "none.db", ("full",)) == [] and files() == before


def test_what_takes_the_place_of_a_report_has_a_later_date(store, id, reported):
    store.answer(id, "Off.", "2026-09-10T10:00:00.700000+02:00")
    store.answer(id, "On.", "2026-09-10T10:00:00.900000+02:00")
    assert (reported()[0]["date"], reported()[0]["text"]) == ("2026-09-10T10:00:01.700000+02:00", "On.")
    store.delete(id, "2026-09-10T08:00:00+01:00")  # the clock went back
    assert (reported()[0]["date"], reported()[0]["text"]) == ("2026-09-10T10:00:02.700000+02:00", None)


def test_a_database_from_before_the_folders_loses_nothing(store, wiki, id, reported, entry):
    store.answer(id, "Off.", NOW)
    store._con.execute("DELETE FROM meta")
    assert reported() == [entry(id, NOW, "Off.", repo="")]
    sync(store, "full", wiki, NOW)
    assert reported() == [entry(id, NOW, "Off.")]


@pytest.mark.parametrize("act", ["open", "answer", "delete"])
def test_another_wiki_under_the_same_name_drops_what_was_judged(store, wiki, id, reported, tmp_path, act):
    if act != "open":
        store.answer(id, "Off.", NOW) if act == "answer" else store.delete(id, NOW)
    other = tmp_path / "other"
    write_conflicts(other, "home/diy/shed", HEAT)  # alike, but nobody was asked about it there
    assert len(sync(store, "full", other, NOW)) == 1
    assert reported() == [] and store.judged("full") == []
    assert (store.get(id) is None) is (act != "answer")  # an answered one stays, as always
    assert len(sync(store, "full", wiki, NOW)) == 1  # and back: judged anew


def test_the_same_wiki_by_another_way_is_no_other_one(store, wiki, id, reported):
    store.answer(id, "Off.", NOW)
    sync(store, "full", wiki / "chats" / "..", NOW)
    assert len(reported()) == 1
