import os

import pytest

from colliculus.chats import read_wiki
from tests.wiki_helpers import DE, EN, write_chat


@pytest.mark.parametrize("headings", [DE, EN])
def test_sections_are_read_in_german_and_english(tmp_path, headings):
    write_chat(
        tmp_path,
        "s:1",
        asked=["Is there a better drill by now?"],
        open=["Which bits?"],
        decided=["`diy/drill` Keep the old one (~~sell it~~)"],
        rejected=["`diy/drill` ~~Buying used~~: no warranty"],
        headings=headings,
    )
    (chat,) = read_wiki(tmp_path).chats
    assert chat.asked == ("Is there a better drill by now?",)
    assert chat.open == ("Which bits?",)
    assert chat.decided == ("Keep the old one (~~sell it~~)",)
    assert chat.rejected == ("~~Buying used~~: no warranty",)


def test_a_question_keeps_the_code_it_starts_with(tmp_path):
    question = "`git rebase` or merge?"  # Spine writes a topic before decisions and rejected only
    write_chat(tmp_path, "s:1", asked=[question], open=[question])
    (chat,) = read_wiki(tmp_path).chats
    assert (chat.asked, chat.open) == ((question,), (question,))


def test_the_head_of_a_chat(tmp_path):
    write_chat(
        tmp_path,
        "s:1",
        title='Ärger: mit "Bits"',
        date="2026-07-01",
        topics=("diy/drill/bits", "garden/fence"),
    )
    (chat,) = read_wiki(tmp_path).chats
    assert (chat.chat_id, chat.source, chat.title, chat.date) == (
        "s:1",
        "s",
        'Ärger: mit "Bits"',
        "2026-07-01",
    )
    assert (chat.topics, chat.topic, chat.group) == (
        ("diy/drill/bits", "garden/fence"),
        "diy/drill",
        "diy",
    )
    assert (chat.fingerprint, chat.path) == ("fp-s:1", "chats/2026/s-1.md")


def test_an_empty_section_is_empty_and_a_missing_one_is_none(tmp_path):
    write_chat(tmp_path, "s:1", asked=[])
    write_chat(tmp_path, "s:2", asked=None)
    assert [chat.asked for chat in read_wiki(tmp_path).chats] == [(), None]


def test_a_chat_without_a_topic(tmp_path):
    write_chat(tmp_path, "s:1", topics=())
    (chat,) = read_wiki(tmp_path).chats
    assert (chat.topic, chat.group) == ("", "")


def test_only_chat_files_of_spine_count_oldest_first(tmp_path):
    write_chat(tmp_path, "s:2", date="2026-07-01")
    write_chat(tmp_path, "s:1", date="2025-01-01")
    write_chat(tmp_path, "s:3", author="Ada Example")
    (tmp_path / "chats/2026/README.md").write_text("# 2026\n\nno front matter\n", encoding="utf-8")
    (tmp_path / "_meta").mkdir()
    (tmp_path / "_meta/review.md").write_text("---\nbroken", encoding="utf-8")
    read = read_wiki(tmp_path)
    assert [chat.chat_id for chat in read.chats] == ["s:1", "s:2"]
    assert read.unreadable == ()


def test_an_unreadable_file_is_named_and_the_rest_is_read(tmp_path):
    write_chat(tmp_path, "s:1")
    broken = write_chat(tmp_path, "s:2")
    broken.write_text("---\nauthor: [\n---\n", encoding="utf-8")
    write_chat(tmp_path, "s:3").write_bytes(b"\xff\xfe")
    write_chat(tmp_path, "s:4").write_text(
        '---\nauthor: "spine:ada"\ntitle: "x"\n---\n', encoding="utf-8"
    )
    read = read_wiki(tmp_path)
    assert [chat.chat_id for chat in read.chats] == ["s:1"]
    assert read.unreadable == ("chats/2026/s-2.md", "chats/2026/s-3.md", "chats/2026/s-4.md")


def test_a_missing_or_empty_wiki_reads_as_empty(tmp_path):
    assert read_wiki(tmp_path).chats == () == read_wiki(tmp_path / "gone").chats


def test_a_date_that_is_none_makes_the_file_unreadable(tmp_path):
    file = write_chat(tmp_path, "s:1")
    file.write_text(
        file.read_text(encoding="utf-8").replace("2026-06-06T10", "6.6.2026T10"), encoding="utf-8"
    )
    assert read_wiki(tmp_path).chats == () and read_wiki(tmp_path).unreadable == (
        "chats/2026/s-1.md",
    )


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="chmod 0 does not block reading here")
def test_a_folder_that_cannot_be_read_is_named(tmp_path):
    write_chat(tmp_path, "s:1")
    folder = write_chat(tmp_path, "s:2", date="2025-01-01").parent
    folder.chmod(0)
    try:
        read = read_wiki(tmp_path)
    finally:
        folder.chmod(0o755)
    assert [chat.chat_id for chat in read.chats] == ["s:1"] and read.unreadable == ("chats/2025",)
