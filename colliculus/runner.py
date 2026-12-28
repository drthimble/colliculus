"""The run: what is due, in which order, one at a time. First what is deleted in Spine is forgotten,
then the answers bring their follow-up questions, then the whole history is searched for recurring
questions, the new chats are read, the contradictions of the chosen wikis are judged, and the text on
the user's taste is cared for. Each way stands for itself: one that fails stops no other."""

from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

from colliculus.chats import Chat, WikiRead, read_wiki
from colliculus.config import Config, ConfigError
from colliculus.contradictions import Conflict, find_contradictions, sync
from colliculus.followup import follow_up
from colliculus.llm import LLMCallError, LLMTally, Model
from colliculus.material import Outcome
from colliculus.news import read_news
from colliculus.recurring import SCANNED, find_recurring
from colliculus.spine import LLMConfig, Spine, SpineError, read_spine
from colliculus.store import HOME, Store
from colliculus.taste import care, read_taste

log = logging.getLogger(__name__)

ENOUGH_CHATS = 10
LONGEST_WAIT = timedelta(days=3)
ANSWER_REST = timedelta(hours=1)  # the talk about it may still go on
# after one failed run, two in a row, more
RETRY = (timedelta(hours=1), timedelta(hours=4), timedelta(days=1))
LAST, FAILURES = "last_run", "failures"


class Busy(Exception):
    """A run is under way."""


@dataclass(frozen=True)
class Report:
    new: int = 0  # questions
    again: int = 0  # questions asked again
    answers: int = 0  # settled
    chats: int = 0  # read as new
    tokens_in: int = 0
    tokens_out: int = 0
    errors: tuple[str, ...] = ()


