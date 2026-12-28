"""The chat files of Spine's home wiki (`chats/<year>/*.md`), read only: the head and the short
lists of the summary. The prose of the summary is never read; questions made from it turned out to
be about details."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import yaml

# The headings of Spine's shipped language packs (spine/wiki/lang/*/chat.md). A chat template with
# other headings reads as a file without the sections.
HEADINGS = {
    "Fragen des Nutzers": "asked",
    "User questions": "asked",
    "Offene Fragen": "open",
    "Open questions": "open",
    "Entscheidungen": "decided",
    "Decisions": "decided",
    "Verworfen": "rejected",
    "Rejected": "rejected",
}
_TOPIC = re.compile(r"^`[^`]*` ")  # what a decision or a rejected thing starts with: its topic
_SPINE = "spine:"
# the one in C where PyYAML has it, several times as fast: every page of the app reads the whole wiki
_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


@dataclass(frozen=True)
class Chat:
    chat_id: str
    source: str
    title: str
    date: str  # YYYY-MM-DD, always a real day
    topics: tuple[str, ...]  # the main one first
    fingerprint: str  # of the chat itself: a summary written anew keeps it
    path: str  # relative to the wiki
    asked: tuple[str, ...] | None  # None: the file is from before Spine noted the user's questions
    open: tuple[str, ...] = ()
    decided: tuple[str, ...] = ()
    rejected: tuple[str, ...] = ()

    @property
    def topic(self) -> str:
        """The first two segments of the main topic, "" without one."""
        return short_topic(self.topics)

    @property
    def group(self) -> str:
        """The tag of the main topic, "" without one."""
        return self.topic.partition("/")[0]


@dataclass(frozen=True)
class WikiRead:
    chats: tuple[Chat, ...]  # oldest first
    unreadable: tuple[str, ...]  # files and folders, relative to the wiki


def short_topic(topics: tuple[str, ...]) -> str:
    return "/".join(topics[0].split("/")[:2]) if topics else ""


def read_yaml(text: str) -> Any:
    return yaml.load(text, _Loader)


def read_wiki(home: Path) -> WikiRead:
    chats, unreadable = [], []
    files: list[Path] = []
    for folder in sorted(home.glob("chats/*/")):
        try:
            files += [folder / name for name in sorted(os.listdir(folder)) if name.endswith(".md")]
        except OSError:
            unreadable.append(folder.relative_to(home).as_posix())
    for file in files:
        if file.name == "README.md":  # Spine's list of the year
            continue
        path = file.relative_to(home).as_posix()
        try:
            chat = _chat(file.read_text(encoding="utf-8"), path)
        except (OSError, UnicodeDecodeError, yaml.YAMLError, ValueError):
            unreadable.append(path)
            continue
        if chat is not None:
            chats.append(chat)
    chats.sort(key=lambda chat: (chat.date, chat.chat_id))
    return WikiRead(tuple(chats), tuple(unreadable))


def _chat(text: str, path: str) -> Chat | None:
    """The chat of a file, None for a page of a person. ValueError: no front matter, or a key is
    missing."""
    start, _, rest = text.partition("---\n")
    head, end, body = rest.partition("\n---\n")
    if start or not end:
        raise ValueError("no front matter")
    front = read_yaml(head)
    if not isinstance(front, dict):
        raise ValueError("no front matter")
    if not str(front.get("author") or "").startswith(_SPINE):
        return None
    lists = _lists(body)
    topics = front.get("topics") or []
    return Chat(
        chat_id=_text(front, "chat_id"),
        source=str(front.get("source") or _text(front, "chat_id").partition(":")[0]),
        title=" ".join(str(front.get("title") or "").split()),
        date=date.fromisoformat(_text(front, "chat_date")[:10]).isoformat(),
        topics=tuple(topic for topic in topics if isinstance(topic, str))
        if isinstance(topics, list)
        else (),
        fingerprint=_text(front, "content_fingerprint"),
        path=path,
        asked=lists.get("asked"),
        open=lists.get("open", ()),
        decided=lists.get("decided", ()),
        rejected=lists.get("rejected", ()),
    )


def _text(front: Mapping[str, Any], key: str) -> str:
    value = front.get(key)
    if value is None or value == "":
        raise ValueError(f"{key} is missing")
    return str(value)  # an unquoted date is a date for YAML


def _lists(body: str) -> dict[str, tuple[str, ...]]:
    found: dict[str, list[str]] = {}
    current: list[str] | None = None
    name = None
    for line in body.splitlines():
        if line.startswith("## "):
            name = HEADINGS.get(line[3:].strip())
            current = None if name is None else found.setdefault(name, [])
        elif current is not None and line.startswith("- "):
            item = line[2:].strip()
            current.append(_TOPIC.sub("", item) if name in ("decided", "rejected") else item)
    return {name: tuple(items) for name, items in found.items()}
