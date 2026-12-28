"""Questions from what Spine's topic pages list as contradictions: statements that cannot both hold,
while no source says which one does. The entries come from the page data Spine keeps beside each
page (`_meta/pages/**/*.json`), read only, so neither the language nor the look of a page matters.

An entry is judged once: the language model says whether the user has to decide it. It is known again
by its topic and sources, and by a likeness of its words, which a page written anew changes; its
subject tells it from another one with the same sources, and a source that is the correction of a
question says whose it is. A source newer than what the user decided opens it again: it is judged
anew. When it leaves the page, its question leaves too, unless the user answered it. What became of a
question waits for Spine meanwhile (corrections.py)."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from functools import cached_property
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel

from colliculus.chats import read_yaml
from colliculus.llm import InvalidAnswer, LLMTally, Model, Unreachable, load_prompt
from colliculus.material import Outcome, fenced, in_parts, packets, plain
from colliculus.store import FOLDER, Evidence, Judged, Store, subject_key
from colliculus.taste import Taste

PACKET = 30_000  # characters of entries in one call
PAGES = "_meta/pages"
# Spine takes an entry off the page data while it builds the page anew, longer when that fails
GONE_AFTER = timedelta(hours=24)
# Spine's name for the answer to a question of ours, a further one to the same question numbered
OURS = re.compile(r"corrections/.*-colliculus-([a-z0-9]+)(?:-\d+)?")


@dataclass(frozen=True)
class Source:
    # as Spine names it: "2026/s-1" for a chat, "@home/shed.md" for a page, "corrections/shed" for
    # what someone cleared up
    ref: str
    path: str  # relative to the wiki
    chat_id: str  # of a page or a correction: its ref
    date: str  # "" when it is not known
    title: str


@dataclass(frozen=True)
class Claim:
    text: str
    sources: tuple[Source, ...]


@dataclass(frozen=True)
class Conflict:
    topic: str
    subject: str
    claims: tuple[Claim, ...]

    @cached_property
    def marks(self) -> frozenset[str]:
        """What it is known by: its topic with each source, hashed, so that they may stay as long as
        the entry stands, also when no question came of it."""
        return frozenset(
            self._mark(source.ref) for claim in self.claims for source in claim.sources
        )

    def _mark(self, ref: str) -> str:
        return hashlib.sha256(f"{self.topic}|{ref}".encode()).hexdigest()[:16]

    def newer(self, judged: Judged) -> bool:
        """Whether a source has joined it from a day after the user decided on `judged`, other than
        the correction of that very question. Beside an answer none counts: what stands there agrees
        with the user."""

        def agrees(claim: Claim) -> bool:
            return judged.answered and any(_whose(s.ref) == judged.question for s in claim.sources)

        return bool(judged.decided) and any(
            source.date > judged.decided
            and self._mark(source.ref) not in judged.marks
            and _whose(source.ref) != judged.question
            for claim in self.claims
            if not agrees(claim)
            for source in claim.sources
        )

    @cached_property
    def settled_by(self) -> frozenset[str]:
        """The questions whose corrections it cites."""
        refs = (source.ref for claim in self.claims for source in claim.sources)
        return frozenset(id for ref in refs if (id := _whose(ref)))

    @property
    def data(self) -> dict[str, Any]:
        """What the agent and the pages show of it, and what Spine knows it by."""
        refs = dict.fromkeys(source.ref for claim in self.claims for source in claim.sources)
        return {
            "topic": self.topic,
            "subject": self.subject,
            "sources": list(refs),
            "claims": [
                {
                    "text": claim.text,
                    "sources": [
                        {"date": s.date, "title": s.title, "path": s.path} for s in claim.sources
                    ],
                }
                for claim in self.claims
            ],
        }


def _whose(ref: str) -> str:
    """The question whose correction the source is, "" when it is none of ours."""
    ours = OURS.fullmatch(ref)
    return f"q-{ours[1]}" if ours else ""


@dataclass(frozen=True)
class ConflictRead:
    conflicts: tuple[Conflict, ...]
    pages: int  # read
    unreadable: tuple[str, ...]  # relative to the wiki


class Found(BaseModel):
    number: int
    question: str
    about: str


class Reply(BaseModel):
    questions: list[Found]


def read_conflicts(folder: Path) -> ConflictRead:
    conflicts: list[Conflict] = []
    pages, unreadable = 0, []
    for file in sorted(folder.glob(f"{PAGES}/**/*.json")):
        try:
            conflicts += _conflicts(folder, json.loads(file.read_text(encoding="utf-8")))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            unreadable.append(file.relative_to(folder).as_posix())
            continue
        pages += 1
    return ConflictRead(tuple(conflicts), pages, tuple(unreadable))


def _conflicts(folder: Path, data: Mapping[str, Any]) -> list[Conflict]:
    return [
        Conflict(
            topic=str(data["topic"]),
            subject=" ".join(str(entry["subject"]).split()),
            claims=tuple(
                Claim(
                    " ".join(str(claim["text"]).split()),
                    tuple(_source(folder, str(ref)) for ref in claim["sources"]),
                )
                for claim in entry["claims"]
            ),
        )
        for entry in data["content"].get("conflicts", ())
    ]


def _source(folder: Path, ref: str) -> Source:
    day = ""
    if ref.startswith("@"):
        path = ref[1:]
    elif ref.startswith("corrections/"):
        path, day = f"_{ref}.md", ref.removeprefix("corrections/")  # its name may start with the day
    else:
        path = f"chats/{ref}.md"
    front = _front(folder, path)
    day = str(front.get("chat_date") or front.get("updated") or day)[:10]
    try:
        day = date.fromisoformat(day).isoformat()
    except ValueError:
        day = ""
    return Source(
        ref=ref,
        path=path,
        chat_id=str(front.get("chat_id") or ref),
        date=day,
        title=" ".join(str(front.get("title") or "").split()),
    )


def _front(folder: Path, path: str) -> Mapping[str, Any]:
    """The front matter of a file of the wiki; {} without one, and for a path that leads out of the
    wiki, which others may write too."""
    file = (folder / path).resolve()
    if not file.is_relative_to(folder.resolve()):
        return {}
    try:
        start, _, rest = file.read_text(encoding="utf-8").partition("---\n")
        head, end, _ = rest.partition("\n---\n")
        front = read_yaml(head) if end and not start else None
    except (OSError, UnicodeDecodeError, yaml.YAMLError, ValueError):
        return {}
    return front if isinstance(front, dict) else {}


def sync(store: Store, wiki: str, folder: Path, now: str) -> list[Conflict]:
    """Bring the store in line with the pages of `wiki` in `folder`, without the language model; the
    entries nobody judged yet. One has left its page once every look for GONE_AFTER missed it. While
    a page cannot be read, or there is none, nothing leaves. When another wiki has the name now, say
    that of another Spine, all that was judged in the old one leaves at once."""
    read, here = read_conflicts(folder), str(folder.resolve())
    with store.transaction():
        before = store.get_meta(FOLDER + wiki)
        if before != here:
            for judged in store.judged(wiki) if before is not None else ():
                store.unjudge(judged)
            store.set_meta(FOLDER + wiki, here)
        pairs, gone, new = _matched(store.judged(wiki), read.conflicts)
        for judged, conflict in pairs:
            store.renew(judged, conflict.marks, conflict.data)
        if read.pages and not read.unreadable:
            for judged in gone:
                if store.missed(judged, now) >= GONE_AFTER:
                    store.unjudge(judged)
            store.forget_sources(wiki, lambda path: (folder / path).exists())
    return new


def _matched(
    known: Sequence[Judged], conflicts: Sequence[Conflict]
) -> tuple[list[tuple[Judged, Conflict]], list[Judged], list[Conflict]]:
    """Which entry is which. The best fit first, each once."""
    fits = [
        (fit, i, j)
        for i, judged in enumerate(known)
        for j, conflict in enumerate(conflicts)
        if (fit := _fit(judged, conflict)) is not None
    ]
    pairs: dict[int, int] = {}
    for _, i, j in sorted(fits, key=lambda found: ([-n for n in found[0]], found[1], found[2])):
        if i not in pairs and j not in pairs.values():
            pairs[i] = j
    taken = set(pairs.values())
    return (
        [(known[i], conflicts[j]) for i, j in pairs.items()],
        [judged for i, judged in enumerate(known) if i not in pairs],
        [conflict for j, conflict in enumerate(conflicts) if j not in taken],
    )


def _fit(judged: Judged, conflict: Conflict) -> tuple[int, ...] | None:
    """How well they fit, the greater the better; None: not at all. They fit with the same marks or
    two in common when the words are alike too (_alike), with one and the same subject, and when the
    entry cites the correction of the question. Of an entry the model left out the words are not
    known, so its sources decide. The same subject counts most: entries of a topic may have the same sources, and one
    may cite the correction of another. One the user decided on is another one, thus open again, once
    a newer source has joined it. tests/fixtures/same-contradiction.json, which Spine has too, holds
    the rule."""
    common = len(judged.marks & conflict.marks)
    equal = judged.marks == conflict.marks
    subject = judged.subject == subject_key(conflict.subject)
    cited = judged.topic == conflict.topic and judged.question in conflict.settled_by
    sources = equal or common >= (1 if subject else 2)
    # the words last, they take longest: every known entry meets every entry of the wiki here
    if not (cited or (sources and (subject or not judged.text or _alike(judged.text, conflict)))):
        return None
    if conflict.newer(judged):
        return None
    return subject and equal, subject, cited, equal, bool(judged.text), common


def _alike(subject: str, conflict: Conflict) -> bool:
    """Whether more than half of the words of `subject` that say something, those with four letters
    or a digit, stand in the entry; one in another form counts, by its first five letters. Spine
    tells by the same rule which entry a correction is about (spine/wiki/corrections.py)."""
    said = _words(" ".join([conflict.subject, *(claim.text for claim in conflict.claims)]))
    starts = {word[:5] for word in said if len(word) >= 5}
    words = {word for word in _words(subject) if len(word) >= 4 or any(map(str.isdigit, word))}
    hits = sum(word in said or (len(word) >= 5 and word[:5] in starts) for word in words)
    return 2 * hits > len(words)


def _words(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", unicodedata.normalize("NFC", text).casefold()))


def find_contradictions(
    store: Store,
    model: Model,
    wiki: str,
    conflicts: Sequence[Conflict],
    *,
    likes: Callable[[], Taste],
    language: str,
    now: str,
    tally: LLMTally,
) -> Outcome:
    """Have the entries `conflicts` (from sync) judged: those the user has to decide become
    questions in the list of `wiki`. What the model cannot answer to is left out; what the endpoint
    cut short waits for the next run."""
    outcome = Outcome()

    def ask(packet: list[Conflict]) -> Reply:
        system = load_prompt("contradictions", language=language, **likes().for_prompt)
        lines = [_shown(number, conflict) for number, conflict in enumerate(packet, 1)]
        return model.ask_json(system, fenced("contradictions", lines), Reply, tally)

    for packet in packets(conflicts, lambda conflict: len(_shown(100, conflict)), PACKET):
        try:
            for part, reply in in_parts(packet, ask):
                with store.transaction():
                    if isinstance(reply, InvalidAnswer):
                        outcome.errors.append(str(reply))
                        reply = Reply(questions=[])
                    _take(store, wiki, reply, part, likes(), now, outcome)
        except Unreachable as exc:
            outcome.errors.append(str(exc))
            break
    return outcome


def _take(
    store: Store,
    wiki: str,
    reply: Reply,
    conflicts: Sequence[Conflict],
    likes: Taste,
    now: str,
    outcome: Outcome,
) -> None:
    found = {entry.number: entry for entry in reversed(reply.questions)}
    for number, conflict in enumerate(conflicts, 1):
        entry, id = found.get(number), None
        text = " ".join(entry.question.split()) if entry else ""
        # one that is answered already waits for the run only: its entry may be open again
        there = {plain(q.text) for q in store.questions(wiki=wiki) if not q.answers}
        if text and not likes.forbids(text) and plain(text) not in there:
            sources = {s.chat_id: s for claim in conflict.claims for s in claim.sources}
            id = store.add(
                text,
                " ".join(entry.about.split()),
                [
                    Evidence(s.chat_id, s.date, s.title, s.path, (conflict.topic,), False)
                    for s in sources.values()
                ],
                now=now,
                wiki=wiki,
                asked=False,
            )
            outcome.new += 1
        store.judge(wiki, conflict.marks, id, conflict.data)


def _shown(number: int, conflict: Conflict) -> str:
    lines = [f"{number} · {conflict.topic} · {conflict.subject[:200]}"]
    for claim in conflict.claims:
        days = ", ".join(sorted({source.date for source in claim.sources if source.date}))
        lines.append(f"  - {days or 'no date'}: {claim.text[:600]}")
    return "\n".join(lines)
