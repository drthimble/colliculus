import json
import logging
import threading
from datetime import datetime, timedelta

import httpx2
import pytest

from colliculus.config import load_config
from colliculus.llm import Model, Unreachable
from colliculus.runner import Busy, Runner
from colliculus.spine import SpineError
from colliculus.taste import never_again, read_taste, write_taste
from tests.fakes import FakeModel
from tests.wiki_helpers import write_chat, write_conflicts

NOW = datetime.fromisoformat("2026-09-10T10:00:00+02:00")
NONE = {"questions": []}
NO_NEWS = {"again": [], "new": []}
SPINE = '[sinks.own]\nprovider = "wiki"\nrepo = "home"\n[enrich]\nbase_url = "http://llm.test"\nmodel = "m"\nlanguage = "de"\n'


@pytest.fixture
def home(tmp_path):
    folder = tmp_path / "home"
    folder.mkdir()
    (tmp_path / "spine.toml").write_text(SPINE, encoding="utf-8")
    (tmp_path / "colliculus.toml").write_text('include = "spine.toml"\n', encoding="utf-8")
    return folder


@pytest.fixture
def runner(home, store, tmp_path):
    made = Runner(lambda: load_config(tmp_path / "colliculus.toml"), store, tmp_path)

    def use(*replies):
        fake = FakeModel(*replies)
        made.model = lambda llm: fake

    made.use = use
    made.use()
    return made


def chats(home, *dates, start=1, **kw):
    for n, date in enumerate(dates, start):
        write_chat(home, f"s:{n}", date=date, title=f"Chat {n}", asked=["Is drill X better?"], **kw)


def first_run(runner, home, *dates):
    chats(home, *dates)
    runner.use(NONE, NO_NEWS)
    return runner.run(NOW)


def test_the_first_run_reads_every_chat_the_next_search_looks_back_twelve_months(runner, home):
    chats(home, "2025-08-01", "2025-10-01", "2026-08-01", "2026-09-01")
    seen = []
    runner.use(lambda s, u: seen.append(u) or NONE, lambda s, u: seen.append(u) or NO_NEWS)
    report = runner.run(NOW)
    recurring, news = seen
    assert (
        [f"Chat {n}" in recurring for n in (1, 2, 3, 4)]
        == [f"Chat {n}" in news for n in (1, 2, 3, 4)]
        == [True] * 4
    )
    assert (report.chats, report.tokens_in, report.errors) == (4, 200, ())
    assert runner.due(NOW) == set()
    runner.use(lambda s, u: seen.append(u) or NONE)
    runner.run(NOW, whole=True)
    assert [f"Chat {n}" in seen[-1] for n in (1, 2, 3, 4)] == [False, True, True, True]


def test_due_by_number_by_age_and_by_weeks(runner, home, store):
    assert runner.due(NOW) == set()  # an empty wiki: nothing to do yet
    first_run(runner, home, "2026-09-01")
    chats(home, *["2026-09-10"] * 9, start=2)
    assert runner.due(NOW) == set()
    assert runner.due(NOW + timedelta(days=3)) == {"news"}
    chats(home, "2026-09-10", start=11)
    assert runner.due(NOW) == {"news"}
    assert runner.due(NOW + timedelta(weeks=4)) == {"news", "recurring"}


@pytest.mark.parametrize("lost", ["file", "section"])
def test_a_waiting_chat_that_cannot_be_read_makes_nothing_due(runner, home, store, lost):
    first_run(runner, home, "2026-09-01")
    chats(home, "2026-09-10", start=2)
    runner.due(NOW)
    if lost == "file":
        next(home.glob("chats/2026/s-2.md")).write_text("broken", encoding="utf-8")
    else:
        write_chat(home, "s:2", date="2026-09-10", asked=None)
    assert runner.due(NOW + timedelta(days=4)) == set()
    # mended, it still waits
    chats(home, "2026-09-10", start=2)
    assert runner.due(NOW + timedelta(days=4)) == {"news"}


def test_nothing_is_searched_while_the_summaries_lack_the_new_section(runner, home, store):
    for n in range(1, 5):
        write_chat(
            home, f"s:{n}", date="2026-09-01", asked=None if n < 4 else ["Is drill X better?"]
        )
    runner.use(NO_NEWS)
    assert "recurring" not in runner.due(NOW)
    runner.run(NOW, everything=True)
    assert store.get_meta("recurring_at") is None


