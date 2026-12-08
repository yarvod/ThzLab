"""Digitizing in the background: entries wait for their model in a queue, the window
keeps working, and each answer is told when it comes."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal
from thzlab_core.domain.entry import Entry

from thzlab_gui.models.journal import JournalModel
from thzlab_gui.models.workers import Outcome, Workers

# Pages go to a server one entry after another, two at a time
THREADS = 2


@dataclass(frozen=True)
class _Digitize:
    entry_id: str


@dataclass(frozen=True)
class _Propose:
    entry_id: str


class DigitizeQueue(QObject):
    digitized = Signal(str)  # entry id: it is a draft now
    proposed = Signal(str, object)  # entry id, the Entry as the model would make it
    failed = Signal(str, str)  # entry id, why
    busy_changed = Signal(int)  # how many entries wait or are read

    def __init__(self, journal: JournalModel, parent: QObject | None = None):
        super().__init__(parent)
        self._journal = journal
        self._workers = Workers(THREADS, self)
        self._workers.done.connect(self._done)
        self._waiting: set[str] = set()

    @property
    def pending(self) -> int:
        return self._workers.pending

    def is_waiting(self, entry_id: str) -> bool:
        return entry_id in self._waiting

    def digitize(self, entry_id: str, provider: str | None = None, hint: str = ""):
        """Read the entry's pages; it becomes a draft (or `failed`)."""
        journal = self._journal.journal
        self._start(
            _Digitize(entry_id), lambda: journal.digitize(entry_id, provider, hint)
        )

    def propose(self, entry_id: str, provider: str | None = None, hint: str = ""):
        """Read the pages again without saving: `proposed` brings the entry it would be."""
        journal = self._journal.journal
        self._start(
            _Propose(entry_id), lambda: journal.propose(entry_id, provider, hint)
        )

    def wait(self) -> None:
        self._workers.wait()

    def _start(self, key, work) -> None:
        self._waiting.add(key.entry_id)
        self._workers.start(key, work)
        self.busy_changed.emit(self.pending)

    def _done(self, outcome: Outcome) -> None:
        key = outcome.key
        self._waiting.discard(key.entry_id)
        if isinstance(key, _Digitize):
            # The entry changed either way: a draft, or failed
            self._journal.touched(key.entry_id)
        if outcome.failed:
            self.failed.emit(key.entry_id, outcome.message)
        elif isinstance(key, _Digitize):
            self.digitized.emit(key.entry_id)
        else:
            entry: Entry = outcome.result
            self.proposed.emit(key.entry_id, entry)
        self.busy_changed.emit(self.pending)
