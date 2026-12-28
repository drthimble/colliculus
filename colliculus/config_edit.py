"""Changing colliculus.toml: the user's comments and order stay, and a change the app could not load
is not written."""
# Counterparts: Spine's spine_app/config_edit.py and Thalamus' src/thalamus/core/config_edit.py, each with code of its
# own for the same job. What all three need of TOML stands in toml_file.py, the same file in all three.

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import tomlkit
from tomlkit.exceptions import TOMLKitError

from colliculus.config import ConfigError, load_config
from colliculus.toml_file import read_document, set_keys, write_document


def edit_config(path: Path, changes: Mapping[str, Any]) -> None:
    """Set each key of `changes` ("later_days", "server.port") to its value; None takes it away, and
    a table left empty with it. ConfigError, and nothing is written, when the file cannot be read or
    would not load afterwards."""
    load_config(path)  # a file in error is the user's to mend
    try:
        document = read_document(path)
    except (OSError, UnicodeDecodeError, TOMLKitError) as exc:
        raise ConfigError(f"{path.name} cannot be read ({type(exc).__name__})") from None
    before = tomlkit.dumps(document)
    for key, value in changes.items():
        document = _set(document, key, value)
    if tomlkit.dumps(document) != before:
        write_document(path, document, load_config)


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
        set_keys(document[name], {sub: value})
    elif name in document:
        document[name] = value
    else:  # at the top: after a table it would belong to that one
        line = tomlkit.document()
        line.add(name, value)
        return tomlkit.parse(line.as_string() + document.as_string())
    return document
