"""colliculus_app.backup_list: `colli app --backup-list` names what an update must copy before it
installs, and what it puts back when that fails."""

import functools
import json
import logging
import socket
import threading
import time
from importlib.metadata import PackageNotFoundError
from pathlib import Path

import pytest

from colliculus.taste import write_taste
from colliculus_app import backup_list as module
from colliculus_app import cli, launcher
from colliculus_app import instance as instance_module
from colliculus_app.backup_list import LEFT, backup_list
from colliculus_app.instance import locate_instance, open_instance
from colliculus_app.token import McpToken
from tests.fakes import FakeModel
from tests.wiki_helpers import write_chat

SPINE = '[sinks.own]\nprovider = "wiki"\nrepo = "home"\n[enrich]\nbase_url = "http://llm.test"\nmodel = "m"\n'
KINDS = ("databases", "files", "folders")


def complete(home):
    """An instance folder with all that the list names."""
    instance = open_instance(None, home=home)
    instance.db_path.touch()
    (home / "taste").mkdir()
    return instance


def listed(found):
    return [Path(p) for kind in KINDS for p in found[kind]]


def test_the_list_names_what_an_instance_keeps(tmp_path):
    home = tmp_path.resolve() / "own"
    found = backup_list(complete(home))
    assert set(found) == {"version", "build", *KINDS}
    assert found["version"] == 1
    assert found["databases"] == [str(home / "colliculus.db")]
    assert found["files"] == [str(home / "colliculus.toml")]
    assert found["folders"] == [str(home / "secrets"), str(home / "taste")]


def test_without_an_answer_there_is_no_taste_to_list(tmp_path):
    home = tmp_path.resolve() / "own"
    found = backup_list(open_instance(None, home=home))
    assert found["databases"] == []  # no start yet: no database either
    assert found["folders"] == [str(home / "secrets")]


def test_nothing_in_an_instance_is_forgotten(tmp_path, monkeypatch):
    """Against the folder a real run of the app leaves behind, while it runs and after."""
    (tmp_path / "spine").mkdir()
    (tmp_path / "spine/spine.toml").write_text(SPINE, encoding="utf-8")
    write_chat(tmp_path / "spine/home", "s:1", asked=["Is drill X better?"])
    home = tmp_path / "own"
    home.mkdir()
    with socket.create_server(("127.0.0.1", 0)) as probe:
        port = probe.getsockname()[1]
    config = home / "colliculus.toml"
    config.write_text(f"[server]\nport = {port}\n", encoding="utf-8")
    fake = FakeModel({"questions": []}, {"again": [], "new": []})
    served = functools.partial(launcher.run_app, model=lambda llm: fake)
    monkeypatch.setattr(launcher, "run_app", served)
    codes = []
    app = threading.Thread(
        target=lambda: codes.append(
            launcher.main(str(config), str(tmp_path / "spine/spine.toml"), browser=False)
        ),
        daemon=True,
    )
    app.start()
    instance = locate_instance(str(config))

    def forgotten():
        paths = listed(backup_list(instance))
        missing = []
        for entry in instance.home.iterdir():
            name = entry.name.removesuffix("-wal").removesuffix("-shm")
            if name not in LEFT and entry.with_name(name).resolve() not in paths:
                missing.append(entry.name)
        return missing

    try:
        for _ in range(500):
            if instance.app_json.exists():
                break
            time.sleep(0.02)
        assert instance.app_json.exists(), codes
        assert McpToken(instance).value  # as the page Access makes it
        write_taste(home / "taste", "mine", "- drills")  # as the page What you like does
        assert forgotten() == []
    finally:
        assert launcher.main(str(config), None, quit=True) == 0
        app.join(10)
    assert codes == [0]
    assert {p.name for p in home.iterdir()} >= {"colliculus.db", "secrets", "logs", "app.lock"}
    assert forgotten() == []


