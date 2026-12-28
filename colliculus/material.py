"""What the ways to questions share: chats packed into calls, texts of the wiki fenced off as data,
and what came out."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field

from colliculus.llm import InvalidAnswer, Refused

NOTHING = "(nothing yet)"
HALVINGS = 2  # a packet the model cannot answer is tried in halves, and these in halves again
_MARK = re.compile(
    r"</?(?=(?:questions|chats|notebook|talk|own|so_far|reactions|likes|never|contradictions)\b)", re.IGNORECASE
)


@dataclass
class Outcome:
    new: int = 0
    again: int = 0
    errors: list[str] = field(default_factory=list)


def fenced(mark: str, lines: Iterable[str]) -> str:
    """The lines between <mark> and </mark>; a mark within them loses its bracket, so no text can
    end the block."""
    return f"<{mark}>\n" + "\n".join(_MARK.sub("(", line) for line in lines) + f"\n</{mark}>"


def packets[T](items: Sequence[T], size: Callable[[T], int], limit: int) -> list[list[T]]:
    """`items` in their order, in packets of at most `limit` characters; one that is longer is alone
    in its packet."""
    packed: list[list[T]] = []
    used = 0
    for item in items:
        length = size(item) + 1
        if not packed or used + length > limit:
            packed.append([])
            used = 0
        packed[-1].append(item)
        used += length
    return packed


def in_parts[T, R](
    packet: list[T], ask: Callable[[list[T]], R], halvings: int = HALVINGS
) -> Iterator[tuple[list[T], R | InvalidAnswer]]:
    """Ask about `packet`; when the model has no usable answer, about its halves, and when the endpoint
    refuses it, which costs little, down to single items. Each part comes with its reply, or with the
    InvalidAnswer that remained. Unreachable rises at once."""
    try:
        reply = ask(packet)
    except InvalidAnswer as exc:
        if len(packet) == 1 or not (halvings or isinstance(exc, Refused)):
            yield packet, exc
            return
        middle = (len(packet) + 1) // 2
        left = halvings - (not isinstance(exc, Refused))
        yield from in_parts(packet[:middle], ask, left)
        yield from in_parts(packet[middle:], ask, left)
        return
    yield packet, reply


def number(text: str) -> str:
    """The digits of a reference as models write it: "#12", "[12]", "c12"."""
    return "".join(re.findall(r"\d+", text)[:1])


def plain(text: str) -> str:
    """The words of a question alone, to tell whether two are the same text."""
    return " ".join(re.findall(r"\w+", text.casefold()))
