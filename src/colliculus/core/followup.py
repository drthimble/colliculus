"""What follows from an answer. Only the user's answers lead a question on; the next ones start from
what they said."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from pydantic import BaseModel

from colliculus.core.llm import InvalidAnswer, LLMTally, Model, Unreachable, load_prompt
from colliculus.core.material import Outcome, fenced, plain
from colliculus.core.store import Answer, Question, Store
from colliculus.core.taste import Taste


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
            known = {plain(q.text) for q in [*chain, *store.questions()]}
            wanted = {
                plain(n.question): (" ".join(n.question.split()), " ".join(n.about.split()))
                for n in reply.questions
            }
            followups = [
                value
                for key, value in wanted.items()
                if key and key not in known and not likes().forbids(value[0])
            ]
            outcome.new += len(store.settle(answer.id, reply.result.strip(), followups, now))
            outcome.again += 1
    return outcome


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
