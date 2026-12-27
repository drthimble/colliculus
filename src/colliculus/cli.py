"""colli: app | run."""

from __future__ import annotations

import argparse
import logging
import shutil
import sqlite3
import sys
import tempfile
from collections.abc import Sequence
from contextlib import closing
from datetime import datetime
from pathlib import Path

from colliculus.app.instance import (
    Instance,
    InstanceError,
    locate_instance,
    minimal_config,
    open_instance,
    try_lock,
)
from colliculus.core.choose import activity, ranked
from colliculus.core.config import ConfigError, load_config
from colliculus.core.runner import Runner
from colliculus.core.spine import SpineError
from colliculus.core.store import Store

SHOWN = 20


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="colli", description="Colliculus: the questions worth asking")
    commands = parser.add_subparsers(dest="command", required=True)
    app = commands.add_parser("app", help="run the local app: its pages and /mcp")
    app.add_argument("--config", metavar="PATH", help="the colliculus.toml of the instance; its folder is the instance")
    app.add_argument("--include", metavar="PATH", help="the spine.toml to read; it is entered in the config file")
    exclusive = app.add_mutually_exclusive_group()
    exclusive.add_argument("--no-browser", action="store_true", help="do not open the browser")
    exclusive.add_argument("--quit", action="store_true", help="stop the running app and wait until it has stopped")
    exclusive.add_argument(
        "--url", action="store_true", help="print the start URL of the running app (exit code 1 when none runs)"
    )
    run = commands.add_parser("run", help="look for questions once, now, and print the first ones")
    run.add_argument("--config", metavar="PATH", help="the colliculus.toml of the instance; its folder is the instance")
    run.add_argument("--dry", action="store_true", help="work on a copy and change nothing")
    args = parser.parse_args(argv)
    if args.command == "app":
        from colliculus.app import launcher

        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
        for noisy in ("httpx2", "httpcore2", "mcp", "fastmcp"):
            logging.getLogger(noisy).setLevel(logging.WARNING)
        return launcher.main(args.config, args.include, browser=not args.no_browser, quit=args.quit, url=args.url)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")
    try:
        return _run(args.config, dry=args.dry)
    except (ConfigError, InstanceError, SpineError, OSError) as exc:
        print(f"colli run: {exc}", file=sys.stderr)
        return 2


def _run(config: str | None, *, dry: bool) -> int:
    if not dry:
        instance = open_instance(config)
        lock = try_lock(instance)
        if lock is None:
            print("colli run: the app is running; use Search now on its page Questions, or --dry", file=sys.stderr)
            return 2
        with lock:
            return _once(instance.config_path, instance.db_path, instance.home)
    with tempfile.TemporaryDirectory(prefix="colliculus-") as temp:
        instance, folder = locate_instance(config), Path(temp)
        return _once(_copy(instance, folder), folder / instance.db_path.name, folder)


def _copy(instance: Instance, folder: Path) -> Path:
    """Copy the instance's questions and taste into `folder`; the config to use, the first one if it has none yet."""
    if instance.db_path.is_file():
        with (
            closing(sqlite3.connect(f"{instance.db_path.as_uri()}?mode=ro", uri=True)) as source,
            closing(sqlite3.connect(folder / instance.db_path.name)) as target,
        ):
            source.backup(target)
    if (instance.home / "taste").is_dir():
        shutil.copytree(instance.home / "taste", folder / "taste")
    if instance.config_path.is_file():
        return instance.config_path
    first = folder / instance.config_path.name
    first.write_text(minimal_config(instance.home), encoding="utf-8")
    return first


def _once(config: Path, db: Path, folder: Path) -> int:
    now = datetime.now().astimezone()
    with closing(Store(db)) as store:
        runner = Runner(lambda: load_config(config), store, folder)
        report = runner.run(now, everything=True)
        print(
            f"{report.new} new, {report.again} asked again, {report.answers} answers, {report.chats} chats read; "
            f"{report.tokens_in} tokens in, {report.tokens_out} out"
        )
        for error in report.errors:
            print(f"failed: {error}")
        today = now.date().isoformat()
        questions = ranked(store.questions(), activity(runner.chats(), today), today)
        print(f"{len(questions)} questions, the first {min(len(questions), SHOWN)}:")
        for question in questions[:SHOWN]:
            print(f"  {question.id}  {len(question.asked_days)}x  {question.topic or '-'}  {question.text}")
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main())
