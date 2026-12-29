"""colliculus_app.launcher: `colli app` takes the instance's lock, serves the pages and /mcp on one
port of 127.0.0.1, hands over to an app of the instance that runs already, and stops one (--quit) or
names its start URL (--url)."""

import asyncio
import json
import logging
import os
import signal
import socket
import threading
import time

import httpx2
import pytest
from fastmcp import Client

from colliculus.config import load_config
from colliculus_app import instance as instance_module
from colliculus_app import launcher, running
from colliculus_app.instance import InstanceLock, load_or_create_secret, open_instance, try_lock
from colliculus_app.launcher import PortTaken, bind_port, main, run_app
from colliculus_app.running import find_running, start_url, stop_running, wait_for_turn
from colliculus_app.token import McpToken
from tests.fakes import FakeModel
from tests.wiki_helpers import write_chat

SPINE = '[sinks.own]\nprovider = "wiki"\nrepo = "home"\n[enrich]\nbase_url = "http://llm.test"\nmodel = "m"\n'


def config_file(tmp_path, port=8750, extra=""):
    (tmp_path / "spine").mkdir(exist_ok=True)
    (tmp_path / "spine/spine.toml").write_text(SPINE, encoding="utf-8")
    write_chat(tmp_path / "spine/home", "s:1", asked=["Is drill X better?"])
    path = tmp_path / "colliculus.toml"
    path.write_text(
        f'include = "spine/spine.toml"\n{extra}[server]\nport = {port}\n', encoding="utf-8"
    )
    return path


@pytest.fixture(autouse=True)
def opened(monkeypatch):
    """The URLs the launcher opens in the browser (none really opens)."""
    urls = []
    monkeypatch.setattr(launcher.webbrowser, "open", urls.append)
    return urls


async def wait_until(condition, task, rounds=500):
    for _ in range(rounds):
        if task.done():
            task.result()
            raise AssertionError("run_app ended early")
        if condition():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not met in time")


