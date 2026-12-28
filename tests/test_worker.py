import threading
from datetime import datetime
from types import SimpleNamespace

from colliculus import worker as module
from colliculus.config import ConfigError
from colliculus.runner import Busy
from colliculus.spine import SpineError
from colliculus.worker import Worker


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

    def run(self, now, *, everything=False, whole=False):
        assert isinstance(now, datetime) and now.tzinfo is not None
        self.runs.append("whole" if whole else everything)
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


def test_what_spine_lacks_is_no_error_and_the_worker_goes_on(caplog):
    runner = FakeRunner(due={"news"}, fail=SpineError("no_enrich", "x"))
    worker = Worker(runner, interval=0.01)
    worker.start()
    assert runner.done.wait(5) and runner.runs == []
    runner.done.clear()
    runner.fail = None
    while not runner.runs:
        assert runner.done.wait(5)
        runner.done.clear()
    worker.stop()
    assert runner.runs == [False] and caplog.text == ""


def test_any_other_error_is_logged_by_its_type_alone(caplog):
    worked(FakeRunner(fail=ValueError("Secret question?")))
    assert "ValueError" in caplog.text and "Secret" not in caplog.text
    worked(FakeRunner(fail=Busy()))


def with_minutes(runner, minutes):
    runner.config = lambda: SimpleNamespace(search_every_minutes=minutes)
    return runner


def test_with_0_minutes_it_never_looks_by_itself_but_runs_when_asked():
    runner = with_minutes(FakeRunner(due={"news"}), 0)
    worker = Worker(runner)
    worker.start()
    assert not runner.done.wait(0.05) and runner.runs == []
    assert worker.ask() is True and runner.done.wait(5)
    worker.stop()
    assert runner.runs == [True]


def test_another_number_of_minutes_holds_without_a_restart(monkeypatch):
    monkeypatch.setattr(module, "CHECK", 0.01)
    runner = with_minutes(FakeRunner(due={"news"}), 0)
    worker = Worker(runner)
    worker.start()
    assert not runner.done.wait(0.05)
    with_minutes(runner, 5)
    assert runner.done.wait(5)
    worker.stop()
    assert runner.runs == [False] and worker._pause() == 300


def test_a_broken_file_leaves_the_usual_minutes():
    def config():
        raise ConfigError("x")

    runner = FakeRunner()
    runner.config = config
    assert Worker(runner)._pause() == 300


def test_the_minutes_go_by_the_clock_also_while_the_computer_slept(monkeypatch):
    clock = [1_000_000.0]
    monkeypatch.setattr(module, "CHECK", 0.01)
    monkeypatch.setattr(module, "time", SimpleNamespace(time=lambda: clock[0]))
    runner = with_minutes(FakeRunner(due={"news"}), 1440)
    worker = Worker(runner)
    worker.start()
    assert runner.done.wait(5)
    runner.done.clear()
    runner.waits = {"news"}
    clock[0] += 1439 * 60
    assert not runner.done.wait(0.05)
    clock[0] += 60
    assert runner.done.wait(5)
    worker.stop()


def test_a_clock_that_went_back_does_not_stop_the_looks(monkeypatch):
    clock = [1_000_000.0]
    monkeypatch.setattr(module, "CHECK", 0.01)
    monkeypatch.setattr(module, "time", SimpleNamespace(time=lambda: clock[0]))
    runner = with_minutes(FakeRunner(due={"news"}), 1440)
    worker = Worker(runner)
    worker.start()
    assert runner.done.wait(5)
    threading.Event().wait(0.05)  # the look is over
    runner.done.clear()
    runner.waits = {"news"}
    clock[0] -= 500_000
    assert runner.done.wait(5)
    worker.stop()


def test_the_whole_search_is_asked_for_by_itself():
    runner = with_minutes(FakeRunner(), 0)
    worker = Worker(runner)
    worker.start()
    for whole, run in ((True, "whole"), (False, True)):
        runner.done.clear()
        while not worker.ask(whole=whole):
            threading.Event().wait(0.01)
        assert runner.done.wait(5) and runner.runs[-1] == run
    worker.stop()
