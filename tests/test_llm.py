import json

import httpx2
import pytest
from pydantic import BaseModel

from colliculus.llm import (
    InvalidAnswer,
    LLMCallError,
    LLMTally,
    Model,
    Refused,
    Unreachable,
    load_prompt,
)
from colliculus.spine import LLMConfig

LLM = LLMConfig("http://llm.test/v1", "m", "s3cret", 5.0, 1000, {"temperature": 0.2}, {"top_k": 5})


class Item(BaseModel):
    text: str
    chats: list[str]


class Reply(BaseModel):
    items: list[Item]


GOOD = json.dumps({"items": [{"text": "a?", "chats": ["1"]}]})


def model(*replies, llm=LLM):
    """A Model whose endpoint gives `replies` in turn: a text, (text, finish_reason), a status code
    or an exception. The bodies it was sent are in `sent`."""
    sent, turns = [], iter(replies)

    def handle(request):
        sent.append((json.loads(request.content), request.headers.get("Authorization")))
        reply = next(turns)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, int):
            return httpx2.Response(reply, text="http://llm.test said: s3cret prompt")
        text, reason = reply if isinstance(reply, tuple) else (reply, "stop")
        return httpx2.Response(
            200,
            json={
                "choices": [{"message": {"content": text}, "finish_reason": reason}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 3},
            },
        )

    return Model(llm, transport=httpx2.MockTransport(handle)), sent


def test_the_request_holds_schema_form_sampling_and_key():
    asked, sent = model(GOOD)
    tally = LLMTally()
    reply = asked.ask_json("Find.", "chats", Reply, tally)
    assert reply == Reply(items=[Item(text="a?", chats=["1"])])
    ((body, auth),) = sent
    assert (body["model"], body["temperature"], body["top_k"], body["max_tokens"], auth) == (
        "m", 0.2, 5, 1000, "Bearer s3cret"
    )  # fmt: skip
    schema = body["response_format"]["json_schema"]["schema"]
    item = schema["properties"]["items"]["items"]
    assert item["required"] == ["text", "chats"] and item["additionalProperties"] is False
    assert "$ref" not in json.dumps(schema)
    system, user = body["messages"]
    assert system["content"].startswith("Find.")
    assert '{"items": [{"text": "text", "chats": ["text", "..."]}, "..."]}' in system["content"]
    assert user["content"] == "chats"
    assert (tally.input_tokens, tally.output_tokens) == (10, 3)


def test_without_a_key_no_header_is_sent():
    asked, sent = model(GOOD, llm=LLMConfig("http://llm.test/v1", "m", None, 5.0, 1000, {}, {}))
    asked.ask_json("s", "u", Reply, LLMTally())
    assert sent[0][1] is None


@pytest.mark.parametrize(
    "wrapped", [f"<think>hm {{}}</think>\n{GOOD}", f"hm</think>{GOOD}", f"```json\n{GOOD}\n```"]
)
def test_thoughts_and_a_fence_fall_away(wrapped):
    asked, _ = model(wrapped)
    assert asked.ask_json("s", "u", Reply, LLMTally()).items[0].text == "a?"


def test_an_invalid_answer_gets_one_chance_to_be_corrected():
    asked, sent = model('{"items": [{"text": 5}]}', GOOD)
    tally = LLMTally()
    assert asked.ask_json("s", "u", Reply, tally).items[0].text == "a?"
    assert [m["role"] for m in sent[1][0]["messages"]] == ["system", "user", "assistant", "user"]
    assert "items.0" in sent[1][0]["messages"][-1]["content"]
    assert (len(sent), tally.input_tokens) == (2, 20)
    asked, sent = model("no json", "still none")
    with pytest.raises(LLMCallError, match="no valid answer"):
        asked.ask_json("s", "u", Reply, LLMTally())
    assert len(sent) == 2


def test_an_answer_that_was_cut_off_is_asked_for_once_more():
    asked, sent = model(("{", "length"), GOOD)
    assert asked.ask_json("s", "u", Reply, LLMTally()).items
    assert len(sent[1][0]["messages"]) == 2
    asked, _ = model(("{", "length"), ("{", "length"))
    with pytest.raises(LLMCallError, match="cut off"):
        asked.ask_json("s", "u", Reply, LLMTally())


def test_a_dropped_connection_is_tried_once_more_a_timeout_is_not():
    asked, sent = model(httpx2.ConnectError("x"), GOOD)
    assert asked.ask_json("s", "u", Reply, LLMTally()).items
    asked, sent = model(httpx2.ReadTimeout("x"), GOOD)
    with pytest.raises(LLMCallError, match="in time"):
        asked.ask_json("s", "u", Reply, LLMTally())
    assert len(sent) == 1


