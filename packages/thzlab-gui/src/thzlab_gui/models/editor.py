"""The editor: one entry beside its photos, what a person changes in it, and saving it.
What the model read is in the journal already; a person corrects it here when they
like."""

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
from thzlab_core.domain.entry import Entry, EntrySummary
from thzlab_core.domain.grouping import InboxItem

from thzlab_gui.models.digitizing import DigitizeQueue
from thzlab_gui.models.journal import JournalModel


class EditorModel(QObject):
    opened = Signal()  # another entry (or none) is being edited
    edited = Signal()  # what a person changed, or that it was saved
    proposed = Signal(object)  # an Entry the model would make of the pages now
    redigitize_failed = Signal(str)
    closed = Signal()  # the entry went to the trash: nothing is edited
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
        self.original: Entry | None = None
        self.entry: Entry | None = None
        # The model's last reading of its pages: one question, or the parts of one
        self._reading: tuple[Attempt, ...] = ()
        self._known: frozenset[str] = frozenset()  # the tags the journal knows
        queue.proposed.connect(self._proposal_came)
        queue.failed.connect(self._failed)
        queue.digitized.connect(self.changed_elsewhere)

    # What is edited

    @property
    def dirty(self) -> bool:
        return self.entry is not None and self.entry != self.original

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
        """The entry's tags the journal does not know yet: a person typed them. They
        join the journal's when the entry is saved."""
        if self.entry is None:
            return ()
        return tuple(tag for tag in self.entry.tags if tag not in self._known)

    @property
    def may_join(self) -> bool:
        """A photographed entry that begins before its first page (no date, or the
        model found so): it goes on from another entry."""
        entry = self.entry
        return (
            entry is not None
            and bool(entry.images)
            and (entry.date is None or self.notes().begins_before)
        )

    def join_candidates(self) -> list[EntrySummary]:
        """Entries the one edited may go on from, the likeliest first."""
        if self.entry is None:
            return []
        return self._journal.journal.preceding(self.entry.id)

    # Opening

    def open_entry(self, entry_id: str) -> None:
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
        if self.entry is None:
            return
        self.original = self.entry = self._journal.save(self.entry)
        self._known = frozenset(self._journal.journal.known_tags())
        self.edited.emit()

    def trash(self) -> None:
        if self.entry is None:
            return
        self._journal.delete(self.entry.id)
        self._load(None)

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

    def page_to_photo(self, index: int) -> None:
        """The page at `index` is a photo of the set-up: one of the entry's photos now,
        kept at once (the text stays until the pages left are read again)."""
        if self.entry is not None:
            self._pages_now(self._journal.page_to_photo(self.entry.id, index))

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
        """The entry edited goes on from `into`: its photos and text join it (what a
        person changed is saved first), and `into` opens in its place and is read again
        over all its pages."""
        if self.entry is None:
            return
        current = self.entry.id
        self.save()
        self._journal.join(current, into)
        self._load(into)
        self.redigitize()

    def changed_elsewhere(self, entry_id: str) -> None:
        """An entry written apart from the editor (a reading joined pages of its day to
        it, here or in the bot): the one edited is taken as saved, whole when a person
        changed nothing, else its pages, so that saving it keeps them (the text saved
        meanwhile stays in its history)."""
        if self.entry is None or entry_id != self.entry.id:
            return
        try:
            saved = self._journal.journal.entry(entry_id)
        except EntryNotFound:
            return  # it went into another entry; what is edited stays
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
            self.closed.emit()
            return
        self.original = self.entry = self._journal.journal.entry(entry_id)
        self._reading = last_reading(self._journal.journal.attempts(entry_id))
        self._known = frozenset(self._journal.journal.known_tags())
        self.opened.emit()

    def _pages_now(self, saved: Entry) -> None:
        """The pages and photos as saved, and how they are turned; what a person changed
        besides stays as it is."""
        pages = {
            "images": saved.images,
            "photos": saved.photos,
            "rotations": saved.rotations,
        }
        self.original = replace(self.original, **pages)
        self.entry = replace(self.entry, **pages)
        self.pages_changed.emit()

    def _proposal_came(self, entry_id: str, entry: Entry) -> None:
        if self.entry is not None and entry_id == self.entry.id:
            self._reading = last_reading(self._journal.journal.attempts(entry_id))
            self.edited.emit()
            self.proposed.emit(entry)

    def _failed(self, entry_id: str, message: str) -> None:
        if self.entry is not None and entry_id == self.entry.id:
            self.edited.emit()
            self.redigitize_failed.emit(message)
