"""`colli app --backup-list`: what an update must copy before it installs, and puts back when that
fails. Spine's update helper reads it, so the form of the JSON object is the same in Spine,
Thalamus and Colliculus. Nothing is created, and the config file is not read: no path depends on
it, and an update must be possible with a broken one."""

from __future__ import annotations

import json
import stat
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from colliculus_app.instance import Instance, InstanceError, locate_instance
from colliculus_app.running import fail

VERSION = 1  # of the form of the object
# Names in the instance folder that are left out on purpose: the log, and what only says that an app
# of the instance runs.
LEFT = frozenset({"logs", "app.json", "app.lock"})


def backup_list(instance: Instance) -> dict:
    """The database, the config file and the folders of `instance` that there are, as absolute
    paths with links followed, and the build of the installed package (None without one). An OSError
    when one of them cannot be looked at: a shorter list would pass for a full one."""
    try:
        build = version("drthimble-colliculus").partition("+")[2] or None
    except PackageNotFoundError:  # run from the source code without an installation
        build = None
    return {
        "version": VERSION,
        "build": build,
        "databases": _there(stat.S_ISREG, instance.db_path),
        "files": _there(stat.S_ISREG, instance.config_path),
        "folders": _there(stat.S_ISDIR, instance.secrets_dir, instance.home / "taste"),
    }


def _there(kind, *paths: Path) -> list[str]:
    """Those of `paths` that are of `kind`, resolved. Not Path.is_file or is_dir: they take a path
    that may not be looked at for a missing one."""
    found = []
    for path in paths:
        try:
            mode = path.stat().st_mode
        except FileNotFoundError:
            continue
        if kind(mode):
            found.append(str(path.resolve()))
    return found


def print_backup_list(config: str | None) -> int:
    """Print the list of the instance of `config`; exit code 0, or 2 with the reason on stderr."""
    try:
        found = backup_list(locate_instance(config))
    except (InstanceError, OSError) as exc:
        return fail(f"colli app: {exc}")
    # escaped to ASCII, which is UTF-8 whatever the platform makes of stdout
    print(json.dumps(found))
    return 0
