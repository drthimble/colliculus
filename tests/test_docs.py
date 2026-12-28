"""The documentation names only what exists, and the example file holds the defaults."""

import re
import tomllib
from pathlib import Path

import pytest

from colliculus.config import SETTINGS, load_config
from colliculus.spine import SAMPLING
from colliculus_app import mcp
from colliculus_app.cli import main

ROOT = Path(__file__).parent.parent
DOCS = [ROOT / "README.md", ROOT / "SECURITY.md", *sorted((ROOT / "docs").glob("*.md"))]
EXAMPLE = ROOT / "colliculus.toml.example"
LLM = {
    "base_url",
    "model",
    "api_key_file",
    "api_key_env",
    "max_output_tokens",
    "timeout",
    *SAMPLING,
    "extra_body",
}


def test_the_example_holds_the_defaults(tmp_path):
    empty = tmp_path / "colliculus.toml"
    empty.write_text("", encoding="utf-8")
    example, default = load_config(EXAMPLE), load_config(empty)
    for key in (*SETTINGS, "host", "port", "thinking", "include", "llm"):
        assert getattr(example, key) == getattr(default, key), key


def test_the_example_names_every_key(tmp_path):
    text = EXAMPLE.read_text(encoding="utf-8")
    live = re.sub(r"^# (?=(\[llm\]|[a-z_]+ = ))", "", text, flags=re.MULTILINE)
    path = tmp_path / "colliculus.toml"
    path.write_text(live, encoding="utf-8")
    assert load_config(path).include is not None
    assert set(tomllib.loads(live)["llm"]) == LLM - {"api_key_env"}  # that one is named beside api_key_file
    assert "api_key_env" in text


def test_every_command_exists(capsys):
    named = {
        found
        for doc in DOCS
        for found in re.findall(r"`(?:uv run )?colli ([^`]*)`", doc.read_text(encoding="utf-8"))
    }
    assert {"app", "app --quit", "run --dry"} <= named
    for command in named:
        words = command.split()
        with pytest.raises(SystemExit) as ended:
            main([words[0], "--help"])
        shown = capsys.readouterr().out
        assert ended.value.code == 0 and all(
            word in shown for word in words if word.startswith("--")
        ), command


def test_every_link_within_the_repository_leads_somewhere():
    for doc in DOCS:
        for target in re.findall(r"\]\((?!https?:)([^)#]+)", doc.read_text(encoding="utf-8")):
            assert (doc.parent / target).exists(), (doc.name, target)


def test_the_tools_named_are_the_tools_there():
    source = Path(mcp.__file__).read_text(encoding="utf-8")
    tools = set(re.findall(r"@mcp\.tool\(.*?async def (\w+)", source, re.DOTALL))
    table = re.findall(
        r"^\| `(\w+)` \|", (ROOT / "docs/clients.md").read_text(encoding="utf-8"), re.MULTILINE
    )
    assert set(table) == tools
