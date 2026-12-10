"""Digitizing in the background: entries wait for their model in a queue, the window
keeps working, and each answer is told when it comes.

The queue is a batch a person can follow and steer: how many entries are read, wait or
failed, and Pause (no new entry goes to the model; those it reads now finish), Resume,
Stop (those waiting leave the queue and stay `digitizing`: the entry offers to read them
again). A request already sent cannot be taken back from the server, so it finishes.
Reading an entry again for a person editing it goes apart from the batch, at once.
"""

from __future__ import annotations

import enum
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, Signal
from thzlab_core.application.journal import Proposal
from thzlab_core.domain.entry import Entry

from thzlab_gui.models.journal import JournalModel
from thzlab_gui.models.workers import Outcome, Workers

# Pages go to a server one entry after another, two at a time
THREADS = 2
DIGITIZING = "status:digitizing"
log = logging.getLogger("thzlab_gui.queue")


class State(enum.Enum):
    WAITING = "waiting"
    READING = "reading"
    DONE = "done"
    FAILED = "failed"
    STOPPED = "stopped"  # left the queue before the model read it


@dataclass(eq=False)
class QueueItem:
    """An entry of the batch and what came of it."""

    entry_id: str
    provider: str | None = None
    hint: str = ""
    state: State = State.WAITING
    started: float | None = None  # time.monotonic() as the model got it
    seconds: float | None = None
    message: str = ""  # why it failed
    entries: tuple[str, ...] = field(default_factory=tuple)  # the entries it came to

    @property
    def pending(self) -> bool:
        return self.state in (State.WAITING, State.READING)

    @property
    def shown(self) -> str:
        """The entry a person opens for it: the first it came to (the entry of its day
        it may have joined), else the entry itself."""
        return self.entries[0] if self.entries else self.entry_id


@dataclass(frozen=True)
class _Propose:
    entry_id: str


