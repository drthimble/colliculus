"""The questions the user keeps coming back to. They show only over the whole history: read month by month, an
important one stayed unnoticed. So every few weeks all chats are looked at once, each as one line."""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel

from colliculus.core.chats import Chat
from colliculus.core.llm import LlmError, Model, Tally, load_prompt
from colliculus.core.material import NOTHING, STOP_AFTER, Outcome, fenced, number, packets
from colliculus.core.store import RECURRING_DAYS, Question, Store

PACKET = 50_000  # characters of chats in one call
SCANNED = "recurring_at"  # meta: when the last whole scan was


class Found(BaseModel):
    id: str
    question: str
    about: str
    chats: list[str]


class Reply(BaseModel):
    questions: list[Found]


def find_recurring(
    store: Store, model: Model, chats: Sequence[Chat], *, never: str, taste: str, language: str, now: str, tally: Tally
) -> Outcome:
    """Search `chats` (those of the months wanted). A packet sees what the earlier ones found. The scan counts as done
    only when no packet failed."""
    asked = sorted((chat for chat in chats if chat.asked), key=lambda chat: (chat.group, chat.date, chat.chat_id))
    numbered = dict(enumerate(asked, 1))
    lines = [f"{n} · {c.date} · {c.title[:80]} · {' / '.join(c.asked)}" for n, c in numbered.items()]
    last = store.get_meta(SCANNED)
    newer = None if last is None else store.noticed_since(last)
    system = load_prompt("recurring", language=language, taste=taste or NOTHING, never=never or NOTHING)
    outcome = Outcome()
    failed = 0
    for packet in packets(lines, len, PACKET):
        known = [f"[{q.id}] {q.text}" for q in store.questions()]
        try:
            reply = model.ask(system, f"{fenced('questions', known)}\n\n{fenced('chats', packet)}", Reply, tally)
        except LlmError as exc:
            outcome.errors.append(str(exc))
            failed += 1
            if failed == STOP_AFTER:
                break
            continue
        failed = 0
        with store.transaction():
            for found in reply.questions:
                numbers = {int(digits) for text in found.chats if (digits := number(text))}
                _take(store, found, [numbered[n] for n in sorted(numbers) if n in numbered], newer, now, outcome)
    if not outcome.errors:
        store.set_meta(SCANNED, now)
    return outcome


def _take(store: Store, found: Found, chats: list[Chat], newer: set[str] | None, now: str, outcome: Outcome) -> None:
    text = " ".join(found.question.split())
    if not text or not chats:
        return
    known = _same(store.questions(), found.id, {chat.chat_id for chat in chats})
    if known is not None:
        if {chat.chat_id for chat in chats} - {e.chat_id for e in known.evidence if e.asked}:
            store.ask_again(known.id, chats)
            outcome.again += 1
    elif len({chat.date for chat in chats}) >= RECURRING_DAYS and (
        newer is None or any(chat.chat_id in newer for chat in chats)  # else a deleted question came back from old chats
    ):
        store.add(text, " ".join(found.about.split()), chats, now=now)
        outcome.new += 1


def _same(questions: Sequence[Question], id: str, chats: set[str]) -> Question | None:
    """The question the model names, else one that was asked in at least half of these chats: the model often does not
    notice that it asks the same in other words."""
    for question in questions:
        if question.id == id.strip().strip("[]").lower():
            return question
    for question in questions:
        if 2 * len(chats & {e.chat_id for e in question.evidence if e.asked}) >= len(chats):
            return question
    return None
