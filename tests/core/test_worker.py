import threading
from datetime import datetime

from colliculus.core.runner import Busy
from colliculus.core.spine import SpineError
from colliculus.core.worker import Worker


class FakeRunner:
    def __init__(self, due=(), ready=True, fail=None):
        self.runs, self.waits, self.is_ready, self.fail = [], set(due), ready, fail
        self.running = False
        self.done = threading.Event()

    def due(self, now):
        if self.fail:
            self.done.set()
            raise self.fail
        return self.waits

    def ready(self, now):
        return self.is_ready

    def run(self, now, *, everything=False):
        assert isinstance(now, datetime) and now.tzinfo is not None
        self.runs.append(everything)
        self.waits = set()
        self.done.set()


def worked(runner, *, ask=False, interval=0.01):
    worker = Worker(runner, interval=interval)
    if ask:
        assert worker.ask() is True
    worker.start()
    runner.done.wait(5)
    threading.Event().wait(0.05)  # what follows in the same look
    worker.stop()
    return worker


def test_what_is_due_runs_by_itself_and_only_once():
    runner = FakeRunner(due={"news"})
    worked(runner)
    assert runner.runs == [False]


def test_nothing_runs_while_nothing_is_due_or_the_last_failure_is_fresh():
    for runner in (FakeRunner(), FakeRunner(due={"news"}, ready=False)):
        worker = Worker(runner, interval=0.005)
        worker.start()
        threading.Event().wait(0.05)
        worker.stop()
        assert runner.runs == []


def test_a_run_asked_for_does_everything_even_after_a_failure():
    runner = FakeRunner(ready=False)
    worked(runner, ask=True, interval=60)
    assert runner.runs == [True]


def test_a_second_ask_is_refused_while_one_waits_or_runs():
    runner = FakeRunner()
    worker = Worker(runner)
    assert worker.ask() is True and worker.ask() is False
    runner = FakeRunner()
    runner.running = True
    assert Worker(runner).ask() is False


def test_what_spine_lacks_is_kept_for_the_page_and_the_worker_goes_on(caplog):
    runner = FakeRunner(fail=SpineError("no_enrich", "x"))
    worker = worked(runner)
    assert worker.trouble == "no_enrich"
    runner.fail, runner.done = None, threading.Event()
    runner.waits = {"news"}
    worker = Worker(runner, interval=0.01)
    worker.start()
    assert runner.done.wait(5)
    worker.stop()
    assert worker.trouble is None


def test_any_other_error_is_logged_by_its_type_alone(caplog):
    worked(FakeRunner(fail=ValueError("Secret question?")))
    assert "ValueError" in caplog.text and "Secret" not in caplog.text
    worked(FakeRunner(fail=Busy()))