class DigitizeQueue(QObject):
    digitized = Signal(str)  # entry id: its text is read (each entry made is told)
    proposed = Signal(str, object)  # entry id, the Entry as the model would make it
    failed = Signal(str, str)  # entry id, why
    busy_changed = Signal(int)  # how many entries wait or are read
    progress = Signal()  # the batch changed: an item, its state, the pause

    def __init__(
        self,
        journal: JournalModel,
        parent: QObject | None = None,
        threads: int = THREADS,
    ):
        super().__init__(parent)
        self._journal = journal
        self._threads = threads
        self._workers = Workers(threads, self)
        self._workers.done.connect(self._done)
        self._proposals = Workers(1, self)
        self._proposals.done.connect(self._proposal_done)
        self._proposing: set[str] = set()
        self.items: list[QueueItem] = []
        self.paused = False

    # What the batch is

    @property
    def pending(self) -> int:
        """Entries waiting or read now, re-readings for the editor among them."""
        return sum(item.pending for item in self.items) + len(self._proposing)

    def count(self, state: State) -> int:
        return sum(item.state is state for item in self.items)

    @property
    def finished(self) -> int:
        """Entries of the batch the model is through with, read or failed."""
        return self.count(State.DONE) + self.count(State.FAILED)

    def is_waiting(self, entry_id: str) -> bool:
        return entry_id in self._proposing or any(
            item.entry_id == entry_id and item.pending for item in self.items
        )

    def average_seconds(self) -> float | None:
        """How long the model took for an entry of this batch, on average."""
        times = [item.seconds for item in self.items if item.seconds is not None]
        return sum(times) / len(times) if times else None

    def seconds_left(self) -> float | None:
        """About how long the rest of the batch takes, when it can be told."""
        average = self.average_seconds()
        left = self.count(State.WAITING) + self.count(State.READING)
        if average is None or not left:
            return None
        return average * left / self._threads

    def interrupted(self) -> list[str]:
        """Entries still `digitizing` that no model reads: the program was closed, or a
        person stopped the queue."""
        found = self._journal.journal.search(DIGITIZING)
        return [hit.entry.id for hit in found if not self.is_waiting(hit.entry.id)]

    # Asked of it

    def digitize(self, entry_id: str, provider: str | None = None, hint: str = ""):
        """Read the entry's pages into the journal (or it is `failed`). A batch that ended
        gives way to a new one."""
        if not any(item.pending for item in self.items):
            self.items = [item for item in self.items if item.pending]
        self.items.append(QueueItem(entry_id, provider, hint))
        self._changed()

    def digitize_all(self, entry_ids: list[str]) -> None:
        for entry_id in entry_ids:
            self.digitize(entry_id)

    def propose(self, entry_id: str, provider: str | None = None, hint: str = ""):
        """Read the pages again without saving, apart from the batch: `proposed` brings
        the entry it would be."""
        journal = self._journal.journal
        self._proposing.add(entry_id)
        self._proposals.start(
            _Propose(entry_id), lambda: journal.propose(entry_id, provider, hint)
        )
        self.busy_changed.emit(self.pending)

    def pause(self) -> None:
        self.paused = True
        log.info("paused: %d waiting", self.count(State.WAITING))
        self._changed()

    def resume(self) -> None:
        self.paused = False
        log.info("resumed: %d waiting", self.count(State.WAITING))
        self._changed()

    def stop(self) -> None:
        """Those waiting leave the queue; those read now finish."""
        for item in self.items:
            if item.state is State.WAITING:
                item.state = State.STOPPED
        if self.count(State.STOPPED):
            log.info("stopped: %d left the queue", self.count(State.STOPPED))
        self.paused = False
        self._changed()

    def retry_failed(self) -> None:
        """The failed and stopped entries of the batch wait for the model again."""
        for item in self.items:
            if item.state in (State.FAILED, State.STOPPED):
                item.state, item.message, item.seconds = State.WAITING, "", None
        log.info("again: %d waiting", self.count(State.WAITING))
        self._changed()

    def wait(self) -> None:
        """Until the model ends what it reads now (closing the window); the waiting ones
        stay `digitizing` and are offered again next time."""
        self.stop()
        self._workers.wait()
        self._proposals.wait()

    # Inside

    def _changed(self) -> None:
        self._dispatch()
        self.busy_changed.emit(self.pending)
        self.progress.emit()

    def _dispatch(self) -> None:
        if self.paused:
            return
        reading = self.count(State.READING)
        for item in self.items:
            if reading >= self._threads:
                return
            if item.state is State.WAITING:
                item.state, item.started = State.READING, time.monotonic()
                log.info("%s goes to the model", item.entry_id)
                self._workers.start(item, self._work(item))
                reading += 1

    def _work(self, item: QueueItem) -> Callable[[], tuple[Entry, ...]]:
        journal = self._journal.journal
        return lambda: journal.digitize(item.entry_id, item.provider, item.hint)

    def _done(self, outcome: Outcome) -> None:
        item: QueueItem = outcome.key
        item.seconds = round(time.monotonic() - (item.started or time.monotonic()), 1)
        if outcome.failed:
            item.state, item.message = State.FAILED, outcome.message
            log.warning("%s failed: %s", item.entry_id, outcome.message)
            # The entry changed: `failed` with what the model said
            self._journal.touched(item.entry_id)
            self.failed.emit(item.entry_id, outcome.message)
        else:
            read: tuple[Entry, ...] = outcome.result
            item.state, item.entries = State.DONE, tuple(entry.id for entry in read)
            log.info(
                "%s read in %.1f s: %s",
                item.entry_id,
                item.seconds,
                ", ".join(item.entries),
            )
            self._journal.digitized(item.entry_id, item.entries)
            for entry_id in item.entries:
                self.digitized.emit(entry_id)
        self._changed()

    def _proposal_done(self, outcome: Outcome) -> None:
        entry_id = outcome.key.entry_id
        self._proposing.discard(entry_id)
        if outcome.failed:
            self.failed.emit(entry_id, outcome.message)
        else:
            proposal: Proposal = outcome.result
            made = tuple(entry.id for entry in proposal.others)
            self._journal.touched(*made)  # new, or entries of their days they joined
            for other in made:  # dates new on pages added later
                self.digitized.emit(other)
            self.proposed.emit(entry_id, proposal.entry)
        self.busy_changed.emit(self.pending)
