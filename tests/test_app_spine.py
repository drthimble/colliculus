"""The sidebar's item "Spine": shown only while colliculus.toml names a spine.toml; GET /spine asks
`spine-app --url --config <spine.toml>` and redirects to the running Spine app's start URL, or shows
why it cannot (not installed, not running); and the start of Spine. A fake spine-app (a script in
tmp_path) stands in for Spine. As Thalamus' tests/interfaces/web/test_spine.py."""

import re
import sys
from pathlib import Path

import pytest

from colliculus_app.web import companion, overview, spine

START = "http://127.0.0.1:47117/start?key=k"
LOGO = ('<picture><source srcset="/static/spine-logo.svg" media="(prefers-color-scheme: dark)">'
        '<img class="app-logo" src="/static/spine-day.svg" alt=""></picture>')
# The fake spine-app is a script with a shebang line, which Windows does not run.
fake_program = pytest.mark.skipif(sys.platform == "win32", reason="the fake needs a shebang line")


def fake_spine_app(tmp_path, monkeypatch, *, prints="", code=0):
    """A spine-app that writes its arguments to args.txt, prints `prints` and ends with `code`;
    find_spine_app finds it. The path of args.txt."""
    args = tmp_path / "args.txt"
    exe = tmp_path / "spine-app"
    exe.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        f"open({str(args)!r}, 'w', encoding='utf-8').write('\\n'.join(sys.argv[1:]))\n"
        f"print({prints!r})\n"
        f"sys.exit({code})\n",
        encoding="utf-8",
    )
    exe.chmod(0o755)
    monkeypatch.setattr(spine, "find_spine_app", lambda: exe)
    return args


def forget_spine(state):
    """Take the spine.toml out of colliculus.toml."""
    path = state.instance.config_path
    path.write_text(path.read_text(encoding="utf-8").partition("\n")[2], encoding="utf-8")


async def test_nav_shows_spine_only_while_the_config_names_one(web, page):
    state, client = web
    text = await page("/done")
    # Spine's logo (copies of its day icon and night logo) instead of a line icon; alt="",
    # the label names it
    link = re.search(r'<a href="/spine" target="_blank" rel="noreferrer">(.*?)</a>', text).group(1)
    assert link == f'{LOGO}<span class="label">Spine ↗</span>'
    for name in ("spine-day.svg", "spine-logo.svg"):
        assert (await client.get(f"/static/{name}")).status_code == 200
    forget_spine(state)
    assert 'href="/spine"' not in await page("/done")
    state.instance.config_path.write_text("later_days = 0\n", encoding="utf-8")  # in error
    assert 'href="/spine"' not in await page("/done")


async def test_nav_names_spine_in_its_title_when_folded(web, page, post):
    _, client = web
    await page("/done")
    await post(client, "/sidebar", {"folded": "1", "next": "/done"})
    assert f'<a href="/spine" target="_blank" rel="noreferrer" title="Spine ↗">{LOGO}' in await page(
        "/done"
    )


@fake_program
async def test_spine_redirects_to_running_app(web, login, tmp_path, monkeypatch):
    args = fake_spine_app(tmp_path, monkeypatch, prints=START)
    state, client = web
    await login(client, state)
    response = await client.get("/spine")
    assert response.status_code == 303 and response.headers["location"] == START
    # the path as Spine knows it, not "own/../spine.toml"
    config = (tmp_path / "spine.toml").resolve()
    assert args.read_text(encoding="utf-8").splitlines() == ["--url", "--config", str(config)]


@fake_program
async def test_spine_not_running_page(page, tmp_path, monkeypatch):
    fake_spine_app(tmp_path, monkeypatch, code=1)
    assert "Spine läuft nicht" in await page("/spine", "de")
    assert "Spine is not running" in await page("/spine")


async def test_spine_not_installed_page(page, monkeypatch):
    monkeypatch.setattr(spine, "find_spine_app", lambda: None)
    assert "Spine ist nicht installiert" in await page("/spine", "de")


@fake_program
@pytest.mark.parametrize("url", ["https://example.org/", "http://127.0.0.1:@example.org/"])
async def test_spine_refuses_foreign_url(web, login, tmp_path, monkeypatch, url):
    fake_spine_app(tmp_path, monkeypatch, prints=url)
    state, client = web
    await login(client, state)
    response = await client.get("/spine", headers={"Accept-Language": "en"})
    assert response.status_code == 200 and "location" not in response.headers
    assert "Spine is not running" in response.text and "example.org" not in response.text


@fake_program
async def test_spine_without_include_404(web, login, tmp_path, monkeypatch):
    args = fake_spine_app(tmp_path, monkeypatch, prints=START)
    state, client = web
    await login(client, state)
    forget_spine(state)
    assert (await client.get("/spine")).status_code == 404 and not args.exists()


