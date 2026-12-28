"""What security.py, session.py, language.py and sidebar.py need of Colliculus alone; Thalamus has the same files."""

from colliculus_app.i18n import LANGUAGES, pick_language
from colliculus_app.instance import HEALTH_NONCE, Instance, health_proof
from colliculus_app.names import APP_NAME

# Paths beside /mcp that the guard leaves alone: none.
PASSED: frozenset[str] = frozenset()

__all__ = [
    "APP_NAME",
    "HEALTH_NONCE",
    "LANGUAGES",
    "PASSED",
    "Instance",
    "health_proof",
    "pick_language",
]
