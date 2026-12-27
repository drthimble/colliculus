"""The token of /mcp: one per instance, kept in secrets/mcp.token, readable by the user alone. A new
one locks every client out that has the old one, at once."""

from __future__ import annotations

import hmac
import os
import secrets
import tempfile
from pathlib import Path

from colliculus.app.instance import Instance


class McpToken:
    def __init__(self, instance: Instance) -> None:
        self.instance = instance
        self._path = instance.secrets_dir / "mcp.token"
        try:
            self.value = self._path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            self.value = ""
        if not self.value:
            self.renew()

    def renew(self) -> None:
        value = secrets.token_urlsafe(32)
        fd, temp = tempfile.mkstemp(dir=self._path.parent, prefix=".token-")  # mode 0o600
        try:
            with open(fd, "w", encoding="utf-8") as file:
                file.write(value + "\n")
            os.replace(temp, self._path)
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise
        self.value = value

    def matches(self, token: str) -> bool:
        return hmac.compare_digest(token.encode("utf-8", "replace"), self.value.encode("utf-8"))
