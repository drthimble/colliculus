"""Questions from the chats that came in since the last run: a chat asks one of the notebook again, or brings a new
one. A chat never changes the text of a question; that made them unintelligible."""

from __future__ import annotations

import re
from collections.abc import Sequence
from itertools import groupby

from pydantic import BaseModel

from colliculus.core.chats import Chat
from colliculus.core.llm import LlmError, Model, Tally, load_prompt
from colliculus.core.material import NOTHING, STOP_AFTER, Outcome, fenced, number, packets
from colliculus.core.store import Question, Store

PACKET = 30_000  # characters of chats in one call
NOTEBOOK = 60  # questions shown with them
ITEMS = 3  # of each list of a chat


class Again(BaseModel):
    id: str
    chat: str


class New(BaseModel):
    question: str
    about: str
    chat: str


class Reply(BaseModel):
    again: list[Again]
    new: list[New]


def read_news(
    store: Store, model: Model, chats: Sequence[Chat], *, never: str, taste: str, language: str, now: str, tally: Tally
) -> Outcome:
    """Read the waiting ones of `chats`, by group, oldest first. One whose file is from before Spine noted the user's
    questions keeps waiting: its file will be written anew."""
    waiting = store.waiting()
    todo = [chat for chat in chats if chat.chat_id in waiting and chat.asked is not None]
    store.mark_read([chat for chat in todo if not _says_something(chat)])
    todo = sorted((chat for chat in todo if _says_something(chat)), key=lambda c: (c.group, c.date, c.chat_id))
    system = load_prompt("news", language=language, taste=taste or NOTHING, never=never or NOTHING)
    outcome = Outcome()
    failed = 0
    for group, members in groupby(todo, key=lambda chat: chat.group):
        for packet in packets(list(members), lambda chat: len(_shown("c00", chat)), PACKET):
            marked = {f"c{n}": chat for n, chat in enumerate(packet, 1)}
            notebook = [f"[{q.id}] {q.text} ({q.about})" for q in _notebook(store.questions(), group, packet)]
            shown = [_shown(mark, chat) for mark, chat in marked.items()]
            try:
                reply = model.ask(system, f"{fenced('notebook', notebook)}\n\n{fenced('chats', shown)}", Reply, tally)
            except LlmError as exc:
                outcome.errors.append(str(exc))
                failed += 1
                if failed == STOP_AFTER:
                    return outcome
                continue
            failed = 0
            with store.transaction():
                _take(store, reply, marked, now, outcome)
                store.mark_read(packet)
    return outcome


def _take(store: Store, reply: Reply, marked: dict[str, Chat], now: str, outcome: Outcome) -> None:
    for again in reply.again:
        chat = marked.get(f"c{number(again.chat)}")
        if chat is not None and store.ask_again(again.id.strip("[] "), [chat]):
            outcome.again += 1
    for new in reply.new:
        chat = marked.get(f"c{number(new.chat)}")
        text = " ".join(new.question.split())
        if chat is None or not text:
            continue
        known = next((q for q in store.questions() if _plain(q.text) == _plain(text)), None)
        if known is not None:
            store.ask_again(known.id, [chat])
            outcome.again += 1
        else:
            store.add(text, " ".join(new.about.split()), [chat], now=now)
            outcome.new += 1


def _plain(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))


def _says_something(chat: Chat) -> bool:
    return bool(chat.asked or chat.open or chat.decided or chat.rejected)


def _shown(mark: str, chat: Chat) -> str:
    lines = [f"{mark} · {chat.date} · {chat.title[:120]}"]
    named = (("Wanted to know", chat.asked), ("Open", chat.open), ("Decided", chat.decided), ("Rejected", chat.rejected))
    lines += [f"  {name}: {' / '.join(item[:200] for item in items[:ITEMS])}" for name, items in named if items]
    return "\n".join(lines)


def _notebook(questions: Sequence[Question], group: str, packet: Sequence[Chat]) -> list[Question]:
    """The open questions of the group: those on a topic of the packet first, then those asked most often."""
    topics = {chat.topic for chat in packet}
    of_group = [q for q in questions if q.topic.partition("/")[0] == group]
    return sorted(of_group, key=lambda q: (q.topic not in topics, -len(q.asked_days)))[:NOTEBOOK]
