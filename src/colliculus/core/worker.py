"""The run in the background: a thread looks every few minutes whether something is due, and at once
when the user asks for a run. It is a daemon: a call to the language model may take minutes, and
quitting the app does not wait for it. Nothing is lost by that, each packet of a run is stored as a
whole or not at all."""

from __future__ import annotations

import logging
import threading
from datetime import datetime

from colliculus.core.config import ConfigError
from colliculus.core.runner import Busy, Runner
from colliculus.core.spine import SpineError

log = logging.getLogger(__name__)

INTERVAL = 300.0  # seconds between two looks; each reads the whole wiki


class Worker:
    def __init__(self, runner: Runner, *, interval: float = INTERVAL) -> None:
        self.runner = runner
        # what the last look lacked: a SpineError's code, or "config"
        self.trouble: str | None = None
        self._interval = interval
        self._wanted = False  # asked for, not begun
        self._active = False  # looking or running because of it
        self._stopped = False
        self._wake = threading.Event()
        self._thread = threading.Thread(target=self._work, name="colliculus-run", daemon=True)

    @property
    def busy(self) -> bool:
        """A run is under way or about to start."""
        return self._wanted or self._active or self.runner.running

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        """Start no further run; one that is under way is left to itself."""
        self._stopped = True
        self._wake.set()

    def ask(self) -> bool:
        """Have everything done now. False while a run is under way or about to start."""
        if self.busy:
            return False
        self._wanted = True
        self._wake.set()
        return True

    def _work(self) -> None:
        while not self._stopped:
            self._look()
            self._wake.wait(self._interval)
            self._wake.clear()

    def _look(self) -> None:
        now = datetime.now().astimezone()
        self._active, self._wanted = self._wanted, False
        try:
            if self._active:
                self.runner.run(now, everything=True)
            elif self.runner.ready(now) and self.runner.due(now):
                self.runner.run(now)
            self.trouble = None
        except SpineError as exc:
            self.trouble = exc.code
        except ConfigError:
            self.trouble = "config"
        except Busy:
            pass
        except Exception as exc:
            # the thread must live on; the text of an error may hold a question
            if not self._stopped:
                log.error("the run failed: %s", type(exc).__name__)
        finally:
            self._active = False
