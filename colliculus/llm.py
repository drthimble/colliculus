"""One JSON call to an OpenAI-compatible endpoint, with one round to correct an invalid answer, as
Spine makes it (spine/enrich/llm.py). The endpoint may enforce the schema without showing it to the
model; an endpoint that only does that gets fields filled with nonsense, so the form also stands in
the system text."""
# Its counterpart there is code of its own for the same call: how an answer is read (a <think> block, a fence, a content
# that is no text) and corrected once. What is wrong in one is mostly wrong in both.

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from string import Template
from typing import Any

import httpx2
from pydantic import BaseModel, ValidationError

from colliculus.spine import LLMConfig

PROMPTS = Path(__file__).parent / "prompts"
FORM = "Reply only with one JSON object of exactly this form (lists of any length, also empty):"
NO_TEXT = "(nothing this time)"  # the user text of a call that only shows whether the endpoint works
REPAIR = "Your reply was not valid: {error}. Reply with the corrected JSON object only."
# A block at the start, or the text up to a </think> whose opening tag stood in the prompt. A reply
# that starts as JSON or a fence has none: the tag is then part of its text.
_THOUGHT = re.compile(r"^\s*(?:<think>|(?![\s{\[`])).*?</think>", re.DOTALL)
_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


class LLMCallError(Exception):
    """The call failed; the text says why, without the address, the key or any text of the call."""


class Unreachable(LLMCallError):
    """The endpoint does not answer or refuses every call: the next one would fail as well."""


class InvalidAnswer(LLMCallError):
    """The model gave no usable answer to this text; another one may work, also a part of it."""


@dataclass
class LLMTally:
    input_tokens: int = 0
    output_tokens: int = 0


class AnswerCutOff(InvalidAnswer):
    pass


class Refused(InvalidAnswer):
    """The endpoint refuses this text, mostly because it is too long; it answers others."""


class Model:
    """The language model of `llm`. `transport` is for tests."""

    def __init__(self, llm: LLMConfig, *, transport: httpx2.BaseTransport | None = None) -> None:
        self._llm = llm
        self._transport = transport

    def ask_json[T: BaseModel](self, system: str, user: str, answer: type[T], tally: LLMTally) -> T:
        schema = _schema(answer)
        form = json.dumps(_form(schema), ensure_ascii=False)
        messages = [
            {"role": "system", "content": f"{system.rstrip()}\n\n{FORM}\n{form}"},
            {"role": "user", "content": user},
        ]
        try:
            return self._ask(messages, schema, answer, tally)
        except AnswerCutOff:  # mostly a model that repeats itself: the same call once more
            return self._ask(messages, schema, answer, tally)

    def _call(self, messages: list[dict], schema: dict, tally: LLMTally) -> str:
        """The reply to `messages`. When they are refused, the same call is made without their text.
        Unreachable when that is refused too: it is not the text then, but the endpoint or its
        settings, and nothing may be given up for it. Else the text gets one more chance, since the
        endpoint may have come back just then; Refused when it is refused again."""
        try:
            return self._complete(messages, schema, tally)
        except Refused:
            pass
        try:
            self._complete([messages[0], {"role": "user", "content": NO_TEXT}], schema, tally)
        except Refused as exc:
            raise Unreachable(str(exc)) from None
        except AnswerCutOff:
            pass
        return self._complete(messages, schema, tally)

    def _ask[T: BaseModel](
        self, messages: list[dict], schema: dict, answer: type[T], tally: LLMTally
    ) -> T:
        reply = self._call(messages, schema, tally)
        try:
            return _parse(reply, answer)
        except ValueError as exc:
            error = str(exc)
        repaired = [
            *messages,
            {"role": "assistant", "content": reply},
            {"role": "user", "content": REPAIR.format(error=error)},
        ]
        try:
            return _parse(self._call(repaired, schema, tally), answer)
        except (ValueError, Refused):  # refused: the text itself went through before
            raise InvalidAnswer("the language model gave no valid answer") from None

    def _complete(self, messages: list[dict], schema: dict, tally: LLMTally) -> str:
        llm = self._llm
        payload = {
            "model": llm.model,
            "messages": messages,
            "max_tokens": llm.max_output_tokens,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": schema},
            },
            **llm.sampling,
            **llm.extra_body,
        }
        data = self._post(payload)
        usage = data.get("usage") or {}
        tally.input_tokens += _count(usage, "prompt_tokens")
        tally.output_tokens += _count(usage, "completion_tokens")
        try:
            choice = data["choices"][0]
            content = choice["message"].get("content") or ""
            if not isinstance(content, str):  # such as a list of parts
                raise TypeError
        except (KeyError, IndexError, TypeError, AttributeError):
            raise Unreachable("the endpoint's answer is no chat completion") from None
        if choice.get("finish_reason") == "length":
            raise AnswerCutOff(
                "an answer of the language model was cut off (max_output_tokens under [llm] gives it more room)"
            )
        return content

    def _post(self, payload: dict) -> Mapping[str, Any]:
        headers = (
            {} if self._llm.api_key is None else {"Authorization": f"Bearer {self._llm.api_key}"}
        )
        with httpx2.Client(
            transport=self._transport, timeout=self._llm.timeout, headers=headers
        ) as client:
            for last in (False, True):
                try:
                    response = client.post(f"{self._llm.base_url}/chat/completions", json=payload)
                except httpx2.TimeoutException:
                    raise Unreachable("the language model did not answer in time") from None
                except httpx2.TransportError:
                    # the connection was refused or dropped: once more, at once
                    if last:
                        raise Unreachable("the language model cannot be reached") from None
                    continue
                break
        if (status := response.status_code) != 200:
            said = f"the language model answered HTTP {status}"
            if status == 400:  # so some servers say that text and answer together exceed its context
                said += " (a smaller max_output_tokens under [llm] may help)"
            raise (Refused if status in (400, 413, 422) else Unreachable)(said)
        try:
            data = response.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise Unreachable("the endpoint's answer is no chat completion")
        return data


