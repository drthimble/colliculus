"""The run in the background: a thread looks every few minutes (search_every_minutes) whether something
is due, and at once when the user asks for a run. It is a daemon: a call to the language model may take minutes, and
quitting the app does not wait for it. Nothing is lost by that, each packet of a run is stored as a
whole or not at all."""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime

from colliculus.config import SETTINGS, ConfigError
from colliculus.runner import Busy, Runner
from colliculus.spine import SpineError

log = logging.getLogger(__name__)

CHECK = 60.0  # seconds after which the clock and the settings are read again


class Worker:
    def __init__(self, runner: Runner, *, interval: float | None = None) -> None:
        """`interval`: seconds between two looks instead of the minutes in the settings (tests)."""
        self.runner = runner
        # what the last look lacked: a SpineError's code, or "config"
        self.trouble: str | None = None
        self._interval = interval
        self._wanted = False  # asked for, not begun
        self._whole = False  # what is asked for is the whole search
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

    def ask(self, *, whole: bool = False) -> bool:
        """Have everything done now that waits; `whole`: with the search of the whole history.
        False while a run is under way or about to start."""
        if self.busy:
            return False
        self._whole = whole
        self._wanted = True
        self._wake.set()
        return True

    def _pause(self) -> float | None:
        """Seconds between two looks, each of which reads the whole wiki; None: never look."""
        if self._interval is not None:
            return self._interval
        try:
            minutes = self.runner.config().search_every_minutes
        except ConfigError:  # the page Settings says what is wrong with the file
            minutes = SETTINGS["search_every_minutes"]
        return minutes * 60 or None

    def _work(self) -> None:
        last = None
        while not self._stopped:
            pause = self._pause()
            # by the clock, since a wait stands still while the computer sleeps
            due = pause is not None and (last is None or not 0 <= time.time() - last < pause)
            if self._wanted or due:
                self._look()
                last = time.time()
            # no longer than CHECK: the settings may have changed
            self._wake.wait(CHECK if pause is None else min(pause, CHECK))
            self._wake.clear()

    def _look(self) -> None:
        now = datetime.now().astimezone()
        self._active, self._wanted = self._wanted, False
        try:
            if self._active:
                self.runner.run(now, everything=True, whole=self._whole)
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