class Runner:
    """`folder` is the instance's; the user's taste lies in its folder taste/."""

    def __init__(
        self,
        config: Callable[[], Config],
        store: Store,
        folder: Path,
        model: Callable[[LLMConfig], Model] = Model,
    ) -> None:
        self.config = config
        self.store = store
        self.taste = folder / "taste"
        self.model = model
        self._lock = threading.Lock()

    @property
    def running(self) -> bool:
        return self._lock.locked()

    def spine(self) -> Spine:
        """What spine.toml names; SpineError when something is missing there."""
        return read_spine(self.config(), os.environ)

    def wiki(self) -> WikiRead:
        return read_wiki(self.spine().home)

    def chats(self) -> tuple[Chat, ...]:
        return self.wiki().chats

    def lists(self) -> list[str]:
        """The lists of questions there are: the home wiki's and one per wiki read for
        contradictions."""
        try:
            chosen = self._chosen(self.spine())
        except (SpineError, ConfigError):
            chosen = {}
        return [HOME, *chosen]

    def _chosen(self, spine: Spine) -> dict[str, Path]:
        """The wikis to read for contradictions; one Spine no longer has is passed over."""
        names = self.config().contradictions
        return {name: spine.wikis[name] for name in names if name in spine.wikis}

    def due(self, now: datetime) -> set[str]:
        """What waits for a run: "answers", "recurring", "news", "contradictions"."""
        due = self._due(self._look(now), now)
        return due | {"contradictions"} if self._unjudged(self.spine(), now) else due

    def _unjudged(self, spine: Spine, now: datetime) -> dict[str, list[Conflict]]:
        """The contradictions nobody judged yet, by wiki; those gone from their page are forgotten."""
        found = {
            name: sync(self.store, name, folder, now.isoformat())
            for name, folder in self._chosen(spine).items()
        }
        return {name: conflicts for name, conflicts in found.items() if conflicts}

    def ready(self, now: datetime) -> bool:
        """Whether the last failure is long enough ago to try again: the longer it goes on, the
        longer the wait."""
        last, failures = self.last(), int(self.store.get_meta(FAILURES) or 0)
        if last is None or not failures:
            return True
        return now - datetime.fromisoformat(last[0]) >= RETRY[min(failures, len(RETRY)) - 1]

    def last(self) -> tuple[str, Report] | None:
        kept = self.store.get_meta(LAST)
        if kept is None:
            return None
        data = json.loads(kept)
        return data["at"], Report(**{**data["report"], "errors": tuple(data["report"]["errors"])})

    def _look(self, now: datetime) -> WikiRead:
        """Read the wiki and note what is new in it."""
        wiki = read_wiki(self.spine().home)
        # A chat whose file still lacks the user's questions counts as new only once Spine has
        # written it anew.
        self.store.notice([chat for chat in wiki.chats if chat.asked is not None], now.isoformat())
        return wiki

    def _due(self, wiki: WikiRead, now: datetime) -> set[str]:
        due = set()
        if any(
            now - datetime.fromisoformat(answer.date) >= ANSWER_REST
            for _, answer in self.store.pending()
        ):
            due.add("answers")
        scanned = self.store.get_meta(SCANNED)
        weeks = timedelta(weeks=self.config().recurring_every_weeks)
        if self._history(wiki.chats, now) and (
            scanned is None or now - datetime.fromisoformat(scanned) >= weeks
        ):
            due.add("recurring")
        waiting = self.store.waiting()
        # only those that can be read now: a run would do nothing for the others
        since = [
            waiting[chat.chat_id]
            for chat in wiki.chats
            if chat.chat_id in waiting and chat.asked is not None
        ]
        first = self.store.get_meta(LAST) is None
        if since and (
            first
            or len(since) >= ENOUGH_CHATS
            or now - min(map(datetime.fromisoformat, since)) >= LONGEST_WAIT
        ):
            due.add("news")
        return due

    def _history(self, chats: Sequence[Chat], now: datetime) -> list[Chat]:
        """The chats to search for recurring questions, all of them the first time; none while most
        of them are from before Spine noted the user's questions: a search now would find little and
        only come back in weeks."""
        months = self.config().recurring_months
        years, month = divmod(now.year * 12 + now.month - 1 - months, 12)
        start = f"{years:04}-{month + 1:02}-{now.day:02}"
        first = self.store.get_meta(SCANNED) is None
        history = [chat for chat in chats if first or chat.date >= start]
        noted = [chat for chat in history if chat.asked is not None]
        return noted if 2 * len(noted) >= len(history) else []

    def run(self, now: datetime, *, everything: bool = False, whole: bool = False) -> Report:
        """Do what is due; `everything`: also what still waits to be; `whole`: that, and search the
        whole history for recurring questions, although its weeks are not over. Busy when a
        run is under way, SpineError when Spine lacks something."""
        if not self._lock.acquire(blocking=False):
            raise Busy
        try:
            return self._run(now, everything or whole, whole)
        finally:
            self._lock.release()

    def _run(self, now: datetime, everything: bool, whole: bool) -> Report:
        spine = self.spine()
        wiki = self._look(now)
        due = self._due(wiki, now)
        if everything:
            due.add("news")
        if whole:
            due.add("recurring")
        if wiki.chats and not wiki.unreadable:
            self.store.forget_missing([chat.chat_id for chat in wiki.chats])
        elif wiki.unreadable:
            log.warning(
                "%d files of the wiki cannot be read; nothing is tidied up", len(wiki.unreadable)
            )
        model, tally, errors = self.model(spine.llm), LLMTally(), []
        # Read anew for every call: the first run takes an hour, and the user may sort meanwhile.
        texts = {
            "likes": lambda: read_taste(self.taste),
            "language": spine.language,
            "tally": tally,
        }
        at = now.isoformat()
        cooled = None if everything else (now - ANSWER_REST).isoformat()

        def way(name: str, work: Callable[[], Outcome]) -> Outcome:
            try:
                outcome = work()
            except LLMCallError as exc:
                outcome = Outcome(errors=[str(exc)])
            except Exception as exc:
                # one way must not stop the others; its text may hold a question
                log.error("%s failed: %s", name, type(exc).__name__)
                outcome = Outcome(errors=[f"{name}: internal error ({type(exc).__name__})"])
            errors.extend(outcome.errors)
            return outcome

        settled = way(
            "answers", lambda: follow_up(self.store, model, now=at, before=cooled, **texts)
        )
        found = news = Outcome()
        if "recurring" in due and (history := self._history(wiki.chats, now)):
            found = way(
                "recurring", lambda: find_recurring(self.store, model, history, now=at, **texts)
            )
        before = len(self.store.waiting())
        if "news" in due:
            news = way("news", lambda: read_news(self.store, model, wiki.chats, now=at, **texts))
        read = before - len(self.store.waiting())
        unjudged: dict[str, list[Conflict]] = {}
        opened = way(
            "contradictions", lambda: unjudged.update(self._unjudged(spine, now)) or Outcome()
        )
        for name, conflicts in unjudged.items():

            def judge(name: str = name, conflicts: list[Conflict] = conflicts) -> Outcome:
                return find_contradictions(self.store, model, name, conflicts, now=at, **texts)

            opened.new += way("contradictions", judge).new
        way("taste", lambda: self._care(model, spine, tally))
        report = Report(
            new=settled.new + found.new + news.new + opened.new,
            again=found.again + news.again,
            answers=settled.again,
            chats=read,
            tokens_in=tally.input_tokens,
            tokens_out=tally.output_tokens,
            errors=tuple(errors),
        )
        with self.store.transaction():
            self.store.set_meta(LAST, json.dumps({"at": at, "report": asdict(report)}))
            self.store.set_meta(
                FAILURES, str(int(self.store.get_meta(FAILURES) or 0) + 1 if errors else 0)
            )
        log.info("run: %s", report)
        return report

    def _care(self, model: Model, spine: Spine, tally: LLMTally) -> Outcome:
        care(self.store, model, self.taste, language=spine.language, tally=tally)
        return Outcome()
