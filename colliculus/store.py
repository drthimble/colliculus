"""The questions of one user, in one SQLite file: each with the chats it comes from and the answers
to it, the chats read so far, and what the user did lately. Of a deleted question nothing stays,
except of one from a contradiction: its subject, topic and sources, until the entry has left its page
(table correction). The web pages, the MCP tools and the run share one Store from several threads; a
lock lets one in at a time."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import threading
import unicodedata
from collections import Counter
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from colliculus.chats import Chat, short_topic
from colliculus.material import plain

ALPHABET = "23456789abcdefghjkmnpqrstuvwxyz"  # no 0/o, 1/l/i
RECURRING_DAYS = 3  # asked on this many days, a question is one the user keeps coming back to
MOST_DAYS = 365  # the longest a repeated question may stay away after an answer
HOME = "home"  # the list of the home wiki; the others are named as their sink in spine.toml
FOLDER = "folder:"  # meta: the folder the wiki of that name was in at the last look

WAIT = 5000  # milliseconds for another program that has the database open

_SCHEMA = """
CREATE TABLE IF NOT EXISTS question (
  id TEXT PRIMARY KEY, wiki TEXT NOT NULL, text TEXT NOT NULL, about TEXT NOT NULL, state TEXT NOT NULL,
  parent TEXT REFERENCES question(id) ON DELETE SET NULL, depth INTEGER NOT NULL, created TEXT NOT NULL,
  hidden_until TEXT, offered_at TEXT);
CREATE TABLE IF NOT EXISTS evidence (
  question TEXT NOT NULL REFERENCES question(id) ON DELETE CASCADE, chat_id TEXT NOT NULL, date TEXT NOT NULL,
  title TEXT NOT NULL, path TEXT NOT NULL, topics TEXT NOT NULL,
  asked INTEGER NOT NULL,  -- 0: background a follow-up question took over
  PRIMARY KEY (question, chat_id));
