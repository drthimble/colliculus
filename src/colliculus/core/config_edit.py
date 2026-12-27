"""Changing colliculus.toml: the user's comments and order stay, and a change the app could not load
is not written."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import tomlkit
from tomlkit.exceptions import TOMLKitError

from colliculus.core.config import ConfigError, load_config


def edit_config(path: Path, changes: Mapping[str, Any]) -> None:
    """Set each key of `changes` ("later_days", "server.port") to its value; None takes it away, and
    a table left empty with it. ConfigError, and nothing is written, when the file cannot be read or
    would not load afterwards."""
    load_config(path)  # a file in error is the user's to mend
    try:
        before = path.read_text(encoding="utf-8")
        document = tomlkit.parse(before)
    except (OSError, UnicodeDecodeError, TOMLKitError) as exc:
        raise ConfigError(f"{path.name} cannot be read ({type(exc).__name__})") from None
    for key, value in changes.items():
        document = _set(document, key, value)
    after = tomlkit.dumps(document)
    if after == before:
        return
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}-", suffix=".toml")
    try:
        with open(fd, "w", encoding="utf-8") as file:
            file.write(after)
        load_config(Path(temp))
        os.chmod(temp, path.stat().st_mode & 0o777)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


def _set(document: tomlkit.TOMLDocument, key: str, value: Any) -> tomlkit.TOMLDocument:
    name, _, sub = key.partition(".")
    if value is None:
        if not sub:
            document.pop(name, None)
        elif name in document:
            document[name].pop(sub, None)
            # the user's comments stay
            if not document[name] and "#" not in document[name].as_string():
                document.pop(name)
    elif sub:
        if name not in document:
            document.add(name, tomlkit.table())
        document[name][sub] = value
    elif name in document:
        document[name] = value
    else:  # at the top: after a table it would belong to that one
        line = tomlkit.document()
        line.add(name, value)
        return tomlkit.parse(line.as_string() + document.as_string())
    return document
