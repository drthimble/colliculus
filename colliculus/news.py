"""Questions from the chats that came in since the last run: a chat asks one of the notebook again,
or brings a new one. A chat never changes the text of a question; that made them unintelligible."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from datetime import date
from itertools import groupby

from pydantic import BaseModel

from colliculus.chats import Chat
from colliculus.llm import InvalidAnswer, LLMTally, Model, Unreachable, load_prompt
from colliculus.material import Outcome, fenced, in_parts, number, packets, plain
from colliculus.store import HOME, Question, Store
from colliculus.taste import Taste

PACKET = 30_000  # characters of chats in one call
NOTEBOOK = 60  # questions shown with them
ITEMS = 3  # of each list of a chat
SETTLED = 30  # days a settled question still counts as known
TRIES = 3  # runs in which the model may fail on a chat
FAILED = "news_failed"  # meta: how often it did, by chat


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
    store: Store,
    model: Model,
    chats: Sequence[Chat],
    *,
    likes: Callable[[], Taste],
    language: str,
    now: str,
    tally: LLMTally,
) -> Outcome:
    """Read the waiting ones of `chats`, by group, oldest first. One whose file is from before Spine
    noted the user's questions keeps waiting: its file will be written anew. Chats the model cannot
    answer to come last the next time and are given up after TRIES runs, so that they never keep
    others waiting."""
    waiting = store.waiting()
    todo = [chat for chat in chats if chat.chat_id in waiting and chat.asked is not None]
    store.mark_read([chat for chat in todo if not _says_something(chat)])
    tries: dict[str, int] = json.loads(store.get_meta(FAILED) or "{}")
    todo = [chat for chat in todo if _says_something(chat)]
    todo.sort(key=lambda c: (tries.get(c.chat_id, 0), c.group, c.date, c.chat_id))
    outcome = Outcome()
    for (_, group), members in groupby(
        todo, key=lambda chat: (tries.get(chat.chat_id, 0), chat.group)
    ):

        def ask(packet: list[Chat], group: str = group) -> Reply:
            notebook = [
                f"[{q.id}] {q.text} ({q.about})" + (" - settled" if q.state == "done" else "")
                for q in _notebook(store, group, packet, now)
            ]
            shown = [_shown(f"c{n}", chat) for n, chat in enumerate(packet, 1)]
            system = load_prompt("news", language=language, **likes().for_prompt)
            return model.ask_json(
                system, f"{fenced('notebook', notebook)}\n\n{fenced('chats', shown)}", Reply, tally
            )

        for packet in packets(list(members), lambda chat: len(_shown("c00", chat)), PACKET):
            try:
                for part, reply in in_parts(packet, ask):
                    with store.transaction():
                        if isinstance(reply, InvalidAnswer):
                            outcome.errors.append(str(reply))
                            _failed(store, part, tries)
                        else:
                            _take(store, reply, part, likes(), now, outcome)
                            store.mark_read(part)
            except Unreachable as exc:
                outcome.errors.append(str(exc))
                return outcome
    return outcome


def _failed(store: Store, chats: Sequence[Chat], tries: dict[str, int]) -> None:
    for chat in chats:
        tries[chat.chat_id] = tries.get(chat.chat_id, 0) + 1
    store.mark_read([chat for chat in chats if tries[chat.chat_id] >= TRIES])
    store.set_meta(FAILED, json.dumps({id: n for id, n in tries.items() if n < TRIES}))


def _take(
    store: Store, reply: Reply, chats: Sequence[Chat], likes: Taste, now: str, outcome: Outcome
) -> None:
    marked = {f"c{n}": chat for n, chat in enumerate(chats, 1)}
    for again in reply.again:
        chat, question = marked.get(f"c{number(again.chat)}"), store.get(again.id.strip("[] "))
        if chat is not None and question is not None:
            _again(store, question, chat, outcome)
    for new in reply.new:
        chat = marked.get(f"c{number(new.chat)}")
        text = " ".join(new.question.split())
        if chat is None or not text or likes.forbids(text):
            continue
        known = next((q for q in _known(store, now) if plain(q.text) == plain(text)), None)
        if known is not None:
            _again(store, known, chat, outcome)
        else:
            store.add(text, " ".join(new.about.split()), [chat], now=now)
            outcome.new += 1


def _again(store: Store, question: Question, chat: Chat, outcome: Outcome) -> None:
    """The chat asks the question again. Not so the talk in which an agent asked it: that comes back
    through Spine as a chat as well, and is only noted beside a question that is settled or was
    answered about that day."""
    if question.state == "open" and not any(
        _days(answer.date, chat.date) <= 1 for answer in question.answers
    ):
        store.ask_again(question.id, [chat])
        outcome.again += 1
    else:
        store.mention(question.id, [chat])


def _days(a: str, b: str) -> int:
    return abs((date.fromisoformat(a[:10]) - date.fromisoformat(b[:10])).days)


def _known(store: Store, now: str) -> list[Question]:
    """The open questions and those settled lately."""
    return [
        *store.questions(wiki=HOME),
        *(
            q
            for q in store.questions("done", wiki=HOME)
            if q.answers and _days(q.answers[-1].date, now) <= SETTLED
        ),
    ]


def _says_something(chat: Chat) -> bool:
    return bool(chat.asked or chat.open or chat.decided or chat.rejected)


def _shown(mark: str, chat: Chat) -> str:
    lines = [f"{mark} · {chat.date} · {chat.title[:120]}"]
    named = (
        ("Wanted to know", chat.asked),
        ("Open", chat.open),
        ("Decided", chat.decided),
        ("Rejected", chat.rejected),
    )
    lines += [
        f"  {name}: {' / '.join(item[:200] for item in items[:ITEMS])}"
        for name, items in named
        if items
    ]
    return "\n".join(lines)


def _notebook(store: Store, group: str, packet: Sequence[Chat], now: str) -> list[Question]:
    """The questions of the group: those on a topic of the packet first, then those asked most
    often. One the user entered has no topic, so every group sees it."""
    topics = {chat.topic for chat in packet}
    of_group = [q for q in _known(store, now) if q.topic.partition("/")[0] == group or (q.own and not q.topic)]
    return sorted(of_group, key=lambda q: (q.topic not in topics and not q.own, -len(q.asked_days)))[:NOTEBOOK]
