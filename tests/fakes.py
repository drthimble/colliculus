"""A language model for tests: it answers with prepared replies and keeps what it was asked."""

from colliculus.core.llm import LlmError


class FakeModel:
    """Each reply is a dict (the JSON answer), a function of (system, user) that gives one, or an LlmError."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def ask(self, system, user, answer, tally):
        self.calls.append((system, user))
        tally.calls += 1
        tally.input_tokens += 100
        tally.output_tokens += 10
        reply = self.replies.pop(0)
        if callable(reply) and not isinstance(reply, LlmError):
            reply = reply(system, user)
        if isinstance(reply, LlmError):
            raise reply
        return answer.model_validate(reply)