def load_prompt(name: str, **values: str) -> str:
    """The text of prompts/<name>.md with its placeholders filled in; a missing value is a
    KeyError."""
    return Template((PROMPTS / f"{name}.md").read_text(encoding="utf-8")).substitute(values)


def _parse[T: BaseModel](reply: str, answer: type[T]) -> T:
    """The reply as an `answer`, else a ValueError that names the field, not its value."""
    text = _THOUGHT.sub("", reply, count=1).strip()
    if fenced := _FENCE.match(text):
        text = fenced[1]
    try:
        return answer.model_validate_json(text, strict=True)
    except ValidationError as exc:
        first = exc.errors(include_input=False, include_url=False)[0]
        where = ".".join(str(part) for part in first["loc"]) or "the reply"
        raise ValueError(f"{where}: {first['msg']}") from None


def _count(usage: object, key: str) -> int:
    value = usage.get(key) if isinstance(usage, dict) else None
    return value if isinstance(value, int) else 0


def _schema(answer: type[BaseModel]) -> dict:
    """The strict JSON schema of `answer`: no references, every key required, no others allowed."""
    whole = answer.model_json_schema()
    named = whole.get("$defs", {})

    def strict(node: dict) -> dict:
        if "$ref" in node:
            return strict(named[node["$ref"].rpartition("/")[2]])
        if node.get("type") == "object":
            properties = {key: strict(value) for key, value in node["properties"].items()}
            return {
                "type": "object",
                "properties": properties,
                "required": list(properties),
                "additionalProperties": False,
            }
        if node.get("type") == "array":
            return {"type": "array", "items": strict(node["items"])}
        return {key: node[key] for key in ("type", "enum") if key in node}

    return strict(whole)


def _form(schema: dict) -> Any:
    if schema["type"] == "object":
        return {key: _form(value) for key, value in schema["properties"].items()}
    if schema["type"] == "array":
        return [_form(schema["items"]), "..."]
    if schema["type"] == "integer":
        return 0  # "text" would ask for a number in quotes, which is not valid
    return " | ".join(schema["enum"]) if "enum" in schema else "text"
