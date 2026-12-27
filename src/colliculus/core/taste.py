"""What the user likes to be asked: three small text files the user can read and change at any time.
mine.md is theirs alone, ai.md is kept by the language model from their reactions, never.md lists
the questions never to ask again."""

from __future__ import annotations

import os
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

from colliculus.core.llm import LLMTally, Model, load_prompt
from colliculus.core.material import NOTHING, fenced, plain
from colliculus.core.store import Store

FILES = {"mine": "mine.md", "ai": "ai.md", "never": "never.md"}
ENOUGH = 5  # reactions before the model looks at them
LONGEST = 700  # characters of ai.md
# around reading a file and writing it back: agents call tools in parallel, a run goes on beside
LOCK = threading.RLock()


class Reply(BaseModel):
    text: str


@dataclass(frozen=True)
class Taste:
    mine: str
    ai: str
    never: tuple[str, ...]

    def forbids(self, text: str) -> bool:
        """Whether the user never wants to be asked this again."""
        return plain(text) in {plain(line) for line in self.never}

    @property
    def for_prompt(self) -> dict[str, str]:
        """The values of $taste and $never in the prompts."""
        return {
            "taste": fenced("likes", self.shown.splitlines() or [NOTHING]),
            "never": fenced("never", [f"- {line}" for line in self.never] or [NOTHING]),
        }

    @property
    def shown(self) -> str:
        """Both texts as the prompts and the agent get them."""
        return "\n".join(text for text in (self.mine, self.ai) if text)


def read_taste(folder: Path) -> Taste:
    never = (
        line.strip().removeprefix("- ").strip() for line in _read(folder, "never").splitlines()
    )
    return Taste(_read(folder, "mine"), _read(folder, "ai"), tuple(line for line in never if line))


def _read(folder: Path, name: str) -> str:
    try:
        return (folder / FILES[name]).read_text(encoding="utf-8", errors="replace").strip()
    except FileNotFoundError:
        return ""


def write_taste(folder: Path, name: str, text: str) -> None:
    """Replace the file `name` ("mine", "ai", "never") as a whole."""
    target = folder / FILES[name]
    folder.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=folder, prefix=".taste-")
    try:
        with open(fd, "w", encoding="utf-8") as file:
            file.write(text.strip() + "\n")
        os.replace(temp, target)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def never_again(folder: Path, text: str) -> None:
    text = " ".join(text.split())
    with LOCK:
        never = read_taste(folder).never
        if text and text not in never:
            write_taste(folder, "never", "\n".join(f"- {line}" for line in (*never, text)))


def care(store: Store, model: Model, folder: Path, *, language: str, tally: LLMTally) -> bool:
    """Let the model rewrite ai.md once there are enough reactions; whether it did. They are
    forgotten then, so of a deleted question nothing stays. An LLMCallError leaves all as it was."""
    reactions = store.reactions()
    if len(reactions) < ENOUGH:
        return False
    before = read_taste(folder)
    parts = [
        fenced("own", before.mine.splitlines()),
        fenced("so_far", before.ai.splitlines()),
        fenced("reactions", [f"{kind}: {text}" for _, kind, text in reactions]),
    ]
    text = _cut(
        model.ask_json(
            load_prompt("taste", language=language), "\n\n".join(parts), Reply, tally
        ).text.strip()
    )
    with LOCK:
        # the user changed it meanwhile: theirs stands
        if not text or read_taste(folder).ai != before.ai:
            return False
        write_taste(folder, "ai", text)
    store.drop_reactions(reactions[-1][0])
    return True


def _cut(text: str) -> str:
    if len(text) <= LONGEST:
        return text
    head = text[: LONGEST + 1]
    end = max(head.rfind("\n"), 0) or head.rfind(" ")
    return head[:end].rstrip() if end > 0 else text[:LONGEST]