async def started(tmp_path, *replies, interval=60.0):
    """run_app on a free port as a task, once it serves: (instance, secret, port, task). The model
    gives `replies`."""
    instance = open_instance(str(config_file(tmp_path)))
    secret = load_or_create_secret(instance)
    sock = socket.create_server(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    fake = FakeModel(*(replies or ({"questions": []}, {"again": [], "new": []})))
    task = asyncio.create_task(
        run_app(
            instance,
            secret=secret,
            sock=sock,
            browser=False,
            model=lambda llm: fake,
            interval=interval,
        )
    )
    await wait_until(instance.app_json.exists, task)
    return instance, secret, port, task


async def stopped(instance, secret, task):
    # run_app holds no lock
    assert await asyncio.to_thread(stop_running, instance, secret) == "not running"
    task.cancel()
    await asyncio.wait({task})


def test_port_taken_is_a_clear_error(tmp_path):
    with socket.create_server(("127.0.0.1", 0)) as busy:
        port = busy.getsockname()[1]
        with pytest.raises(PortTaken) as exc:
            bind_port(port)
    assert str(exc.value) == f"port {port} is taken"


def test_bind_port_listens_on_loopback(tmp_path):
    with socket.create_server(("127.0.0.1", 0)) as probe:
        free = probe.getsockname()[1]
    with bind_port(free) as sock:
        assert sock.getsockname() == ("127.0.0.1", free)
        with socket.create_connection(("127.0.0.1", free), timeout=1):
            pass  # listen() was called: the connection is accepted into the backlog


def test_bind_port_listens_on_every_address(tmp_path):
    with socket.create_server(("127.0.0.1", 0)) as probe:
        free = probe.getsockname()[1]
    with bind_port(free, "0.0.0.0") as sock:
        assert sock.getsockname() == ("0.0.0.0", free)
        with socket.create_connection(("127.0.0.1", free), timeout=1):
            pass  # the launcher, Spine and the pages still reach it on 127.0.0.1


def test_app_refuses_a_single_other_host(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(instance_module, "default_home", lambda: tmp_path / "home")
    path = config_file(tmp_path)
    path.write_text(path.read_text().replace("[server]\n", '[server]\nhost = "192.168.1.5"\n', 1))
    assert main(str(path), None, browser=False) == 2
    err = capsys.readouterr().err
    assert "[server] host = '192.168.1.5'" in err and '"127.0.0.1"' in err and '"0.0.0.0"' in err


def test_url_exit_1_when_not_running(tmp_path, capsys):
    assert main(str(config_file(tmp_path)), None, url=True) == 1
    assert capsys.readouterr().out == ""
    # nothing created
    assert sorted(p.name for p in tmp_path.iterdir()) == ["colliculus.toml", "spine"]


def test_url_and_quit_of_a_missing_config_exit_2(tmp_path, capsys):
    assert main(str(tmp_path / "nope.toml"), None, url=True) == 2
    assert main(str(tmp_path / "nope.toml"), None, quit=True) == 2
    assert "config file not found" in capsys.readouterr().err


def test_quit_not_running_creates_nothing(tmp_path, monkeypatch, capsys):
    home = tmp_path / "home"
    monkeypatch.setattr(instance_module, "default_home", lambda: home)
    assert main(None, None, quit=True) == 0
    assert "not running" in capsys.readouterr().out
    assert not home.exists()


def test_a_missing_key_is_not_taken_for_an_app_that_does_not_run(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(launcher, "QUIT_TIMEOUT", 0.1)
    config = config_file(tmp_path)
    instance = open_instance(str(config))
    load_or_create_secret(instance)
    with try_lock(instance):  # as a running app holds it
        instance.secret_path.unlink()
        for call in ({"quit": True}, {"url": True}):
            assert main(str(config), None, **call) == 2
            out, err = capsys.readouterr()
            assert out == "" and str(instance.secret_path) in err and err.startswith("colli app: ")
    assert main(str(config), None, quit=True) == 0 and main(str(config), None, url=True) == 1
    assert not instance.secret_path.exists()


def test_wait_for_turn_asks_no_app_before_the_holder_made_the_secret(tmp_path, monkeypatch):
    # The start that holds the lock creates the secret; until then no app of the instance can answer, and a waiting
    # start asks none and creates none.
    instance = open_instance(str(config_file(tmp_path)))
    calls = []

    def answers_once_asked(instance, secret):
        calls.append(secret)
        return 4711

    monkeypatch.setattr(running, "find_running", answers_once_asked)
    with try_lock(instance):
        assert wait_for_turn(instance, timeout=0.1, interval=0.01) == (None, None, None)
        assert calls == [] and not instance.secret_path.exists()
        secret = load_or_create_secret(instance)  # the holder's, under its lock
        assert wait_for_turn(instance, timeout=5, interval=0.01) == (None, 4711, secret)


def test_wait_for_turn_takes_the_lock_once_the_holder_ends(tmp_path, monkeypatch):
    instance = open_instance(str(config_file(tmp_path)))
    secret = load_or_create_secret(instance)
    held = try_lock(instance)
    calls = []

    def ends_on_the_second_call(instance, secret):
        calls.append(secret)
        if len(calls) == 2:
            held.release()  # the other start quits: it answers no more and lets go

    monkeypatch.setattr(running, "find_running", ends_on_the_second_call)
    lock, port, read = wait_for_turn(instance, timeout=5, interval=0.01)
    try:
        assert isinstance(lock, InstanceLock) and port is None and read == secret
        assert calls == [secret] * 2
    finally:
        lock.release()


def test_a_start_beside_an_app_whose_secret_is_gone_says_so_soon(tmp_path, monkeypatch, capsys):
    # Spine shows the output of this start and waits no longer for it than the start waits for its turn.
    path = config_file(tmp_path)
    instance = open_instance(str(path))
    monkeypatch.setattr(running, "KEY_GRACE", 0.2)
    with try_lock(instance):
        began = time.monotonic()
        assert main(str(path), None, browser=False) == 2
        assert 0.2 <= time.monotonic() - began < 5
    err = capsys.readouterr().err
    assert err.startswith("colli app: an app of ") and f"{instance.secret_path} is missing" in err
    assert not instance.secret_path.exists()


def test_a_database_that_cannot_be_written_is_a_message(tmp_path, capsys):
    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    path = config_file(tmp_path, port=port)
    instance = open_instance(str(path))
    instance.db_path.touch(mode=0o400)
    try:
        assert main(str(path), None, browser=False) == 2
    finally:
        instance.db_path.chmod(0o600)
    assert capsys.readouterr().err.startswith(f"colli app: {instance.db_path}: ")


def test_main_creates_the_secret_only_with_the_lock(tmp_path, monkeypatch, capsys):
    # The first start of an instance whose lock another start holds creates no secret: the holder does, once.
    path = config_file(tmp_path)
    instance = open_instance(str(path))
    monkeypatch.setattr(launcher, "START_TIMEOUT", 0.2)
    served = []
    monkeypatch.setattr(launcher, "_serve_locked", lambda instance, secret, *, browser: served.append(secret) or 0)
    with try_lock(instance):
        assert main(str(path), None, browser=False) == 2
    assert "another start of this instance holds" in capsys.readouterr().err
    assert served == [] and not instance.secret_path.exists()
    assert main(str(path), None, browser=False) == 0
    assert served == [load_or_create_secret(instance)]


def test_main_refuses_an_empty_secret(tmp_path, capsys):
    path = config_file(tmp_path)
    instance = open_instance(str(path))
    instance.secret_path.write_text("\n", encoding="utf-8")
    assert main(str(path), None, browser=False) == 2
    assert "app.secret is empty" in capsys.readouterr().err


async def test_find_running_rejects_wrong_proof(tmp_path):
    instance = open_instance(str(config_file(tmp_path)))
    secret = load_or_create_secret(instance)

    async def answer(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        body = json.dumps(
            {"app": "colliculus", "instance": instance.instance_id, "proof": "0" * 64}
        ).encode()
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n")
        writer.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(answer, "127.0.0.1", 0)
    async with server:
        port = server.sockets[0].getsockname()[1]
        instance.app_json.write_text(
            json.dumps({"port": port, "pid": 1, "instance": instance.instance_id})
        )
        assert await asyncio.to_thread(find_running, instance, secret) is None


async def test_run_app_end_to_end(tmp_path):
    new = {"question": "Better drill by now?", "about": "drilling", "chat": "c1"}
    instance, secret, port, task = await started(
        tmp_path, {"questions": []}, {"again": [], "new": [new]}
    )
    try:
        written = json.loads(instance.app_json.read_text())
        assert written["port"] == port and written["instance"] == instance.instance_id
        assert await asyncio.to_thread(find_running, instance, secret) == port
        async with httpx2.AsyncClient(base_url=f"http://127.0.0.1:{port}") as web:
            assert (await web.get(f"/start?key={secret}")).status_code == 303
            for _ in range(200):  # the first run, by itself, in the background
                page = await web.get("/questions")
                if "Better drill by now?" in page.text:
                    break
                await asyncio.sleep(0.02)
            assert page.status_code == 200 and "Better drill by now?" in page.text
        token = McpToken(instance).value
        async with Client(f"http://127.0.0.1:{port}/mcp", auth=token) as mcp:
            answer = json.loads((await mcp.call_tool("next_questions", {})).content[0].text)
            assert [q["question"] for q in answer["questions"]] == ["Better drill by now?"]
        async with httpx2.AsyncClient() as wrong:
            headers = {"Authorization": "Bearer wrong"}
            assert (
                await wrong.post(f"http://127.0.0.1:{port}/mcp", json={}, headers=headers)
            ).status_code == 401
        # as main does: the lock is the launcher's, not run_app's
        lock = instance_module.try_lock(instance)
        assert await asyncio.to_thread(stop_running, instance, secret, timeout=0.3) == "timeout"
        await asyncio.wait_for(task, 10)  # the /quit of stop_running ended it
        lock.release()
    finally:
        if not task.done():
            task.cancel()
            await asyncio.wait({task})
    assert not instance.app_json.exists()
    assert await asyncio.to_thread(stop_running, instance, secret) == "not running"


async def test_quitting_does_not_wait_for_the_language_model(tmp_path):
    inside, go = threading.Event(), threading.Event()

    def slow(system, user):
        inside.set()
        go.wait(20)
        return {"questions": []}

    instance, secret, port, task = await started(tmp_path, slow)
    assert await asyncio.to_thread(inside.wait, 5)
    task.cancel()
    done, _ = await asyncio.wait({task}, timeout=5)
    assert done
    go.set()


async def test_forwarded_headers_do_not_name_the_client(tmp_path, monkeypatch):
    """The pages look at the connection's address: a header could name another one, with FORWARDED_ALLOW_IPS=* also
    from another computer. A reverse proxy on this computer counts as this computer."""
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "*")
    instance, secret, port, task = await started(tmp_path)
    try:
        async with httpx2.AsyncClient(base_url=f"http://127.0.0.1:{port}") as web:
            r = await web.get("/health", headers={"X-Forwarded-For": "192.168.1.7"})
        assert r.status_code == 200
    finally:
        await stopped(instance, secret, task)


async def test_stop_running_stops_a_locked_app(tmp_path):
    instance, secret, port, task = await started(tmp_path)
    lock = instance_module.try_lock(instance)

    async def release_when_done():
        await asyncio.wait({task})
        lock.release()  # main leaves `with lock:` once run_app has returned

    releaser = asyncio.create_task(release_when_done())
    assert await asyncio.to_thread(stop_running, instance, secret) == "stopped"
    await releaser
    assert not instance.app_json.exists()


async def test_second_start_hands_over(tmp_path, capsys, opened):
    instance, secret, port, task = await started(tmp_path)
    lock = try_lock(instance)  # as main does
    try:
        assert await asyncio.to_thread(main, str(instance.config_path), None, browser=False) == 0
        assert opened == []
        assert await asyncio.to_thread(main, str(instance.config_path), None) == 0
        assert opened == [start_url(port, secret)]
        assert f"colliculus is already running: http://127.0.0.1:{port}" in capsys.readouterr().out
        assert await asyncio.to_thread(main, str(instance.config_path), None, url=True) == 0
        assert capsys.readouterr().out.strip() == start_url(port, secret)
    finally:
        lock.release()
        await stopped(instance, secret, task)


def test_include_is_entered_on_start(tmp_path, capsys):
    other = tmp_path / "other.toml"
    other.write_text(SPINE, encoding="utf-8")
    with socket.create_server(("127.0.0.1", 0)) as busy:
        port = busy.getsockname()[1]
        config = config_file(tmp_path, port=port)
        assert main(str(config), str(other), browser=False) == 2
    err = capsys.readouterr().err
    assert err == f"colli app: port {port} is taken; change [server] port in {config}\n"
    assert load_config(config).include == other
    assert (tmp_path / "logs" / "colliculus.log").read_text().count("is taken") == 1


@pytest.mark.skipif(os.name == "nt", reason="Windows makes up a home folder for any ~name")
def test_an_include_of_an_unknown_user_is_named(tmp_path, capsys):
    config = config_file(tmp_path)
    before = config.read_bytes()
    assert main(str(config), "~nosuchuser-colliculus-test/spine.toml", browser=False) == 2
    assert "config error: include: the ~ of '~nosuchuser-colliculus-test/spine.toml'" in capsys.readouterr().err
    assert config.read_bytes() == before


def test_a_broken_own_file_is_a_config_error(tmp_path, capsys):
    # were the file taken, the start would still fail
    with socket.create_server(("127.0.0.1", 0)) as busy:
        config = config_file(tmp_path, port=busy.getsockname()[1], extra="nonsense = 1\n")
        assert main(str(config), None, browser=False) == 2
    assert "config error: unknown key: nonsense" in capsys.readouterr().err


@pytest.mark.skipif(not hasattr(signal, "SIGHUP"), reason="no SIGHUP on Windows")
async def test_sighup_stops_the_app_cleanly(tmp_path):
    instance, secret, port, task = await started(tmp_path)
    os.kill(os.getpid(), signal.SIGHUP)  # a closed terminal, a logout
    await asyncio.wait_for(task, 10)  # ends without an error, not cancelled
    assert not instance.app_json.exists()
    assert signal.getsignal(signal.SIGHUP) is signal.SIG_DFL  # put back


@pytest.mark.skipif(not hasattr(signal, "SIGHUP"), reason="no SIGHUP on Windows")
async def test_an_ignored_sighup_stays_ignored(tmp_path):
    previous = signal.signal(signal.SIGHUP, signal.SIG_IGN)  # nohup colli app &
    try:
        instance, secret, port, task = await started(tmp_path)
        assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN
        await stopped(instance, secret, task)
        assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN
    finally:
        signal.signal(signal.SIGHUP, previous)


def test_an_unwritable_app_json_names_the_file(tmp_path, capsys):
    with socket.create_server(("127.0.0.1", 0)) as probe:
        free = probe.getsockname()[1]
    config = config_file(tmp_path, port=free)
    (tmp_path / "app.json").mkdir()  # a folder where app.json should be written
    assert main(str(config), None, browser=False) == 2
    err = capsys.readouterr().err
    assert str(tmp_path / "app.json") in err and "cannot serve" not in err


async def test_neither_token_nor_question_is_logged(tmp_path, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    new = {"question": "Secret question?", "about": "", "chat": "c1"}
    instance, secret, port, task = await started(
        tmp_path, {"questions": []}, {"again": [], "new": [new]}
    )
    token = McpToken(instance).value
    try:
        async with Client(f"http://127.0.0.1:{port}/mcp", auth=token) as mcp:
            await mcp.call_tool("next_questions", {})
    finally:
        await stopped(instance, secret, task)
    out, err = capfd.readouterr()
    assert "colliculus: http://127.0.0.1" in out
    logged = [
        record.getMessage() for record in caplog.records if record.name.startswith("colliculus")
    ]
    for text in (*logged, out, err):
        assert token not in text and secret not in text and "Secret question" not in text
    assert not [r for r in caplog.records if token in r.getMessage()]