def test_find_spine_app_prefers_own_folder(tmp_path, monkeypatch):
    name = "spine-app.exe" if sys.platform == "win32" else "spine-app"
    (tmp_path / name).write_text("", encoding="utf-8")
    monkeypatch.setenv("PATH", "")
    assert spine.find_spine_app(str(tmp_path / "colli")) == tmp_path / name
    assert spine.find_spine_app(str(tmp_path / "elsewhere" / "colli")) is None


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:@evil.example/",
        "http://127.0.0.1:47117@evil.example/",
        "http://user:pw@127.0.0.1:47117/",
        "https://127.0.0.1:47117/",
        "http://127.0.0.1/start",
        "http://127.0.0.1:99999/",
        "http://127.0.0.1:47117/start\nhttp://evil.example/",
        "http://127.0.0.1:47117/st art",
        "http://localhost:47117/",
    ],
)
def test_local_url_refuses(url):
    assert not companion.local_url(url)


def test_local_url_takes_the_start_url():
    assert companion.local_url(START)


def starting_spine_app(tmp_path, *, output="", answers=True, code=0, sleep=0.0):
    """A spine-app for spine.start: each call appends its arguments to calls.txt; `--url` prints
    START (exit 0) once a start has answered, else ends with 1; a start prints `output`, then, with
    `answers`, lets `--url` answer, sleeps `sleep` seconds and ends with `code`. The program and
    calls.txt."""
    calls = tmp_path / "calls.txt"
    marker = tmp_path / "answers"
    exe = tmp_path / "spine-app"
    exe.write_text(
        f"#!{sys.executable}\n"
        "import pathlib, sys, time\n"
        f"calls, marker = pathlib.Path({str(calls)!r}), pathlib.Path({str(marker)!r})\n"
        "with calls.open('a', encoding='utf-8') as handle:\n"
        "    handle.write(' '.join(sys.argv[1:]) + '\\n')\n"
        "if '--url' in sys.argv:\n"
        f"    print({START!r}) if marker.exists() else None\n"
        "    sys.exit(0 if marker.exists() else 1)\n"
        f"print({output!r}) if {output!r} else None\n"
        "sys.stdout.flush()\n"
        f"marker.write_text('x') if {answers!r} else None\n"
        f"time.sleep({sleep!r})\n"
        f"sys.exit({code!r})\n",
        encoding="utf-8",
    )
    exe.chmod(0o755)
    return exe, calls


@fake_program
def test_start_waits_until_spine_answers(tmp_path):
    exe, calls = starting_spine_app(tmp_path)
    config = tmp_path / "spine.toml"
    log = tmp_path / "logs" / spine.LOG_NAME
    assert spine.start(exe, config, log) is None
    # the start once; the --url calls of the wait may come before or after its line
    lines = calls.read_text(encoding="utf-8").splitlines()
    assert lines.count(f"--config {config} --no-browser") == 1
    assert "--quit" not in calls.read_text(encoding="utf-8")


@fake_program
def test_start_gives_up_with_log_tail(tmp_path):
    exe, _ = starting_spine_app(tmp_path, output="boom", answers=False, code=1)
    log = tmp_path / "logs" / spine.LOG_NAME
    # it ended without answering: at once
    assert spine.start(exe, tmp_path / "spine.toml", log) == "boom"
    exe, _ = starting_spine_app(tmp_path, answers=False, sleep=3.0)
    log.write_text("", encoding="utf-8")
    # silent and no answer within the time
    assert spine.start(exe, tmp_path / "spine.toml", log, timeout=0.5) == ""


@fake_program
def test_start_appends_to_spine_log(tmp_path):
    log = tmp_path / "logs" / spine.LOG_NAME
    exe, _ = starting_spine_app(tmp_path, output="first", answers=False, code=1)
    assert spine.start(exe, tmp_path / "spine.toml", log) == "first"
    exe, _ = starting_spine_app(tmp_path, output="second", answers=False, code=1)
    # this start's lines only
    assert spine.start(exe, tmp_path / "spine.toml", log) == "second"
    assert log.read_text(encoding="utf-8").splitlines() == ["first", "second"]


def test_start_tail_is_at_most_tail_lines(tmp_path):
    log = tmp_path / spine.LOG_NAME
    log.write_text("old\n", encoding="utf-8")
    offset = log.stat().st_size
    log.write_text("old\n" + "".join(f"line {n}\n" for n in range(30)), encoding="utf-8")
    last = range(30 - spine.TAIL_LINES, 30)
    assert spine.tail(log, offset).splitlines() == [f"line {n}" for n in last]


def test_start_that_cannot_run_says_why(tmp_path):
    missing = tmp_path / "nowhere" / "spine-app"
    reason = spine.start(missing, tmp_path / "spine.toml", tmp_path / "logs" / spine.LOG_NAME)
    assert reason and reason.startswith("cannot start spine-app")


def test_no_quit_anywhere():
    # Colliculus opens and starts Spine, never stops it: Spine is the base.
    for module in (spine, overview):
        assert "--quit" not in Path(module.__file__).read_text(encoding="utf-8")
