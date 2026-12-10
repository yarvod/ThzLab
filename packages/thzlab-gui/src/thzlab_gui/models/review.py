"""The review: one entry at a time beside its photos, what a person changes in it, and on
to the next. Drafts are reviewed in a row (accepting one opens the next); an entry
already in the journal is edited alone, and saving it is all."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from thzlab_core.application.errors import EntryNotFound
from thzlab_core.domain.digitized import (
    Attempt,
    DigitizedEntry,
    ReadingNotes,
    combined,
    last_reading,
    notes,
)
from thzlab_core.domain.entry import Entry, EntrySummary, Status
from thzlab_core.domain.grouping import InboxItem

from thzlab_gui.models.digitizing import DigitizeQueue
from thzlab_gui.models.journal import JournalModel

DRAFTS = "status:draft"


class ReviewModel(QObject):
    opened = Signal()  # another entry (or none) is under review
    edited = Signal()  # what a person changed, or that it was saved
    proposed = Signal(object)  # an Entry the model would make of the pages now
    redigitize_failed = Signal(str)
    finished = Signal()  # nothing is left to review
    counted = Signal()  # drafts came while reviewing: the count changed
    pages_changed = Signal()  # the entry's pages were moved, turned or added

    def __init__(
        self,
        journal: JournalModel,
        queue: DigitizeQueue,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self._journal = journal
        self._queue = queue
        self._order: list[str] = []
        self._drafts = True
        self.original: Entry | None = None
        self.entry: Entry | None = None
        # The model's last reading of its pages: one question, or the parts of one
        self._reading: tuple[Attempt, ...] = ()
        self._known: frozenset[str] = frozenset()  # the tags the journal knows
        queue.proposed.connect(self._proposal_came)
        queue.failed.connect(self._failed)
        queue.digitized.connect(self._draft_came)

    # What is under review

    @property
    def drafts(self) -> bool:
        """Drafts in a row (accept → next), or one entry of the journal edited alone."""
        return self._drafts

    @property
    def dirty(self) -> bool:
        return self.entry is not None and self.entry != self.original

    @property
    def position(self) -> int:
        """1-based place of the entry among those to review."""
        if self.entry is None or self.entry.id not in self._order:
            return 0
        return self._order.index(self.entry.id) + 1

    @property
    def count(self) -> int:
        return len(self._order)

    @property
    def waiting(self) -> bool:
        """The model is reading this entry's pages again."""
        return self.entry is not None and self._queue.is_waiting(self.entry.id)

    def attempt(self) -> Attempt | None:
        """The last digitizing of the entry: its model, time and tokens."""
        if self.entry is None:
            return None
        attempts = self._journal.journal.attempts(self.entry.id)
        return attempts[-1] if attempts else None

    def found(self) -> tuple[DigitizedEntry, ...]:
        """The entries the model found on this entry's photos the last time it read
        them, one per date, in the order written; this entry is one of them."""
        if self.entry is None:
            return ()
        mine = set(self.entry.images)
        return tuple(
            found.read
            for found in combined(self._reading, self.entry.images)
            if mine & set(found.pages)
        )

    def notes(self) -> ReadingNotes:
        """What the model's last reading tells of the entry and its pages now: a page
        missing after them or before them, their order, a reading out of date."""
        if self.entry is None:
            return ReadingNotes()
        return notes(self.entry, self._reading)

    def new_tags(self) -> tuple[str, ...]:
        """The entry's tags the journal does not know yet: the model made them, or a
        person typed them. They join the journal's when the entry is accepted."""
        if self.entry is None:
            return ()
        return tuple(tag for tag in self.entry.tags if tag not in self._known)

    @property
    def may_join(self) -> bool:
        """A photographed draft that begins before its first page (no date, or the
        model found so): it goes on from another entry."""
        entry = self.entry
        return (
            self._drafts
            and entry is not None
            and bool(entry.images)
            and (entry.date is None or self.notes().begins_before)
        )

    def join_candidates(self) -> list[EntrySummary]:
        """Entries the one under review may go on from, the likeliest first."""
        if self.entry is None:
            return []
        return self._journal.journal.preceding(self.entry.id)

    def drafts_waiting(self) -> list[str]:
        return [hit.entry.id for hit in self._journal.journal.search(DRAFTS)]

    # Opening

    def open_drafts(self, first: str | None = None) -> None:
        """Review the drafts, from `first` (else the newest)."""
        self._drafts = True
        self._order = self.drafts_waiting()
        if first is not None and first not in self._order:
            self._order.insert(0, first)
        self._load(first or (self._order[0] if self._order else None))

    def open_entry(self, entry_id: str) -> None:
        """Edit one entry; a draft opens among the drafts."""
        entry = self._journal.journal.entry(entry_id)
        if entry.status is Status.DRAFT:
            self.open_drafts(entry_id)
            return
        self._drafts = False
        self._order = [entry_id]
        self._load(entry_id)

    # Changes

    def edit(self, **changes) -> None:
        if self.entry is None:
            return
        edited = replace(self.entry, **changes)
        if edited != self.entry:
            self.entry = edited
            self.edited.emit()

    def take(self, proposal: Entry) -> None:
        """What the model proposed replaces the text and what it read of the pages."""
        self.edit(
            title=proposal.title,
            date=proposal.date,
            tags=proposal.tags,
            summary=proposal.summary,
            body=proposal.body,
        )

    def save(self) -> None:
        """Keep the changes (a draft stays a draft)."""
        if self.entry is None:
            return
        self.original = self.entry = self._journal.save(self.entry)
        self.edited.emit()

    def accept(self) -> None:
        """Save, accept a draft, and open the next one."""
        if self.entry is None:
            return
        current = self.entry.id
        self.save()
        if not self._drafts:
            return
        self._journal.accept(current)
        self._next_after(current)

    def trash(self) -> None:
        if self.entry is None:
            return
        current = self.entry.id
        self._journal.delete(current)
        self._next_after(current)

    def move_page(self, index: int, to: int) -> None:
        """The page at `index` moved to `to`: kept at once, as the pages are."""
        if self.entry is not None:
            self._pages_now(self._journal.move_page(self.entry.id, index, to))

    def order_pages(self, images: Sequence[str]) -> None:
        if self.entry is not None:
            self._pages_now(self._journal.order_pages(self.entry.id, images))

    def rotate_page(self, index: int, degrees: int) -> None:
        """The page at `index` turned to `degrees` clockwise: kept at once."""
        if self.entry is not None:
            self._pages_now(self._journal.rotate_page(self.entry.id, index, degrees))

    def remove_page(self, index: int) -> bool:
        """The page at `index` out of the entry, kept at once (the text stays until the
        pages left are read again): whether the photo went back to the inbox."""
        if self.entry is None:
            return False
        back = self._journal.remove_page(self.entry.id, index)
        self._pages_now(self._journal.journal.entry(self.entry.id))
        return back

    def inbox(self) -> list[InboxItem]:
        """Photos that may be added: those of the inbox."""
        return self._journal.journal.inbox()

    def add_pages(self, paths: Iterable[Path]) -> int:
        """Photos as the entry's last pages, then the pages read again; how many were
        added (none of photos the entry has)."""
        if self.entry is None:
            return 0
        added = self._journal.add_pages(self.entry.id, paths)
        if added:
            self._pages_now(self._journal.journal.entry(self.entry.id))
            self.redigitize()
        return added

    def join(self, into: str) -> None:
        """The entry under review goes on from `into`: its photos and text join it
        (what a person changed is saved first), and `into`, a draft now, opens in its
        place and is read again over all its pages."""
        if self.entry is None:
            return
        current = self.entry.id
        self.save()
        self._journal.join(current, into)
        place = self._order.index(current) if current in self._order else 0
        self._order = [i for i in self._order if i not in (current, into)]
        self._order.insert(place, into)
        self._load(into)
        self.redigitize()

    def changed_elsewhere(self, entry_id: str) -> None:
        """An entry written apart from the review (a reading joined pages of its day to
        it, here or in the bot): the one under review is taken as saved, whole when a
        person changed nothing, else its pages, so that saving it keeps them (the text
        saved meanwhile stays in its history)."""
        if self.entry is None or entry_id != self.entry.id:
            return
        try:
            saved = self._journal.journal.entry(entry_id)
        except EntryNotFound:
            return  # it went into another entry; what is under review stays
        if self.dirty:
            self._pages_now(saved)
        else:
            self._load(entry_id)

    def redigitize(self, provider: str | None = None, hint: str = "") -> None:
        if self.entry is not None:
            self._queue.propose(self.entry.id, provider, hint)
            self.edited.emit()

    # Inside

    def _load(self, entry_id: str | None) -> None:
        if entry_id is None:
            self.original = self.entry = None
            self._reading = ()
            self.opened.emit()
            self.finished.emit()
            return
        self.original = self.entry = self._journal.journal.entry(entry_id)
        self._reading = last_reading(self._journal.journal.attempts(entry_id))
        self._known = frozenset(self._journal.journal.known_tags())
        self.opened.emit()

    def _pages_now(self, saved: Entry) -> None:
        """The pages as saved, and how they are turned; what a person changed besides
        stays as it is."""
        pages = {"images": saved.images, "rotations": saved.rotations}
        self.original = replace(self.original, **pages)
        self.entry = replace(self.entry, **pages)
        self.pages_changed.emit()

    def _next_after(self, entry_id: str) -> None:
        index = self._order.index(entry_id) if entry_id in self._order else 0
        self._order = [i for i in self._order if i != entry_id]
        while self._order:
            candidate = self._order[min(index, len(self._order) - 1)]
            try:
                self._load(candidate)
                return
            except EntryNotFound:
                self._order.remove(candidate)
        self._load(None)

    def _draft_came(self, entry_id: str) -> None:
        """A draft the model made while drafts are reviewed joins them; with none left
        on the screen, it opens. The one under review may be such a draft again."""
        self.changed_elsewhere(entry_id)
        if not self._drafts or entry_id in self._order:
            return
        self._order.append(entry_id)
        if self.entry is None:
            self._load(entry_id)
        else:
            self.counted.emit()

    def _proposal_came(self, entry_id: str, entry: Entry) -> None:
        if self.entry is not None and entry_id == self.entry.id:
            self._reading = last_reading(self._journal.journal.attempts(entry_id))
            self.edited.emit()
            self.proposed.emit(entry)

    def _failed(self, entry_id: str, message: str) -> None:
        if self.entry is not None and entry_id == self.entry.id:
            self.edited.emit()
            self.redigitize_failed.emit(message)
