"""Work of the journal that waits (a model, a thumbnail, a server's check) in a pool of
threads; what comes of it is told back in the window's thread."""

from __future__ import annotations

import itertools
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot
from thzlab_core.application.errors import JournalError

UNEXPECTED = "unexpected error: see the program's output"


@dataclass
class Outcome:
    """What a job came to: its result, or the error the journal gave."""

    key: Any
    result: Any = None
    error: str | None = None
    ended: bool = False  # False: the job broke off with an unexpected exception

    @property
    def failed(self) -> bool:
        return self.error is not None or not self.ended

    @property
    def message(self) -> str:
        return self.error if self.error is not None else UNEXPECTED


class _Job(QRunnable):
    def __init__(
        self, ticket: int, key: Any, work: Callable[[], Any], owner: "Workers"
    ):
        super().__init__()
        self._ticket = ticket
        self._key = key
        self._work = work
        self._owner = owner

    def run(self) -> None:
        outcome = Outcome(self._key)
        try:
            outcome.result = self._work()
            outcome.ended = True
        except JournalError as error:
            outcome.error = str(error)
            outcome.ended = True
        finally:
            # An unexpected exception still ends the job for its owner; it propagates
            # to the pool, which prints it
            self._owner.job_ended.emit(self._ticket, outcome)


class Workers(QObject):
    """Jobs of one owner; `done(Outcome)` in the window's thread.

    A job holds no QObject of its own: the last reference to one would go in the
    worker's thread, and Qt deletes an object only in its own thread. It tells its end
    through `job_ended` of this object, which lives in the window's thread (its parent
    owns it), so the call is queued there."""

    done = Signal(object)
    job_ended = Signal(int, object)  # the job's ticket, its Outcome

    def __init__(self, threads: int, parent: QObject):
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(threads)
        self._tickets = itertools.count()
        self._running: set[int] = set()
        self.job_ended.connect(self._ended)

    @property
    def pending(self) -> int:
        return len(self._running)

    def start(self, key: Any, work: Callable[[], Any]) -> None:
        ticket = next(self._tickets)
        self._running.add(ticket)
        self._pool.start(_Job(ticket, key, work, self))

    def wait(self) -> None:
        """Until every job ended (closing the window)."""
        self._pool.waitForDone()

    @Slot(int, object)
    def _ended(self, ticket: int, outcome: Outcome) -> None:
        self._running.discard(ticket)
        self.done.emit(outcome)
