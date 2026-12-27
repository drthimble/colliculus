from concurrent.futures import ThreadPoolExecutor

import pytest

from colliculus.core.llm import LLMCallError, LLMTally
from colliculus.core.taste import care, never_again, read_taste, write_taste
from tests.fakes import FakeModel

NOW = "2026-09-10T10:00:00+02:00"


def react(store, n):
    for i in range(n):
        store.react("delete", f"Question {i}?", NOW)


def run(store, model, folder):
    return care(store, model, folder, language="German", tally=LLMTally())


def test_missing_files_are_empty_and_what_is_written_is_read(tmp_path):
    taste = read_taste(tmp_path)
    assert (taste.mine, taste.ai, taste.never) == ("", "", ())
    write_taste(tmp_path, "mine", "Garden, please.\n")
    assert read_taste(tmp_path).mine == "Garden, please."
    assert [path.name for path in tmp_path.iterdir()] == ["mine.md"]
    with pytest.raises(KeyError):
        write_taste(tmp_path, "../x", "")


def test_never_again_keeps_each_question_once(tmp_path):
    never_again(tmp_path, "Better drill?")
    never_again(tmp_path, "Better\ndrill?")
    never_again(tmp_path, "Which fence?")
    assert read_taste(tmp_path).never == ("Better drill?", "Which fence?")


def test_what_the_prompts_get(tmp_path):
    write_taste(tmp_path, "mine", "Garden, please.")
    write_taste(tmp_path, "ai", "Likes: purposes.")
    never_again(tmp_path, "Better drill?")
    taste = read_taste(tmp_path)
    assert taste.shown == "Garden, please.\nLikes: purposes."
    assert taste.for_prompt == {
        "taste": "<likes>\nGarden, please.\nLikes: purposes.\n</likes>",
        "never": "<never>\n- Better drill?\n</never>",
    }
    assert taste.forbids("better drill") and not taste.forbids("Better fence?")


def test_it_waits_for_five_reactions(store, tmp_path):
    react(store, 4)
    assert run(store, FakeModel(), tmp_path) is False
    react(store, 1)
    model = FakeModel({"text": "Gern: Zweck."})
    write_taste(tmp_path, "mine", "Garden, please.")
    never_again(tmp_path, "Better drill?")
    assert run(store, model, tmp_path) is True
    taste = read_taste(tmp_path)
    assert (taste.ai, taste.mine, taste.never) == (
        "Gern: Zweck.",
        "Garden, please.",
        ("Better drill?",),
    )
    assert "Garden, please." in model.calls[0][1] and "delete: Question 3?" in model.calls[0][1]
    assert store.reactions() == []


def test_a_long_text_is_cut_at_the_end_of_a_line(store, tmp_path):
    react(store, 5)
    run(store, FakeModel({"text": "a" * 400 + "\n" + "b" * 250 + "\n" + "c" * 100}), tmp_path)
    assert read_taste(tmp_path).ai == "a" * 400 + "\n" + "b" * 250
    react(store, 5)
    run(store, FakeModel({"text": "word " * 200}), tmp_path)
    assert len(read_taste(tmp_path).ai) <= 700 and read_taste(tmp_path).ai.endswith("word")


def test_a_reaction_during_the_call_is_kept_for_the_next_time(store, tmp_path):
    react(store, 5)

    def late(system, user):
        store.react("later", "Late?", NOW)
        return {"text": "x"}

    run(store, FakeModel(late), tmp_path)
    assert [text for _, _, text in store.reactions()] == ["Late?"]


def test_a_failed_call_or_an_empty_text_keeps_everything(store, tmp_path):
    write_taste(tmp_path, "ai", "before")
    react(store, 5)
    with pytest.raises(LLMCallError):
        run(store, FakeModel(LLMCallError("down")), tmp_path)
    assert run(store, FakeModel({"text": " "}), tmp_path) is False
    assert (read_taste(tmp_path).ai, len(store.reactions())) == ("before", 5)


def test_what_the_user_writes_during_the_call_is_not_overwritten(store, tmp_path):
    react(store, 5)

    def edited(system, user):
        write_taste(tmp_path, "ai", "corrected by hand")
        return {"text": "of the model"}

    assert run(store, FakeModel(edited), tmp_path) is False
    assert (read_taste(tmp_path).ai, len(store.reactions())) == ("corrected by hand", 5)


def test_never_again_from_many_threads_loses_none(tmp_path):
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda n: never_again(tmp_path, f"Question {n}?"), range(60)))
    assert len(read_taste(tmp_path).never) == 60