def test_an_answer_is_due_after_an_hour(runner, home, store):
    first_run(runner, home, "2026-09-01")
    id = store.add("Better drill?", "", [], now=NOW.isoformat())
    store.answer(id, "No.", NOW.isoformat())
    assert runner.due(NOW + timedelta(minutes=59)) == set()
    assert runner.due(NOW + timedelta(minutes=61)) == {"answers"}


def test_a_run_does_only_what_is_due_unless_all_is_wanted(runner, home):
    first_run(runner, home, "2026-09-01")
    runner.use()
    assert runner.run(NOW).chats == 0
    chats(home, "2026-09-10", start=2)
    runner.use(NO_NEWS)  # no search of the whole history: its weeks are not over
    assert runner.run(NOW, everything=True).chats == 1
    chats(home, "2026-09-10", start=3)
    runner.use(NONE, NO_NEWS)
    assert runner.run(NOW, whole=True).chats == 1
    assert "recurring" not in runner.due(NOW + timedelta(weeks=3))


def test_the_order_and_what_every_way_gets(runner, home, store, tmp_path):
    write_taste(tmp_path / "taste", "mine", "Garden, please.")
    never_again(tmp_path / "taste", "Which fence?")
    id = store.add("Better drill?", "", [], now=NOW.isoformat())
    store.answer(id, "No.", NOW.isoformat())
    for n in range(5):
        store.react("later", f"Q{n}", NOW.isoformat())
    chats(home, "2026-09-01")
    fake = FakeModel({"result": "No.", "questions": []}, NONE, NO_NEWS, {"text": "Gern: Zweck."})
    runner.model = lambda llm: fake
    report = runner.run(NOW, everything=True)
    starts = [system.split()[1:3] for system, _ in fake.calls]
    assert starts == [["user", "talked"], ["get", "a"], ["keep", "a"], ["a", "short"]]
    for system, _ in fake.calls[:3]:
        assert "Garden, please." in system and "- Which fence?" in system
    assert report.answers == 1 and read_taste(tmp_path / "taste").ai == "Gern: Zweck."


@pytest.mark.parametrize("trouble", ["missing", "empty", "unreadable"])
def test_nothing_is_tidied_up_without_a_whole_wiki(runner, home, store, trouble):
    first_run(runner, home, "2026-09-01", "2026-09-02")
    question = store.add("Better drill?", "", runner.chats()[:1], now=NOW.isoformat())
    files = sorted(home.glob("chats/*/*.md"))
    if trouble == "missing":
        home.rename(home.with_name("away"))
        with pytest.raises(SpineError):
            runner.run(NOW, everything=True)
    else:
        files[0].unlink()
        files[1].unlink() if trouble == "empty" else files[1].write_text("broken", encoding="utf-8")
        runner.use(NONE, NO_NEWS)
        runner.run(NOW, everything=True)
    assert store.get(question) is not None


def test_a_deleted_chat_takes_its_question_along(runner, home, store):
    first_run(runner, home, "2026-09-01", "2026-09-02")
    question = store.add("Better drill?", "", runner.chats()[:1], now=NOW.isoformat())
    min(home.glob("chats/*/*.md")).unlink()
    runner.use()
    runner.run(NOW)
    assert store.get(question) is None


def test_one_failing_way_does_not_stop_the_others(runner, home):
    chats(home, "2026-09-01")
    runner.use(Unreachable("down"), NO_NEWS)
    report = runner.run(NOW)
    assert (report.errors, report.chats) == (("down",), 1)
    assert runner.due(NOW) == {"recurring"}


def test_after_each_failure_it_waits_longer(runner, home):
    chats(home, "2026-09-01")
    moment = NOW
    for wait in (timedelta(hours=1), timedelta(hours=4), timedelta(days=1), timedelta(days=1)):
        runner.use(Unreachable("down"), NO_NEWS)
        runner.run(moment)
        assert runner.ready(moment + wait - timedelta(minutes=1)) is False
        moment += wait
        assert runner.ready(moment) is True
    runner.use(NONE)
    runner.run(moment)
    assert runner.ready(moment) is True


