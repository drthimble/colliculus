"""What security.py, session.py, language.py, sidebar.py and companion.py need of Colliculus alone; Thalamus has the
same files."""

from typing import NamedTuple

from colliculus_app.i18n import LANGUAGES, pick_language
from colliculus_app.instance import HEALTH_NONCE, Instance, health_proof
from colliculus_app.names import APP_NAME

# Paths beside /mcp that the guard leaves alone: none.
PASSED: frozenset[str] = frozenset()


class Companion(NamedTuple):
    key: str  # its switch in [app] of spine.toml, its addresses and its icons here
    title: str
    command: str


COMPANION = Companion("thalamus", "Thalamus", "thalamus")  # the other app Spine starts

__all__ = [
    "APP_NAME",
    "COMPANION",
    "HEALTH_NONCE",
    "LANGUAGES",
    "PASSED",
    "Companion",
    "Instance",
    "health_proof",
    "pick_language",
]
