"""Which question comes first. The language model tells good from bad only roughly, so the order is a small sum over
what is known: how often the user asked it, how much goes on around it, how fresh it is."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import date, timedelta

from colliculus.core.chats import Chat
from colliculus.core.store import Question

BUSY_DAYS = 90
MORE = 4  # candidates beyond the number wanted: the agent picks what suits the moment
MOST = 9


def activity(chats: Sequence[Chat], today: str) -> dict[str, int]:
    """How many chats of the last 90 days lie on each topic."""
    start = (date.fromisoformat(today) - timedelta(days=BUSY_DAYS)).isoformat()
    return dict(Counter(chat.topic for chat in chats if chat.topic and chat.date >= start))


def ranked(questions: Sequence[Question], active: Mapping[str, int], today: str) -> list[Question]:
    """The questions that are not hidden, the first to ask first; those offered today come last."""

    def weight(question: Question) -> float:
        days = question.asked_days
        moved = days[-1] if days and question.parent is None else question.created[:10]
        age = max((date.fromisoformat(today) - date.fromisoformat(moved)).days, 0)
        return min(len(days), 8) + min(active.get(question.topic, 0) / 10, 3) + 3 * 0.5 ** (age / 30)

    shown = [q for q in questions if q.hidden_until is None or q.hidden_until <= today]
    return sorted(shown, key=lambda q: ((q.offered_at or "")[:10] == today, -weight(q), q.id))


def candidates(
    questions: Sequence[Question], active: Mapping[str, int], today: str, *, count: int, topic: str = ""
) -> list[Question]:
    """A few questions more than `count`, on `topic` if given (part of the topic or the text), and no two of one topic in
    a row while there are others."""
    wanted = topic.strip().casefold()
    rest = [q for q in ranked(questions, active, today) if wanted in q.topic.casefold() or wanted in q.text.casefold()]
    chosen: list[Question] = []
    while rest and len(chosen) < min(count + MORE, MOST):
        last = chosen[-1].topic if chosen else None
        chosen.append(rest.pop(next((i for i, q in enumerate(rest) if not q.topic or q.topic != last), 0)))
    return chosen