def test_a_warm_answer_waits_unless_the_user_asks_for_a_search(runner, home, store):
    first_run(runner, home, "2026-09-01")
    id = store.add("Better drill?", "", [], now=NOW.isoformat())
    store.answer(id, "No.", NOW.isoformat())
    chats(home, *["2026-09-10"] * 10, start=2)
    runner.use(NO_NEWS)
    assert runner.run(NOW + timedelta(minutes=5)).answers == 0
    runner.use({"result": "No.", "questions": []}, NONE)
    assert runner.run(NOW + timedelta(minutes=6), everything=True).answers == 1


def test_chats_summarized_anew_after_the_first_search_count_as_new(runner, home, store):
    chats(home, "2026-06-01", "2026-06-02", "2026-06-03", "2026-06-04", "2026-06-05")
    for n, day in ((11, "2026-07-01"), (12, "2026-07-02"), (13, "2026-07-03")):
        write_chat(home, f"s:{n}", date=day, asked=None)
    runner.use(NONE, NO_NEWS)
    runner.run(NOW)
    for n, day in ((11, "2026-07-01"), (12, "2026-07-02"), (13, "2026-07-03")):
        write_chat(home, f"s:{n}", date=day, asked=["Which fence?"])
    found = {
        "questions": [{"id": "", "question": "Which fence?", "about": "", "chats": ["6", "7", "8"]}]
    }
    runner.use(found, NO_NEWS)
    assert runner.run(NOW + timedelta(weeks=4), everything=True).new == 1


def test_a_second_run_at_the_same_time_is_refused(runner, home):
    chats(home, "2026-09-01")
    inside, go = threading.Event(), threading.Event()

    def slow(system, user):
        inside.set()
        go.wait(5)
        return NONE

    runner.use(slow, NO_NEWS)
    thread = threading.Thread(target=runner.run, args=(NOW,))
    thread.start()
    assert inside.wait(5) and runner.running
    with pytest.raises(Busy):
        runner.run(NOW)
    go.set()
    thread.join(5)
    assert not runner.running


def test_the_report_and_the_log_hold_no_question_text(runner, home, caplog):
    caplog.set_level(logging.DEBUG)
    write_chat(home, "s:1", date="2026-09-01", title="Secret title", asked=["Secret question?"])
    runner.use(
        NONE, {"again": [], "new": [{"question": "Secret new?", "about": "Secret", "chat": "c1"}]}
    )
    report = runner.run(NOW)
    assert report.new == 1 and "Secret" not in repr(report) + caplog.text


def test_the_last_report_is_kept(runner, home):
    assert runner.last() is None
    first_run(runner, home, "2026-09-01")
    at, report = runner.last()
    assert at == NOW.isoformat() and report.chats == 1


def with_wiki(tmp_path, *names):
    lines = "".join(f'[sinks.{n}]\nprovider = "wiki"\nrepo = "{n}"\n' for n in ("full", "other"))
    text = SPINE.replace('repo = "home"\n', 'repo = "home"\nhome = true\n') + lines
    (tmp_path / "spine.toml").write_text(text, encoding="utf-8")
    listed = ", ".join(f'"{n}"' for n in names)
    (tmp_path / "colliculus.toml").write_text(
        f'include = "spine.toml"\ncontradictions = [{listed}]\n', encoding="utf-8"
    )
    for n in ("full", "other"):
        write_chat(tmp_path / n, "s:1", date="2026-01-01")
        write_chat(tmp_path / n, "s:2", date="2026-02-01")
        write_conflicts(
            tmp_path / n, "diy/shed", ("Heating", ("15.", "2026/s-1"), ("None.", "2026/s-2"))
        )


def test_contradictions_of_the_chosen_wiki_only_and_as_soon_as_there_are_new_ones(
    runner, home, tmp_path, store
):
    first_run(runner, home, "2026-09-01")
    with_wiki(tmp_path)
    assert runner.due(NOW) == set() and runner.lists() == ["home"]
    with_wiki(tmp_path, "full", "gone")
    assert runner.due(NOW) == {"contradictions"} and runner.lists() == ["home", "full"]
    runner.use({"questions": [{"number": 1, "question": "Heat it?", "about": "you"}]})
    report = runner.run(NOW)
    assert (report.new, report.errors) == (1, ())
    assert [q.wiki for q in store.questions()] == ["full"]
    assert runner.due(NOW) == set()


