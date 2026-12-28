"""What instance.py and running.py need of Colliculus alone; both files are the same in Spine and Thalamus."""

from __future__ import annotations

import json
from pathlib import Path

DIR_NAME = "colliculus"  # the instance folder's name below the user's data folder
CONFIG_NAME = "colliculus.toml"
LOG_NAME = "colliculus.log"  # the app log in logs/: the launcher writes it
FOLDERS = ("logs",)  # what an instance has besides secrets/
PRIVATE = ("colliculus.db*", "taste")  # what else no other user of the computer may read
COMMAND = "colli app"
APP_NAME = "colliculus"  # in its messages and in the answer of GET /health
NOT_FOUND = "config file not found: "
MINIMAL_CONFIG = (
    "# colliculus.toml of this instance, created by `colli app`; its pages edit this file and keep\n"
    "# your comments.\n"
    "{include}"
    "[server]\n"
    "port = 8750\n"
)


def minimal_config(home: Path) -> str:
    """The first colliculus.toml of the instance folder `home`: it includes the spine.toml of
    Spine's own instance folder beside it, if there is one."""
    spine = home.parent / "spine" / "spine.toml"
    include = f"include = {json.dumps(str(spine), ensure_ascii=False)}\n" if spine.is_file() else ""
    return MINIMAL_CONFIG.format(include=include)


class OwnPaths:
    home: Path

    @property
    def db_path(self) -> Path:
        """The questions and all that belongs to them (colliculus/store.py)."""
        return self.home / "colliculus.db"
