"""What follows from an answer. Only the user's answers lead a question on; the next ones start from
what they said."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime

from pydantic import BaseModel

from colliculus.llm import InvalidAnswer, LLMTally, Model, Unreachable, load_prompt
from colliculus.material import Outcome, fenced, plain
from colliculus.store import Answer, Question, Store
from colliculus.taste import Taste


class Next(BaseModel):
    question: str
    about: str


class Reply(BaseModel):
    result: str
    questions: list[Next]


def follow_up(
    store: Store,
    model: Model,
    *,
    likes: Callable[[], Taste],
    language: str,
    now: str,
    tally: LLMTally,
    before: str | None = None,
) -> Outcome:
    """Settle the answers that wait, those given until `before` if given: `again` counts them, `new`
    the questions that followed. One the model cannot answer to is settled as it is."""
    outcome = Outcome()
    for question, answer in store.pending():
        if before is not None and datetime.fromisoformat(answer.date) > datetime.fromisoformat(
            before
        ):
            continue
        chain, taste = _chain(store, question), likes()
        system = load_prompt("followup", language=language, **taste.for_prompt)
        try:
            reply = model.ask_json(system, fenced("talk", _talk(chain, answer)), Reply, tally)
        except Unreachable as exc:
            outcome.errors.append(str(exc))
            break
        except InvalidAnswer as exc:
            outcome.errors.append(str(exc))
            reply = Reply(result=answer.text, questions=[])
        with store.transaction():
            wanted = [(n.question, " ".join(n.about.split())) for n in reply.questions]
            followups, _ = sorted_out(store, question, wanted, likes())
            outcome.new += len(store.settle(answer.id, reply.result.strip(), followups, now))
            outcome.again += 1
    return outcome


def sorted_out(
    store: Store, question: Question, wanted: Sequence[tuple[str, str]], likes: Taste
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Which of the follow-ups `wanted` (text, about) of `question` may be asked, and the texts of
    the others, each with the reason: the user wants never to be asked it, or it is there already."""
    known = {plain(q.text) for q in [*_chain(store, question), *store.questions()]}
    taken, left = [], []
    for text, about in wanted:
        text = " ".join(text.split())
        if not (key := plain(text)):
            continue
        if likes.forbids(text):
            left.append((text, "The user never wants to be asked this."))
        elif key in known:
            left.append((text, "This question is there already."))
        else:
            taken.append((text, about))
        known.add(key)
    return taken, left


def _chain(store: Store, question: Question) -> list[Question]:
    """The questions that led to this one, the first first, itself last."""
    chain = [question]
    while chain[0].parent is not None and (parent := store.get(chain[0].parent)) is not None:
        chain.insert(0, parent)
    return chain


def _talk(chain: list[Question], answer: Answer) -> list[str]:
    lines = []
    for question in chain:
        lines.append(f"Question: {question.text} ({question.about})")
        lines += [
            f"  What came out: {past.result}"
            for past in question.answers
            if past.handled and past.id != answer.id
        ]
    return [*lines, f"The talk now, about the last question: {answer.text}"]
