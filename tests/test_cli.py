import pytest

from colliculus import runner
from colliculus_app.cli import main
from colliculus_app.instance import open_instance, try_lock
from tests.fakes import FakeModel
from tests.wiki_helpers import write_chat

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
