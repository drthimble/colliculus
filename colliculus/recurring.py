"""The questions the user keeps coming back to. They show only over the whole history: read month by
month, an important one stayed unnoticed. So every few weeks all chats are looked at once, each as
one line."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Sequence

from pydantic import BaseModel

from colliculus.chats import Chat
from colliculus.llm import InvalidAnswer, LLMTally, Model, Unreachable, load_prompt
from colliculus.material import Outcome, fenced, in_parts, number, packets
from colliculus.store import HOME, RECURRING_DAYS, Question, Store, clean_id
from colliculus.taste import Taste

PACKET = 50_000  # characters of chats in one call
SCANNED = "recurring_at"  # meta: when the last whole search was
DONE = "recurring_done"  # meta: the packets a search that was cut short had behind it


class Found(BaseModel):
    id: str
    question: str
    about: str
    chats: list[str]


class Reply(BaseModel):
    questions: list[Found]


def find_recurring(
    store: Store,
    model: Model,
    chats: Sequence[Chat],
    *,
    likes: Callable[[], Taste],
    language: str,
    now: str,
    tally: LLMTally,
) -> Outcome:
    """Search `chats` (those of the months wanted). A packet sees what the earlier ones found. A
    search the endpoint cut short stays due, and the next one goes on from there; a part the model
    cannot answer is left out."""
    asked = sorted(
        (chat for chat in chats if chat.asked),
        key=lambda chat: (chat.group, chat.date, chat.chat_id),
    )
    numbered = dict(enumerate(asked, 1))
    lines = [
        (n, f"{n} · {c.date} · {c.title[:80]} · {' / '.join(c.asked)}") for n, c in numbered.items()
    ]
    last = store.get_meta(SCANNED)
    newer = None if last is None else store.noticed_since(last)
    done = set(json.loads(store.get_meta(DONE) or "[]"))
    outcome = Outcome()
    seen: set[str] = set()  # the ids shown in the call under way

    def ask(packet: list[tuple[int, str]]) -> Reply:
        known = _known(store)
        seen.clear()
        seen.update(question.id for question in known)
        system = load_prompt("recurring", language=language, **likes().for_prompt)
        shown = fenced("questions", [f"[{q.id}] {q.text}" for q in known])
        return model.ask_json(
            system, f"{shown}\n\n{fenced('chats', [line for _, line in packet])}", Reply, tally
        )

    for packet in packets(lines, lambda line: len(line[1]), PACKET):
        key = _key(numbered[n] for n, _ in packet)
        if key in done:
            continue
        try:
            for _, reply in in_parts(packet, ask):
                if isinstance(reply, InvalidAnswer):
                    outcome.errors.append(str(reply))
                    continue
                with store.transaction():
                    for found in reply.questions:
                        numbers = {int(digits) for text in found.chats if (digits := number(text))}
                        its = [numbered[n] for n in sorted(numbers) if n in numbered]
                        _take(store, found, its, newer, seen, likes(), now, outcome)
        except Unreachable as exc:
            outcome.errors.append(str(exc))
            store.set_meta(DONE, json.dumps(sorted(done)))
            return outcome
        done.add(key)
    store.set_meta(DONE, "[]")
    store.set_meta(SCANNED, now)
    return outcome


def _known(store: Store) -> list[Question]:
    """The settled ones too, or old chats would bring them back."""
    return [*store.questions(wiki=HOME), *store.questions("done", wiki=HOME)]


def _key(chats: Iterable[Chat]) -> str:
    return hashlib.sha256(
        "\n".join(f"{chat.chat_id} {chat.fingerprint}" for chat in chats).encode()
    ).hexdigest()[:16]


def _take(
    store: Store, found: Found, chats: list[Chat], newer: set[str] | None, seen: set[str], likes: Taste, now: str,
    outcome: Outcome,
) -> None:  # fmt: skip
    text = " ".join(found.question.split())
    if not text or not chats or likes.forbids(text):
        return
    questions, id = (
        _known(store),
        clean_id(found.id.strip("[] ")) if found.id.strip("[] ") else "",
    )
    if id in seen and all(question.id != id for question in questions):
        return  # the user deleted it while the model was thinking
    known = _same(questions, id, {chat.chat_id for chat in chats})
    if known is not None:
        if known.state == "done":
            return  # it is settled; only a new chat asks it anew (news)
        noted = {e.chat_id for e in known.evidence}
        if more := [c for c in chats if c.chat_id not in noted and not known.talked_about(c.date)]:
            store.ask_again(known.id, more)
            outcome.again += 1
    elif len({chat.date for chat in chats}) >= RECURRING_DAYS and (
        # else a deleted question came back from old chats
        newer is None or any(chat.chat_id in newer for chat in chats)
    ):
        store.add(text, " ".join(found.about.split()), chats, now=now)
        outcome.new += 1


def _same(questions: Sequence[Question], id: str, chats: set[str]) -> Question | None:
    """The question the model names, else one that was asked in at least half of these chats: the
    model often does not notice that it asks the same in other words."""
    for question in questions:
        if question.id == id:
            return question
    for question in questions:
        if 2 * len(chats & {e.chat_id for e in question.evidence if e.asked}) >= len(chats):
            return question
    return None
