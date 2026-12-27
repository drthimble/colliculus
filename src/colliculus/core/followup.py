"""What follows from an answer. Only the user's answers lead a question on; the next ones start from what they said."""

from __future__ import annotations

from pydantic import BaseModel

from colliculus.core.llm import LlmError, Model, Tally, load_prompt
from colliculus.core.material import NOTHING, STOP_AFTER, Outcome, fenced, plain
from colliculus.core.store import Answer, Question, Store


class Next(BaseModel):
    question: str
    about: str


class Reply(BaseModel):
    result: str
    questions: list[Next]


def follow_up(store: Store, model: Model, *, never: str, taste: str, language: str, now: str, tally: Tally) -> Outcome:
    """Settle the answers that wait: `again` counts them, `new` the questions that followed."""
    system = load_prompt("followup", language=language, taste=taste or NOTHING, never=never or NOTHING)
    outcome = Outcome()
    failed = 0
    for question, answer in store.pending():
        chain = _chain(store, question)
        try:
            reply = model.ask(system, fenced("talk", _talk(chain, answer)), Reply, tally)
        except LlmError as exc:
            outcome.errors.append(str(exc))
            failed += 1
            if failed == STOP_AFTER:
                break
            continue
        failed = 0
        with store.transaction():
            known = {plain(q.text) for q in [*chain, *store.questions()]}
            wanted = {plain(n.question): (" ".join(n.question.split()), " ".join(n.about.split())) for n in reply.questions}
            followups = [value for key, value in wanted.items() if key and key not in known]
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
        lines += [f"  What came out: {past.result}" for past in question.answers if past.handled and past.id != answer.id]
    return [*lines, f"The talk now, about the last question: {answer.text}"]
