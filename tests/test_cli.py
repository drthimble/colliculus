import json
from contextlib import closing

import pytest

from colliculus import runner
from colliculus.store import Store
from colliculus_app import instance
from colliculus_app.cli import main
from colliculus_app.instance import open_instance, try_lock
from tests.fakes import FakeModel
from tests.wiki_helpers import add_wiki, ask_about_shed, write_chat

NOW = "2026-09-10T10:00:00+02:00"
SPINE = '[sinks.own]\nprovider = "wiki"\nrepo = "home"\n[enrich]\nbase_url = "http://llm.test"\nmodel = "m"\n'


@pytest.fixture
def config(tmp_path, monkeypatch):
    for n, day in enumerate(("2026-06-01", "2026-07-01", "2026-08-01"), 1):
        write_chat(tmp_path / "home", f"s:{n}", date=day, asked=["Is drill X better?"])
    (tmp_path / "spine.toml").write_text(SPINE, encoding="utf-8")
    path = tmp_path / "own" / "colliculus.toml"
    path.parent.mkdir()
    path.write_text('include = "../spine.toml"\n', encoding="utf-8")
    found = {
        "questions": [
            {"id": "", "question": "Better drill by now?", "about": "", "chats": ["1", "2", "3"]}
        ]
    }
    monkeypatch.setattr(
        runner.Runner.__init__,
        "__defaults__",
        (lambda llm: FakeModel(found, {"again": [], "new": []}),),
    )
    return path


def test_a_dry_run_prints_and_changes_nothing(config, capsys):
    before = sorted(path.name for path in config.parent.iterdir())
    assert main(["run", "--dry", "--config", str(config)]) == 0
    out = capsys.readouterr().out
    assert "1 new" in out and "3x  diy/drill  Better drill by now?" in out
    assert sorted(path.name for path in config.parent.iterdir()) == before


def test_a_run_keeps_what_it_finds_and_a_dry_one_sees_it(config, capsys):
    assert main(["run", "--config", str(config)]) == 0
    assert (config.parent / "colliculus.db").is_file()
    assert main(["run", "--dry", "--config", str(config)]) == 0
    assert "0 new" in capsys.readouterr().out.splitlines()[-3]


def test_what_is_missing_is_said_in_one_line(config, capsys):
    (config.parent.parent / "spine.toml").write_text("", encoding="utf-8")
    assert main(["run", "--dry", "--config", str(config)]) == 2
    assert capsys.readouterr().err == "colli run: spine.toml has no home wiki\n"


def test_a_run_beside_the_running_app_is_refused_a_dry_one_is_not(config, capsys):
    with try_lock(open_instance(str(config))):
        assert main(["run", "--config", str(config)]) == 2
        assert "Search now on its overview" in capsys.readouterr().err
        assert main(["run", "--dry", "--config", str(config)]) == 0


@pytest.fixture
def shed(tmp_path):
    """An instance with one contradiction, answered: its config file and the id of the question."""
    (tmp_path / "spine.toml").write_text(SPINE, encoding="utf-8")
    add_wiki(tmp_path, tmp_path / "spine.toml", "full")
    config = tmp_path / "own" / "colliculus.toml"
    config.parent.mkdir()
    config.write_text('include = "../spine.toml"\ncontradictions = ["full"]\n', encoding="utf-8")
    with closing(Store(config.parent / "colliculus.db")) as store:
        id = ask_about_shed(store, "full", tmp_path / "full", NOW)
        store.answer(id, "Aus, für immer 🧣.", NOW)
    return config, id


def test_corrections_prints_what_spine_fetches_also_beside_the_running_app(shed, capsysbinary):
    config, id = shed
    wanted = {
        "version": 1,
        "corrections": [
            {
                "id": id,
                "wiki": "full",
                "repo": str((config.parent.parent / "full").resolve()),
                "topic": "diy/shed",
                "subject": "Heating",
                "sources": ["2026/s-1", "2026/s-2"],
                "date": NOW,
                "text": "Aus, für immer 🧣.",
            }
        ],
    }
    before = sorted(path.name for path in config.parent.iterdir())
    assert main(["corrections", "--config", str(config)]) == 0
    out, err = capsysbinary.readouterr()
    assert (json.loads(out.decode("utf-8")), err) == (wanted, b"")
    assert sorted(path.name for path in config.parent.iterdir()) == before
    with try_lock(open_instance(str(config))), closing(Store(config.parent / "colliculus.db")):
        assert main(["corrections", "--config", str(config)]) == 0
    assert json.loads(capsysbinary.readouterr().out) == wanted


def test_corrections_leaves_out_a_wiki_no_longer_ticked(shed, capsys):
    config, _ = shed
    config.write_text('include = "../spine.toml"\n', encoding="utf-8")
    assert main(["corrections", "--config", str(config)]) == 0
    assert json.loads(capsys.readouterr().out) == {"version": 1, "corrections": []}


def test_corrections_without_an_instance_or_a_database_is_empty_and_creates_nothing(
    tmp_path, monkeypatch, capsys
):
    home = tmp_path / "none"
    monkeypatch.setattr(instance, "default_home", lambda: home)
    assert main(["corrections"]) == 0
    assert json.loads(capsys.readouterr().out) == {"version": 1, "corrections": []}
    assert not home.exists()
    config = tmp_path / "colliculus.toml"
    config.write_text("", encoding="utf-8")
    assert main(["corrections", "--config", str(config)]) == 0
    assert json.loads(capsys.readouterr().out) == {"version": 1, "corrections": []}
    assert [path.name for path in tmp_path.iterdir()] == ["colliculus.toml"]


def test_corrections_says_an_error_on_stderr_only(shed, capsys):
    config, _ = shed
    assert main(["corrections", "--config", str(config.parent / "gone.toml")]) == 2
    out, err = capsys.readouterr()
    assert out == "" and err.startswith("colli corrections: config file not found")
    (config.parent / "colliculus.db").write_bytes(b"no database at all" * 100)
    assert main(["corrections", "--config", str(config)]) == 2
    out, err = capsys.readouterr()
    assert out == "" and err.startswith("colli corrections: ")
    config.write_text("later_days = 0", encoding="utf-8")
    assert main(["corrections", "--config", str(config)]) == 2
    assert "later_days" in capsys.readouterr().err
