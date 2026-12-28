"""What became of the questions from contradictions, for Spine to fetch (`colli corrections`): the
answer, or that the user put the question away. The store keeps each until its entry has left the
page (store.py, table correction), so Spine sees the same ones again and takes each once."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection
from contextlib import closing
from pathlib import Path
from typing import Any

from colliculus.store import FOLDER

VERSION = 1  # of the format; a Spine that does not know it fetches nothing


def read_corrections(db: Path, wikis: Collection[str]) -> list[dict[str, Any]]:
    """Those of `wikis`, the oldest first, as Spine reads them; `text` is None for a question put
    away. `repo` is the folder of the wiki it was read from, since another Spine may have a wiki of
    the same name; "" while the app has not looked yet. Only reads, also beside the running app, and
    creates no file; without a database, or with one from before the table, there are none."""
    if not db.is_file():
        return []
    # Even a read-only connection leaves a write-ahead log behind where there is none. Without one
    # nobody has the database open, so it is read as a file that does not change.
    alone = not db.with_name(f"{db.name}-wal").exists()
    uri = f"{db.as_uri()}?mode=ro{'&immutable=1' if alone else ''}"
    with closing(sqlite3.connect(uri, uri=True)) as con:
        con.row_factory = sqlite3.Row
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'correction'").fetchone():
            return []
        rows = con.execute(
            "SELECT question AS id, wiki, COALESCE(value, '') AS repo, topic, subject, sources, date, text"
            " FROM correction LEFT JOIN meta ON key = ? || wiki"
            " WHERE sources <> '[]' ORDER BY date, conflict",
            (FOLDER,),
        ).fetchall()
    return [
        {**dict(row), "sources": json.loads(row["sources"])} for row in rows if row["wiki"] in wikis
    ]