def test_a_config_that_is_a_link_is_listed_by_its_target(tmp_path):
    home, elsewhere = tmp_path / "own", tmp_path.resolve() / "dotfiles"
    home.mkdir()
    elsewhere.mkdir()
    (elsewhere / "colliculus.toml").write_text("[server]\nport = 8750\n", encoding="utf-8")
    try:
        (home / "colliculus.toml").symlink_to(elsewhere / "colliculus.toml")
    except OSError:
        pytest.skip("no symlinks here")
    found = backup_list(locate_instance(None, home=home))
    assert found["files"] == [str(elsewhere / "colliculus.toml")]


def test_a_broken_config_is_no_error(tmp_path):
    instance = complete(tmp_path / "own")
    instance.config_path.write_text("not = [toml", encoding="utf-8")
    assert backup_list(instance)["files"] == [str(instance.config_path.resolve())]


@pytest.mark.parametrize(
    ("installed", "build"),
    [("0.1.0+26l30o11", "26l30o11"), ("0.1.0+26l30o11.dev", "26l30o11.dev"), ("0.1.0", None)],
)
def test_the_build_is_the_one_of_the_installed_package(tmp_path, monkeypatch, installed, build):
    asked = []
    monkeypatch.setattr(module, "version", lambda name: asked.append(name) or installed)
    assert backup_list(locate_instance(None, home=tmp_path))["build"] == build
    assert asked == ["drthimble-colliculus"]


def test_without_an_installed_package_there_is_no_build(tmp_path, monkeypatch):
    def missing(name):
        raise PackageNotFoundError(name)

    monkeypatch.setattr(module, "version", missing)
    assert backup_list(locate_instance(None, home=tmp_path))["build"] is None


def test_the_command_prints_one_ascii_json_object_and_creates_nothing(
    tmp_path, monkeypatch, capsys
):
    home = tmp_path.resolve() / "Gärten" / "colliculus"
    monkeypatch.setattr(instance_module, "default_home", lambda: home)

    def no_logging(*args, **kwargs):
        raise AssertionError("logging configured")

    monkeypatch.setattr(logging, "basicConfig", no_logging)
    handlers = list(logging.getLogger().handlers)

    assert cli.main(["app", "--backup-list"]) == 0
    out, err = capsys.readouterr()
    found = json.loads(out)
    assert [found[kind] for kind in KINDS] == [[], [], []] and err == ""
    assert not home.parent.exists()

    home.mkdir(parents=True)
    (home / "colliculus.toml").write_text("broken = [", encoding="utf-8")
    assert cli.main(["app", "--backup-list"]) == 0
    out = capsys.readouterr().out
    assert out.isascii() and out.count("\n") == 1
    assert json.loads(out)["files"] == [str(home / "colliculus.toml")]
    assert [p.name for p in home.iterdir()] == ["colliculus.toml"]
    assert logging.getLogger().handlers == handlers


def test_the_command_takes_config(tmp_path, capsys):
    config = tmp_path.resolve() / "colliculus.toml"
    config.write_text("", encoding="utf-8")
    assert cli.main(["app", "--backup-list", "--config", str(config)]) == 0
    assert json.loads(capsys.readouterr().out)["files"] == [str(config)]
    assert [p.name for p in tmp_path.iterdir()] == ["colliculus.toml"]


def test_a_missing_config_exits_2(tmp_path, capsys):
    assert cli.main(["app", "--backup-list", "--config", str(tmp_path / "nope.toml")]) == 2
    out, err = capsys.readouterr()
    assert out == "" and err.startswith("colli app: config file not found")


def test_what_cannot_be_looked_at_is_an_error_not_a_shorter_list(tmp_path, monkeypatch, capsys):
    """A list with a gap would let an update go ahead without a full backup."""
    instance = complete(tmp_path / "own")
    stat = Path.stat

    def denied(path, **kwargs):
        if path.name == "taste":
            raise PermissionError(13, "Permission denied", str(path))
        return stat(path, **kwargs)

    monkeypatch.setattr(Path, "stat", denied)
    assert cli.main(["app", "--backup-list", "--config", str(instance.config_path)]) == 2
    out, err = capsys.readouterr()
    assert out == "" and "taste" in err


@pytest.mark.parametrize("other", ["--quit", "--url", "--no-browser"])
def test_the_list_is_asked_for_alone(other, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["app", "--backup-list", other])
    assert exc.value.code == 2
    assert "not allowed with" in capsys.readouterr().err