def endpoint(runner, refuses):
    """Give the runner the real Model on an endpoint that answers HTTP 400 to every text `refuses`
    is true of, else that there is nothing; the texts it was sent."""
    texts = []

    def handle(request):
        body = json.loads(request.content)
        texts.append(body["messages"][1]["content"])
        if refuses(texts[-1]):
            return httpx2.Response(400)
        schema = body["response_format"]["json_schema"]["schema"]
        empty = {k: "" if v["type"] == "string" else [] for k, v in schema["properties"].items()}
        message = {"message": {"content": json.dumps(empty)}, "finish_reason": "stop"}
        return httpx2.Response(200, json={"choices": [message]})

    runner.model = lambda llm: Model(llm, transport=httpx2.MockTransport(handle))
    return texts


def test_an_endpoint_that_refuses_every_call_settles_nothing(runner, home, store, tmp_path):
    chats(home, "2026-09-01", "2026-09-02")
    with_wiki(tmp_path, "full")
    id = store.add("Better drill?", "", [], now=NOW.isoformat())
    store.answer(id, "No.", NOW.isoformat())
    texts = endpoint(runner, lambda text: True)
    for _ in range(4):  # more often than a chat is tried
        texts.clear()
        report = runner.run(NOW, whole=True)
        assert len(report.errors) == 4 and all("max_output_tokens" in e for e in report.errors)
        assert len(texts) == 8  # each way: one text, and the call without it
    assert len(store.pending()) == 1 and store.judged("full") == []
    assert store.get_meta("recurring_at") is None and len(store.waiting()) == 2
    endpoint(runner, lambda text: False)
    report = runner.run(NOW, everything=True)
    assert (report.errors, report.answers, report.chats) == ((), 1, 2)
    assert store.get_meta("recurring_at") is not None and len(store.judged("full")) == 1


@pytest.mark.parametrize("answered", range(7))
def test_an_endpoint_that_begins_to_refuse_during_a_run_settles_no_more(
    runner, home, store, tmp_path, answered
):
    chats(home, "2026-09-01", "2026-09-02")
    with_wiki(tmp_path, "full")
    for n in range(3):
        id = store.add(f"Better drill {n}?", "", [], now=NOW.isoformat())
        store.answer(id, "No.", NOW.isoformat())

    def settled():
        """What is behind it, in the order of a run: three answers, whole search, news, contradiction."""
        return (
            3 - len(store.pending()),
            store.get_meta("recurring_at") is not None,
            not store.waiting(),
            len(store.judged("full")),
        )

    texts = endpoint(runner, lambda text: len(texts) > answered)
    wanted = (min(answered, 3), answered > 3, answered > 4, int(answered > 5))
    for _ in range(4):  # more often than a chat is tried
        runner.run(NOW, everything=True)
        assert settled() == wanted
    endpoint(runner, lambda text: False)
    assert runner.run(NOW, everything=True).errors == () and settled() == (3, True, True, 1)


def test_a_first_text_that_is_too_long_is_split(runner, home, store):
    chats(home, *[f"2026-09-0{n}" for n in range(1, 9)])
    texts = endpoint(runner, lambda text: text.count("Is drill X better?") > 1)
    report = runner.run(NOW)
    assert (report.errors, report.chats) == ((), 8)
    # down to single chats: eight each for the two ways
    assert sum(text.count("Is drill X better?") == 1 for text in texts) == 16


def test_the_only_text_that_waits_is_passed_over_when_the_endpoint_works_without_it(
    runner, home, store, tmp_path
):
    first_run(runner, home, "2026-09-01")
    with_wiki(tmp_path, "full")
    texts = endpoint(runner, lambda text: "Heating" in text)
    assert len(runner.run(NOW).errors) == 1 and len(texts) == 3
    assert runner.due(NOW) == set() and len(store.judged("full")) == 1


def test_a_chat_the_endpoint_refuses_is_tried_in_three_runs(runner, home, store):
    first_run(runner, home, "2026-09-01")
    chats(home, "2026-09-10", start=2)
    endpoint(runner, lambda text: "Chat 2" in text)
    for left in (1, 1, 0):
        runner.run(NOW, everything=True)
        assert len(store.waiting()) == left