CREATE TABLE IF NOT EXISTS answer (
  id INTEGER PRIMARY KEY AUTOINCREMENT, question TEXT NOT NULL REFERENCES question(id) ON DELETE CASCADE,
  date TEXT NOT NULL, text TEXT NOT NULL, result TEXT NOT NULL, handled INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS chat (
  chat_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, since TEXT NOT NULL, read INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS reaction (
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, text TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS conflict (  -- the contradictions of a wiki that were judged
  id INTEGER PRIMARY KEY AUTOINCREMENT, wiki TEXT NOT NULL, marks TEXT NOT NULL,
  question TEXT REFERENCES question(id) ON DELETE SET NULL,  -- NULL: none became of it, or it was deleted
  data TEXT NOT NULL);  -- its subject, topic, sources and claims, "" without a question
CREATE TABLE IF NOT EXISTS correction (  -- what became of a contradiction, for Spine to fetch
  conflict INTEGER PRIMARY KEY REFERENCES conflict(id) ON DELETE CASCADE,  -- goes when the entry leaves its page
  question TEXT NOT NULL, wiki TEXT NOT NULL,
  topic TEXT NOT NULL, subject TEXT NOT NULL, sources TEXT NOT NULL,  -- "", "", "[]" until renew knows them
  date TEXT NOT NULL, text TEXT);  -- what the agent reported; NULL: deleted, or never again
CREATE TABLE IF NOT EXISTS look (  -- how the last look at the pages found a contradiction
  conflict INTEGER PRIMARY KEY REFERENCES conflict(id) ON DELETE CASCADE,
  subject TEXT NOT NULL,  -- its subject_key; "" when it was never seen since this table is there
  missing TEXT);  -- since when no look found it; NULL: it is there
CREATE TABLE IF NOT EXISTS wish (  -- what the user wants of a question; no row: neither
  question TEXT PRIMARY KEY REFERENCES question(id) ON DELETE CASCADE,
  every INTEGER NOT NULL,  -- days from an answer until it comes back; 0: asked once
  own INTEGER NOT NULL);  -- 1: the user entered it
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


@dataclass(frozen=True)
class Evidence:
    chat_id: str
    date: str
    title: str
    path: str
    topics: tuple[str, ...]
    asked: bool  # the user asked it there; False: background a follow-up question took over


@dataclass(frozen=True)
class Answer:
    id: int
    date: str
    text: str
    result: str  # what came out of it, "" until handled
    handled: bool  # follow-up questions were thought about


@dataclass(frozen=True)
class Question:
    id: str
    text: str
    about: str
    state: str  # "open" or "done"
    parent: str | None  # the question whose answer it came from
    depth: int  # 1 for the first of a chain
    created: str
    hidden_until: str | None  # a day; until then it is not offered
    offered_at: str | None
    evidence: tuple[Evidence, ...]
    answers: tuple[Answer, ...]
    wiki: str = HOME  # whose list it is in
    subject: str = ""  # of the contradiction it asks about
    claims: tuple[dict[str, Any], ...] = ()  # its sides: text, sources (date, title, path)
    every: int = 0  # days from an answer until it comes back; 0: asked once
    own: bool = False  # the user entered it

    @property
    def asked_days(self) -> tuple[str, ...]:
        return tuple(sorted({e.date for e in self.evidence if e.asked}))

    @property
    def recurring(self) -> bool:
        return len(self.asked_days) >= RECURRING_DAYS

    def talked_about(self, day: str) -> bool:
        """Whether a chat of that day about it is the talk in which an agent asked it, which comes
        back through Spine as a chat as well: it was answered about then."""
        return any(days_between(answer.date, day) <= 1 for answer in self.answers)

    @property
    def topic(self) -> str:
        """The topic most of its chats share, "" without one."""
        topics = Counter(short for e in self.evidence if (short := short_topic(e.topics)))
        return topics.most_common(1)[0][0] if topics else ""


@dataclass(frozen=True)
class Judged:
    """A contradiction the language model has judged; `marks` and `subject` tell it from the
    others."""

    id: int
    marks: frozenset[str]
    question: str | None  # also one the user deleted, while Spine is told
    subject: str = ""  # its subject_key, "" when it is not known
    topic: str = ""  # this and `text` are known for one with a question
    text: str = ""  # its subject as the page words it
    decided: str = ""  # the day the user answered the question or put it away, in UTC as Spine's days
    answered: bool = False  # they answered it and did not put it away since


def clean_id(text: str) -> str:
    """The id as it is stored, from the ways agents and people write it: "Q-7F3K", "7f3k"."""
    text = text.strip().lower()
    return text if text.startswith("q-") else f"q-{text}"


def subject_key(text: str) -> str:
    """A subject to compare, whatever its case and blanks; hashed, so that it may stay as `marks`
    do."""
    text = " ".join(unicodedata.normalize("NFC", text).split()).casefold()
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def days_between(a: str, b: str) -> int:
    return abs((date.fromisoformat(a[:10]) - date.fromisoformat(b[:10])).days)


def _draw() -> str:
    return "q-" + "".join(secrets.choice(ALPHABET) for _ in range(4))


def _back(answered: str, every: int) -> str:
    """The day a question answered then comes back."""
    return (date.fromisoformat(answered[:10]) + timedelta(days=every)).isoformat()


class Store:
    def __init__(self, path: Path) -> None:
        self._lock = threading.RLock()
        self._depth = 0
        self._deleted = False  # and the write-ahead log not emptied since
        with suppress(OSError):  # a new file is the user's alone; its -wal and -shm take its mode
            os.close(os.open(path, os.O_CREAT | os.O_EXCL, 0o600))
        self._con = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._con.row_factory = sqlite3.Row
        try:
            self._con.execute("PRAGMA journal_mode = WAL")
            self._con.execute("PRAGMA foreign_keys = ON")
            # a deleted question leaves no text in the file either
            self._con.execute("PRAGMA secure_delete = ON")
            self._con.executescript(_SCHEMA)
        except sqlite3.Error:
            self._con.close()
            raise

    def close(self) -> None:
        with self._lock:
            self._con.close()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """All or nothing; within another transaction it is part of that one. What it deleted also
        leaves the write-ahead log, while another program reads with the next one after that."""
        with self._lock:
            if self._depth == 0:
                self._con.execute("BEGIN IMMEDIATE")
            self._depth += 1
            try:
                yield
                if self._depth == 1:
                    self._con.execute("COMMIT")
            except BaseException:
                # after some errors SQLite has rolled back by itself
                if self._depth == 1 and self._con.in_transaction:
                    self._con.execute("ROLLBACK")
                raise
            finally:
                self._depth -= 1
            if self._depth == 0 and self._deleted:
                self._empty_log()

    def _empty_log(self) -> None:
        """Does not wait for a reader, nor raise: what was to be stored is stored."""
        try:
            self._con.execute("PRAGMA busy_timeout = 0")
            busy = self._con.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]
            self._deleted = bool(busy)
        except sqlite3.Error:
            pass  # still marked, so the next transaction tries again
        finally:
            self._con.execute(f"PRAGMA busy_timeout = {WAIT}")

    # --- questions ---

    def questions(self, state: str = "open", *, wiki: str | None = None) -> list[Question]:
        """Those of one wiki's list, or of all."""
        with self.transaction():
            rows = self._con.execute(
                "SELECT * FROM question WHERE state = ? AND wiki = COALESCE(?, wiki)"
                " ORDER BY created, rowid",
                (state, wiki),
            ).fetchall()
            return [self._question(row) for row in rows]

    def last_born(self) -> tuple[str, int] | None:
        """When questions last came up, and how many of them came then; None without one. A
        deleted question does not count."""
        with self.transaction():
            row = self._con.execute(
                "SELECT created, COUNT(*) AS number FROM question"
                " WHERE created = (SELECT MAX(created) FROM question) GROUP BY created"
            ).fetchone()
            return None if row is None else (row["created"], row["number"])

    def last_answered(self) -> str | None:
        """When a question was last answered; None while none was."""
        with self.transaction():
            return self._con.execute("SELECT MAX(date) FROM answer").fetchone()[0]

    def get(self, id: str) -> Question | None:
        with self.transaction():
            row = self._con.execute(
                "SELECT * FROM question WHERE id = ?", (clean_id(id),)
            ).fetchone()
            return None if row is None else self._question(row)

    def _question(self, row: sqlite3.Row) -> Question:
        evidence = self._con.execute(
            "SELECT * FROM evidence WHERE question = ? ORDER BY date, chat_id", (row["id"],)
        )
        answers = self._con.execute(
            "SELECT * FROM answer WHERE question = ? ORDER BY id", (row["id"],)
        )
        conflict = self._con.execute(
            "SELECT data FROM conflict WHERE question = ? AND data <> ''", (row["id"],)
        ).fetchone()
        wish = self._con.execute(
            "SELECT every, own FROM wish WHERE question = ?", (row["id"],)
        ).fetchone()
        sides = {"subject": "", "claims": []} if conflict is None else json.loads(conflict["data"])
        return Question(
            id=row["id"],
            text=row["text"],
            about=row["about"],
            state=row["state"],
            parent=row["parent"],
            depth=row["depth"],
            created=row["created"],
            hidden_until=row["hidden_until"],
            offered_at=row["offered_at"],
            evidence=tuple(
                Evidence(
                    e["chat_id"],
                    e["date"],
                    e["title"],
                    e["path"],
                    tuple(json.loads(e["topics"])),
                    bool(e["asked"]),
                )
                for e in evidence
            ),
            answers=tuple(
                Answer(a["id"], a["date"], a["text"], a["result"], bool(a["handled"]))
                for a in answers
            ),
            wiki=row["wiki"],
            subject=sides["subject"],
            claims=tuple(sides["claims"]),
            every=wish["every"] if wish else 0,
            own=bool(wish and wish["own"]),
        )

    def add(
        self,
        text: str,
        about: str,
        chats: Sequence[Chat | Evidence],
        *,
        now: str,
        wiki: str = HOME,
        asked: bool = True,
    ) -> str:
        with self.transaction():
            id = self._insert(wiki, text, about, None, 1, now)
            self._evidence(id, chats, asked=asked)
            return id

    def add_own(self, text: str, about: str, every: int, now: str) -> tuple[str, bool]:
        """A question the user enters, word for word: its id, and whether it is new. One that is
        open already is made theirs instead, with the number of days unless that is 0."""
        text = " ".join(text.split())
        with self.transaction():
            known = next((q for q in self.questions(wiki=HOME) if plain(q.text) == plain(text)), None)
            id = known.id if known else self._insert(HOME, text, " ".join(about.split()), None, 1, now)
            self._con.execute(
                "INSERT INTO wish VALUES (?, 0, 1) ON CONFLICT DO UPDATE SET own = 1", (id,)
            )
            if every:
                self.repeat(id, every)
            return id, known is None

    def repeat(self, id: str, every: int) -> bool:
        """Have a question come back `every` days after each answer; until that is 0 again it cannot
        be deleted. One that was answered already comes back counted from its last answer, or is
        settled with 0. False: there is none, or it is in the list of a wiki, where each is asked
        once."""
        if not 0 <= every <= MOST_DAYS:
            raise ValueError(f"0 to {MOST_DAYS} days")
        with self.transaction():
            question = self.get(id)
            if question is None or (every and question.wiki != HOME):
                return False
            if every == question.every:
                return True
            self._con.execute(
                "INSERT INTO wish VALUES (?, ?, 0) ON CONFLICT DO UPDATE SET every = excluded.every",
                (question.id, every),
            )
            self._con.execute("DELETE FROM wish WHERE every = 0 AND own = 0")
            if question.answers:
                last = question.answers[-1]
                # an answer that waits for the run is settled there
                state = "open" if every or not last.handled else "done"
                self._con.execute(
                    "UPDATE question SET state = ?, hidden_until = ? WHERE id = ?",
                    (state, _back(last.date, every) if every else None, question.id),
                )
            return True

    def _insert(
        self, wiki: str, text: str, about: str, parent: str | None, depth: int, now: str
    ) -> str:
        # Spine knows a correction by the id of its question, so that one is not given again either
        taken = "SELECT 1 FROM question WHERE id = ?1 UNION SELECT 1 FROM correction WHERE question = ?1"
        while self._con.execute(taken, (id := _draw(),)).fetchone():
            pass
        self._con.execute(
            "INSERT INTO question (id, wiki, text, about, state, parent, depth, created) "
            "VALUES (?, ?, ?, ?, 'open', ?, ?, ?)",
            (id, wiki, text, about, parent, depth, now),
        )
        return id

    def _evidence(
        self, id: str, chats: Sequence[Chat | Evidence], *, asked: bool = True) -> None:
        self._con.executemany(
            "INSERT INTO evidence VALUES (?, ?, ?, ?, ?, ?, "
            + (
                "1) ON CONFLICT DO UPDATE SET asked = 1, date = excluded.date"
                if asked
                else "0) ON CONFLICT DO NOTHING"
            ),
            [
                (id, c.chat_id, c.date, c.title, c.path, json.dumps(c.topics, ensure_ascii=False))
                for c in chats
            ],
        )

    def _is_open(self, id: str) -> bool:
        return (
            self._con.execute(
                "SELECT 1 FROM question WHERE id = ? AND state = 'open'", (id,)
            ).fetchone()
            is not None
        )

    def ask_again(self, id: str, chats: Sequence[Chat]) -> bool:
        """The user asked it in these chats too. False: it is gone or done meanwhile."""
        with self.transaction():
            if not self._is_open(id := clean_id(id)):
                return False
            self._evidence(id, chats)
            return True

    def mention(self, id: str, chats: Sequence[Chat]) -> None:
        """These chats are about the question, but the user did not ask it there."""
        with self.transaction():
            if self.get(id) is not None:
                self._evidence(clean_id(id), chats, asked=False)

    def later(self, id: str, until: str) -> bool:
        with self.transaction():
            done = self._con.execute(
                "UPDATE question SET hidden_until = ? WHERE id = ? AND state = 'open'",
                (until, clean_id(id)),
            )
            return done.rowcount == 1

    def offered(self, ids: Sequence[str], now: str) -> None:
        with self.transaction():
            self._con.executemany(
                "UPDATE question SET offered_at = ? WHERE id = ?",
                [(now, clean_id(id)) for id in ids],
            )

    def delete(self, id: str, now: str) -> str | None:
        """Delete a question with all that belongs to it, as the user wants it; its text, None when
        there is no such question or it is one to repeat. A contradiction it came from is to leave
        its page: that is noted for Spine, with its subject, topic and sources."""
        with self.transaction():
            question = self.get(id)
            if question is None or question.every:
                return None
            self._correct(question.id, now, None)
            self._remove(question.id)
            return question.text

    def _remove(self, id: str) -> None:
        self._con.execute("UPDATE conflict SET data = '' WHERE question = ?", (id,))
        self._con.execute("DELETE FROM question WHERE id = ?", (id,))
        self._deleted = True

    def _correct(self, id: str, date: str, text: str | None) -> None:
        """Note for Spine what became of the question, in place of what was noted before; nothing
        for one that came from no contradiction, or whose entry has left its page. Spine tells two
        notes by their dates, to the second, so the later one has a later date whatever the clock
        says."""
        before = self._con.execute(
            "SELECT date FROM correction WHERE question = ?", (id,)
        ).fetchone()
        if before is not None:
            last = datetime.fromisoformat(before["date"])
            if datetime.fromisoformat(date).replace(microsecond=0) <= last.replace(microsecond=0):
                date = (last + timedelta(seconds=1)).isoformat()
        self._con.execute(
            "INSERT OR REPLACE INTO correction"
            " (conflict, question, wiki, topic, subject, sources, date, text)"
            " SELECT id, question, wiki, COALESCE(json_extract(data, '$.topic'), ''),"
            " json_extract(data, '$.subject'), COALESCE(json_extract(data, '$.sources'), '[]'), ?, ?"
            " FROM conflict WHERE question = ? AND data <> ''",
            (date, text, id),
        )

    # --- answers ---

    def answer(
        self, id: str, text: str, now: str, followups: Sequence[str] = ()
    ) -> list[str] | None:
        """Note what came out of a talk. With `followups` (questions that came up in it) the answer
        is settled at once and their ids are returned, else it waits for the run (pending). For a
        contradiction it is noted for Spine as well. None: the question is gone or done."""
        with self.transaction():
            question = self.get(id)
            if question is None or question.state != "open":
                return None
            answer = self._con.execute(
                "INSERT INTO answer (question, date, text, result, handled) VALUES (?, ?, ?, '', 0)",
                (question.id, now, text),
            ).lastrowid
            self._correct(question.id, now, text)
            if question.every:
                self.later(question.id, _back(now, question.every))
            wanted = [
                (clean, question.about) for text_ in followups if (clean := " ".join(text_.split()))
            ]
            return self.settle(answer, text, wanted, now) if wanted else []

    def pending(self) -> list[tuple[Question, Answer]]:
        """The answers whose follow-up questions nobody thought about yet, oldest first."""
        with self.transaction():
            rows = self._con.execute(
                "SELECT id, question FROM answer WHERE handled = 0 ORDER BY id"
            ).fetchall()
            found = []
            for row in rows:
                question = self.get(row["question"])
                found.append(
                    (
                        question,
                        next(answer for answer in question.answers if answer.id == row["id"]),
                    )
                )
            return found

    def settle(
        self, answer_id: int, result: str, followups: Sequence[tuple[str, str]], now: str
    ) -> list[str]:
        """Close an answer: each of `followups` (text, about) becomes a question of its own. The
        answered one is done; one to repeat stays and is hidden since its answer. The
        ids of the new questions; none when the question is gone meanwhile or the answer is settled
        already."""
        with self.transaction():
            row = self._con.execute(
                "SELECT question FROM answer WHERE id = ? AND handled = 0", (answer_id,)
            ).fetchone()
            if row is None:
                return []
            question = self.get(row["question"])
            self._con.execute(
                "UPDATE answer SET result = ?, handled = 1 WHERE id = ?", (result, answer_id)
            )
            if not question.every:
                self._con.execute("UPDATE question SET state = 'done' WHERE id = ?", (question.id,))
            ids = []
            for text, about in followups:
                id = self._insert(
                    question.wiki, text, about, question.id, question.depth + 1, now
                )
                self._con.execute(
                    "INSERT INTO evidence SELECT ?, chat_id, date, title, path, topics, 0 FROM evidence "
                    "WHERE question = ?",
                    (id, question.id),
                )
                ids.append(id)
            return ids

    # --- the chats read so far ---

    def notice(self, chats: Sequence[Chat], now: str) -> None:
        """New chats, and those that changed since, wait to be read."""
        with self.transaction():
            self._con.executemany(
                "INSERT INTO chat VALUES (?, ?, ?, 0) ON CONFLICT DO UPDATE SET"
                " fingerprint = excluded.fingerprint, since = excluded.since, read = 0"
                " WHERE fingerprint <> excluded.fingerprint",
                [(chat.chat_id, chat.fingerprint, now) for chat in chats],
            )

    def waiting(self) -> dict[str, str]:
        """The chats that wait, each with the moment it was first seen so."""
        with self.transaction():
            rows = self._con.execute(
                "SELECT chat_id, since FROM chat WHERE read = 0 ORDER BY chat_id"
            )
            return {row["chat_id"]: row["since"] for row in rows}

    def noticed_since(self, moment: str) -> set[str]:
        """The chats that are new or changed since `moment` (excluded)."""
        with self.transaction():
            return {
                row["chat_id"]
                for row in self._con.execute("SELECT chat_id FROM chat WHERE since > ?", (moment,))
            }

    def mark_read(self, chats: Sequence[Chat]) -> None:
        with self.transaction():
            self._con.executemany(
                "INSERT INTO chat VALUES (?, ?, '', 1) ON CONFLICT DO UPDATE SET"
                " fingerprint = excluded.fingerprint, read = 1",
                [(chat.chat_id, chat.fingerprint) for chat in chats],
            )

    def forget_missing(self, chat_ids: Collection[str]) -> int:
        """Forget every chat of the home wiki that is not in `chat_ids`: what is deleted in Spine
        does not live on here. A question left without a chat goes too, unless the user answered it,
        entered it or has it repeated, or it came from an answer. The number of those."""
        with self.transaction():
            self._con.execute("CREATE TEMP TABLE IF NOT EXISTS present (chat_id TEXT PRIMARY KEY)")
            self._con.execute("DELETE FROM present")
            self._con.executemany(
                "INSERT OR IGNORE INTO present VALUES (?)", [(id,) for id in chat_ids]
            )
            self._con.execute("DELETE FROM chat WHERE chat_id NOT IN (SELECT chat_id FROM present)")
            evidence = self._con.execute(
                "DELETE FROM evidence WHERE chat_id NOT IN (SELECT chat_id FROM present)"
                " AND question IN (SELECT id FROM question WHERE wiki = ?)",
                (HOME,),
            )
            gone = self._con.execute(
                "DELETE FROM question WHERE wiki = ? AND depth = 1"
                " AND id NOT IN (SELECT question FROM evidence)"
                " AND id NOT IN (SELECT question FROM answer)"
                " AND id NOT IN (SELECT question FROM wish)",
                (HOME,),
            )
            self._deleted |= bool(evidence.rowcount or gone.rowcount)
            return gone.rowcount

    # --- the contradictions judged so far ---

    def judged(self, wiki: str) -> list[Judged]:
        with self.transaction():
            rows = self._con.execute(
                "SELECT c.id, c.marks, c.data, COALESCE(c.question, r.question) AS question,"
                " r.topic, r.subject, r.date, r.text, look.subject AS key FROM conflict c"
                " LEFT JOIN correction r ON r.conflict = c.id LEFT JOIN look ON look.conflict = c.id"
                " WHERE c.wiki = ? ORDER BY c.id",
                (wiki,),
            )
            return [self._judged(row) for row in rows]

    def _judged(self, row: sqlite3.Row) -> Judged:
        data = json.loads(row["data"] or "{}")
        subject = data.get("subject") or row["subject"] or ""
        day = datetime.fromisoformat(row["date"]).astimezone(UTC).date() if row["date"] else ""
        return Judged(
            id=row["id"],
            marks=frozenset(json.loads(row["marks"])),
            question=row["question"],
            subject=row["key"] or (subject_key(subject) if subject else ""),
            topic=row["topic"] or data.get("topic", ""),
            text=subject,
            decided=str(day),
            answered=row["text"] is not None,
        )

    def judge(
        self, wiki: str, marks: Collection[str], question: str | None, data: Mapping[str, Any]
    ) -> None:
        """Note a contradiction as judged; without a question nothing of its text is kept."""
        with self.transaction():
            id = self._con.execute(
                "INSERT INTO conflict (wiki, marks, question, data) VALUES (?, ?, ?, ?)",
                (wiki, json.dumps(sorted(marks)), question, _dumped(data) if question else ""),
            ).lastrowid
            self._found(id, data)

    def _found(self, id: int, data: Mapping[str, Any]) -> None:
        self._con.execute(
            "INSERT OR REPLACE INTO look (conflict, subject) VALUES (?, ?)",
            (id, subject_key(data["subject"])),
        )

    def missed(self, judged: Judged, now: str) -> timedelta:
        """A look did not find it on its page: for how long none has. renew ends that; it begins
        anew when the clock went back."""
        with self.transaction():
            row = self._con.execute(
                "SELECT missing FROM look WHERE conflict = ?", (judged.id,)
            ).fetchone()
            if row is not None and row["missing"] is not None:
                since = datetime.fromisoformat(now) - datetime.fromisoformat(row["missing"])
                if since >= timedelta(0):
                    return since
            self._con.execute(
                "INSERT INTO look VALUES (?, ?, ?)"
                " ON CONFLICT DO UPDATE SET missing = excluded.missing",
                (judged.id, judged.subject, now),
            )
            return timedelta(0)

    def renew(self, judged: Judged, marks: Collection[str], data: Mapping[str, Any]) -> None:
        """It stands on its page, maybe worded anew or with other sources; what is noted for Spine follows. An
        answer from before Colliculus noted them is noted now."""
        with self.transaction():
            self._con.execute(
                "UPDATE conflict SET marks = ?, data = CASE WHEN question IS NULL THEN '' ELSE ? END"
                " WHERE id = ?",
                (json.dumps(sorted(marks)), _dumped(data), judged.id),
            )
            self._found(judged.id, data)
            noted = self._con.execute(
                "UPDATE correction SET topic = ?, subject = ?, sources = ? WHERE conflict = ?",
                (data["topic"], data["subject"], _dumped(data["sources"]), judged.id),
            )
            question = self.get(judged.question) if judged.question else None
            if not noted.rowcount and question is not None and question.answers:
                self._correct(question.id, question.answers[-1].date, question.answers[-1].text)

    def unjudge(self, judged: Judged) -> None:
        """It left its page: so does its question, unless the user answered it, and what was noted
        for Spine."""
        with self.transaction():
            question = self.get(judged.question) if judged.question else None
            if question is not None and not question.answers:
                self._remove(question.id)
            self._con.execute("DELETE FROM conflict WHERE id = ?", (judged.id,))
            self._deleted = True

    def forget_sources(self, wiki: str, there: Callable[[str], bool]) -> None:
        """Forget the sources of a wiki's questions whose file is gone."""
        with self.transaction():
            rows = self._con.execute(
                "SELECT DISTINCT path FROM evidence JOIN question ON question.id = evidence.question"
                " WHERE wiki = ?",
                (wiki,),
            ).fetchall()
            gone = [(row["path"], wiki) for row in rows if not there(row["path"])]
            self._con.executemany(
                "DELETE FROM evidence WHERE path = ?"
                " AND question IN (SELECT id FROM question WHERE wiki = ?)",
                gone,
            )
            self._deleted |= bool(gone)

    # --- what the user did lately, and notes of the run ---

    def react(self, kind: str, text: str, now: str) -> None:
        """Remember a reaction ("answer", "later", "delete", "never") until the text on the user's
        taste took it in."""
        with self.transaction():
            self._con.execute(
                "INSERT INTO reaction (kind, text, at) VALUES (?, ?, ?)", (kind, text, now)
            )

    def reactions(self) -> list[tuple[int, str, str]]:
        with self.transaction():
            return [
                tuple(row)
                for row in self._con.execute("SELECT id, kind, text FROM reaction ORDER BY id")
            ]

    def drop_reactions(self, up_to: int) -> None:
        with self.transaction():
            self._con.execute("DELETE FROM reaction WHERE id <= ?", (up_to,))
            self._deleted = True

    def get_meta(self, key: str) -> str | None:
        with self.transaction():
            row = self._con.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            return None if row is None else row["value"]

    def set_meta(self, key: str, value: str) -> None:
        with self.transaction():
            self._con.execute(
                "INSERT INTO meta VALUES (?, ?) ON CONFLICT DO UPDATE SET value = excluded.value",
                (key, value),
            )


def _dumped(data: Mapping[str, Any] | Sequence[str]) -> str:
    return json.dumps(data, ensure_ascii=False)
