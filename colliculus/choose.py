"""Which question comes first. The language model tells good from bad only roughly, so the order is
a small sum over what is known: how often the user asked it, how much goes on around it, how fresh
it is."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from datetime import date, timedelta

from colliculus.chats import Chat
from colliculus.store import Question

BUSY_DAYS = 90
MORE = 4  # candidates beyond the number wanted: the agent picks what suits the moment
MOST = 9
MOST_ASKED = 6  # asked on more days than that, a question weighs no more
TURNS = 3  # how long an area that had its turn waits, and what each turn costs it
WAIT = 1.5


def activity(chats: Sequence[Chat], today: str) -> dict[str, int]:
    """How many chats of the last 90 days lie on each topic."""
    start = (date.fromisoformat(today) - timedelta(days=BUSY_DAYS)).isoformat()
    return dict(Counter(chat.topic for chat in chats if chat.topic and chat.date >= start))


def ranked(questions: Sequence[Question], active: Mapping[str, int], today: str) -> list[Question]:
    """The questions that are not hidden or just answered, the first to ask first; those offered
    today come last. No two of one topic in a row while there are others, and an area (the tag) that
    just had its turn waits a little, or the busiest one would fill the top alone."""

    def weight(question: Question) -> float:
        days = question.asked_days
        moved = days[-1] if days and question.parent is None else question.created[:10]
        if question.every and question.hidden_until:
            moved = max(moved, question.hidden_until)  # the day it came back
        age = max((date.fromisoformat(today) - date.fromisoformat(moved)).days, 0)
        # a follow-up comes from a talk with the user, a contradiction from two statements
        asked = max(len(days), 2 * (question.parent is not None or bool(question.claims)))
        if question.own or question.every:
            asked = MOST_ASKED  # the user said that it matters
        return min(asked, MOST_ASKED) + min(active.get(question.topic, 0) / 20, 1) + 2 * 0.5 ** (age / 60)

    shown = [
        q
        for q in questions
        if (q.hidden_until is None or q.hidden_until <= today)
        and all(answer.handled for answer in q.answers)
    ]
    fresh = [q for q in shown if (q.offered_at or "")[:10] != today]
    offered = [q for q in shown if (q.offered_at or "")[:10] == today]
    return [*_mixed(fresh, weight), *_mixed(offered, weight)]


def _mixed(questions: Sequence[Question], weight: Callable[[Question], float]) -> list[Question]:
    # the topic is counted out of the chats, so only once for each
    rest = sorted(
        ((weight(q), q.topic, q) for q in questions), key=lambda entry: (-entry[0], entry[2].id)
    )
    order: list[Question] = []
    topics = [""]  # of those in the order
    while rest:
        areas, last = [_area(topic) for topic in topics[1:][-TURNS:]], topics[-1]

        def now(
            entry: tuple[float, str, Question], areas: list[str] = areas, last: str = last
        ) -> tuple[bool, float]:
            return not last or entry[1] != last, entry[0] - WAIT * areas.count(_area(entry[1]))

        best = max(range(len(rest)), key=lambda i: now(rest[i]))
        _, topic, question = rest.pop(best)
        order.append(question)
        topics.append(topic)
    return order


def _area(topic: str) -> str:
    return topic.partition("/")[0]


def candidates(
    questions: Sequence[Question],
    active: Mapping[str, int],
    today: str,
    *,
    count: int,
    topic: str = "",
) -> list[Question]:
    """A few questions more than `count`, on `topic` if given (part of the topic or the text)."""
    wanted = topic.strip().casefold()
    fitting = [q for q in questions if wanted in q.topic.casefold() or wanted in q.text.casefold()]
    return ranked(fitting, active, today)[: min(count + MORE, MOST)]