@pytest.mark.parametrize(
    "reply", [401, 500, httpx2.ReadTimeout("http://llm.test s3cret"), "s3cret prompt"]
)
def test_an_error_holds_neither_address_key_nor_text(reply):
    asked, _ = model(reply, reply)
    with pytest.raises(LLMCallError) as caught:
        asked.ask_json("prompt", "u", Reply, LLMTally())
    text = (
        f"{caught.value!r} {caught.value.__cause__!r} {caught.value.__context__!r}"
        if caught.value.__cause__
        else str(caught.value)
    )
    for secret in ("llm.test", "s3cret", "prompt"):
        assert secret not in text


def test_a_prompt_is_filled_in(tmp_path, monkeypatch):
    monkeypatch.setattr("colliculus.llm.PROMPTS", tmp_path)
    (tmp_path / "x.md").write_text("Write in $language. $$5\n", encoding="utf-8")
    assert load_prompt("x", language="German $never") == "Write in German $never. $5\n"
    with pytest.raises(KeyError):
        load_prompt("x")


@pytest.mark.parametrize(
    ("reply", "kind"),
    [("x", InvalidAnswer), (("{", "length"), InvalidAnswer), (400, Unreachable), (413, Unreachable), (401, Unreachable), (404, Unreachable),
     (429, Unreachable), (503, Unreachable), (httpx2.ReadTimeout("x"), Unreachable), (httpx2.ConnectError("x"), Unreachable)],
)  # fmt: skip
def test_what_lies_with_this_text_and_what_with_the_endpoint(reply, kind):
    asked, _ = model(reply, reply)
    with pytest.raises(kind):
        asked.ask_json("s", "u", Reply, LLMTally())


def test_a_cut_off_answer_says_what_to_do():
    asked, _ = model(("{", "length"), ("{", "length"))
    with pytest.raises(InvalidAnswer, match="max_output_tokens"):
        asked.ask_json("s", "u", Reply, LLMTally())


@pytest.mark.parametrize("without_the_text", [GOOD, ("{", "length")])
@pytest.mark.parametrize("status", [400, 413, 422])
def test_a_refusal_lies_with_the_text_when_the_call_goes_through_without_it(status, without_the_text):
    asked, sent = model(status, without_the_text, status)
    with pytest.raises(InvalidAnswer, match=f"HTTP {status}"):
        asked.ask_json("s", "too long", Reply, LLMTally())
    first, second, third = (body for body, _ in sent)
    assert second["messages"][0] == first["messages"][0] and third == first
    assert "too long" not in second["messages"][1]["content"]


@pytest.mark.parametrize(
    "before", [[], [GOOD], [("{", "length")], ["no json"]], ids=["first", "later", "after-a-cut", "correction"]
)
def test_a_refusal_of_every_call_lies_with_the_endpoint_whenever_it_begins(before):
    asked, _ = model(*before, 400, 400)
    if before == [GOOD]:
        asked.ask_json("s", "u", Reply, LLMTally())
    with pytest.raises(Unreachable, match="HTTP 400"):
        asked.ask_json("s", "u", Reply, LLMTally())


def test_an_endpoint_that_is_back_at_once_gets_the_text_again():
    asked, _ = model(400, GOOD, GOOD)
    assert asked.ask_json("s", "u", Reply, LLMTally()).items


@pytest.mark.parametrize("content", [[{"type": "text", "text": GOOD}], {"text": GOOD}])
def test_an_answer_that_is_no_text_lies_with_the_endpoint(content):
    asked, _ = model(content)
    with pytest.raises(Unreachable, match="no chat completion"):
        asked.ask_json("s", "u", Reply, LLMTally())


def test_the_form_says_where_a_number_belongs():
    class Counted(BaseModel):
        number: int

    asked, sent = model('{"number": 1}')
    assert asked.ask_json("s", "u", Counted, LLMTally()).number == 1
    assert '{"number": 0}' in sent[0][0]["messages"][0]["content"]


def test_a_refused_correction_is_an_invalid_answer_and_not_a_refused_text():
    asked, sent = model("no json", 400, GOOD, 400)
    with pytest.raises(InvalidAnswer, match="no valid answer") as caught:
        asked.ask_json("s", "u", Reply, LLMTally())
    assert not isinstance(caught.value, Refused) and len(sent) == 4


@pytest.mark.parametrize("wrapped", ["{}", "\n{}", "```json\n{}\n```", "<think>x</think>{}", "x</think>\n{}"])
def test_a_think_tag_within_the_json_stays(wrapped):
    text = "The tag </think> ends a <think> block."
    asked, sent = model(wrapped.replace("{}", json.dumps({"items": [{"text": text, "chats": []}]})))
    assert asked.ask_json("s", "u", Reply, LLMTally()).items[0].text == text and len(sent) == 1
