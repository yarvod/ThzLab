"""The open journal for the window: whatever changes it — this window, the command line,
an editor, git — is told as signals, so every view follows.

Writes of the window go through here and tell what they changed. Changes made elsewhere
come by the folders' watcher (entries added or removed, photos in the inbox) and, for
edits inside an entry, by `looked_at` when the window becomes active: watching every
entry.md would take a file handle each.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, Signal
from thzlab_core.adapters.files import ENTRIES, INBOX
from thzlab_core.application.journal import Changes, Journal
from thzlab_core.domain.entry import Entry
from thzlab_core.domain.grouping import InboxItem
from thzlab_core.domain.info import JournalInfo


class JournalModel(QObject):
    entries_changed = Signal(object)  # Changes
    inbox_changed = Signal()
    info_changed = Signal()

    def __init__(self, journal: Journal, parent: QObject | None = None):
        super().__init__(parent)
        self.journal = journal
        self.broken: tuple = ()
        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(self._folder_changed)
        folders = [self.root / ENTRIES, self.root / INBOX]
        self._watcher.addPaths([str(f) for f in folders if f.is_dir()])

    @property
    def root(self) -> Path:
        return self.journal.root

    @property
    def info(self) -> JournalInfo:
        return self.journal.info

    # What changed elsewhere

    def sync(self) -> Changes:
        changes = self.journal.sync()
        if changes:
            self.broken = changes.broken
            self.entries_changed.emit(changes)
        return changes

    def looked_at(self) -> None:
        """The window became active: catch up with edits made meanwhile."""
        self.sync()

    def touched(self, *entry_ids: str) -> None:
        """Entries a worker of this window wrote."""
        self.entries_changed.emit(Changes(changed=tuple(entry_ids)))

    def written_elsewhere(self, *entry_ids: str) -> None:
        """Entries another process says it wrote (the Telegram bot). It keeps the index
        up to date itself, the index being one file for all, so `sync` may find nothing
        new: the views look at these entries again either way."""
        self.sync()
        self.touched(*entry_ids)

    def digitized(self, entry_id: str, read: Sequence[str]) -> None:
        """An entry a worker of this window read, and the entries it came to: itself, or
        the entry of its day it joined (then it is gone); entries made of its photos,
        or those of their days they joined."""
        gone = () if entry_id in read else (entry_id,)
        self.entries_changed.emit(Changes(changed=tuple(read), removed=gone))

    # Writes of the window

    def import_photos(self, paths: Iterable[Path]) -> list[InboxItem]:
        added = self.journal.add_to_inbox(paths)
        if added:
            self.inbox_changed.emit()
        return added

    def discard(self, items: Sequence[InboxItem]) -> None:
        self.journal.discard(items)
        self.inbox_changed.emit()

    def create_entry(self, items: Sequence[InboxItem], title: str = "") -> Entry:
        entry = self.journal.create_entry(items, title)
        self.inbox_changed.emit()
        self.entries_changed.emit(Changes(added=(entry.id,)))
        return entry

    def add_pages(self, entry_id: str, paths: Iterable[Path]) -> int:
        """Photos as the entry's last pages, in the order taken: of the inbox, from
        disk, another entry's; those the entry has are skipped. How many were added."""
        _, added = self.journal.add_pages(entry_id, paths)
        if added:
            self.entries_changed.emit(Changes(changed=(entry_id,)))
            self.inbox_changed.emit()  # a photo of the inbox moves in
        return len(added)

    def remove_page(self, entry_id: str, index: int) -> bool:
        """The entry's page at `index` out of it: whether the photo went back to the
        inbox (else another entry has it)."""
        image = self.journal.entry(entry_id).images[index]
        _, back = self.journal.remove_page(entry_id, image)
        self.entries_changed.emit(Changes(changed=(entry_id,)))
        if back is not None:
            self.inbox_changed.emit()
        return back is not None

    def order_pages(self, entry_id: str, images: Sequence[str]) -> Entry:
        ordered = self.journal.order_pages(entry_id, images)
        self.entries_changed.emit(Changes(changed=(entry_id,)))
        return ordered

    def rotate_page(self, entry_id: str, index: int, degrees: int) -> Entry:
        """The entry's page at `index` turned to `degrees` clockwise."""
        image = self.journal.entry(entry_id).images[index]
        turned = self.journal.rotate_page(entry_id, image, degrees)
        self.entries_changed.emit(Changes(changed=(entry_id,)))
        return turned

    def move_page(self, entry_id: str, index: int, to: int) -> Entry:
        """The entry's page at `index` moved to `to`, the others kept in order."""
        images = list(self.journal.entry(entry_id).images)
        images.insert(to, images.pop(index))
        return self.order_pages(entry_id, images)

    def add_photos(self, entry_id: str, paths: Iterable[Path]) -> int:
        """Photos of the set-up (no pages) as the entry's last photos; those it has are
        skipped. How many were added."""
        _, added = self.journal.add_photos(entry_id, paths)
        if added:
            self.entries_changed.emit(Changes(changed=(entry_id,)))
            self.inbox_changed.emit()  # a photo of the inbox moves in
        return len(added)

    def remove_photo(self, entry_id: str, index: int) -> Entry:
        """The entry's photo at `index` into the journal's trash."""
        image = self.journal.entry(entry_id).photos[index]
        return self._changed(self.journal.remove_photo(entry_id, image))

    def move_photo(self, entry_id: str, index: int, to: int) -> Entry:
        photos = list(self.journal.entry(entry_id).photos)
        photos.insert(to, photos.pop(index))
        return self._changed(self.journal.order_photos(entry_id, photos))

    def rotate_photo(self, entry_id: str, index: int, degrees: int) -> Entry:
        image = self.journal.entry(entry_id).photos[index]
        return self._changed(self.journal.rotate_page(entry_id, image, degrees))

    def page_to_photo(self, entry_id: str, index: int) -> Entry:
        """The entry's page at `index` is a photo of the set-up."""
        image = self.journal.entry(entry_id).images[index]
        return self._changed(self.journal.page_to_photo(entry_id, image))

    def photo_to_page(self, entry_id: str, index: int) -> Entry:
        """The entry's photo at `index` is a page of the journal."""
        image = self.journal.entry(entry_id).photos[index]
        return self._changed(self.journal.photo_to_page(entry_id, image))

    def _changed(self, entry: Entry) -> Entry:
        self.entries_changed.emit(Changes(changed=(entry.id,)))
        return entry

    def join(self, entry_id: str, into: str) -> Entry:
        joined = self.journal.join(entry_id, into)
        self.entries_changed.emit(Changes(changed=(into,), removed=(entry_id,)))
        return joined

    def new_entry(self, title: str = "", body: str = "") -> Entry:
        entry = self.journal.new_entry(title, body)
        self.entries_changed.emit(Changes(added=(entry.id,)))
        return entry

    def save(self, entry: Entry) -> Entry:
        saved = self.journal.save(entry)
        self.entries_changed.emit(Changes(changed=(entry.id,)))
        return saved

    def delete(self, entry_id: str) -> None:
        self.journal.delete(entry_id)
        self.entries_changed.emit(Changes(removed=(entry_id,)))

    def update_info(self, info: JournalInfo) -> None:
        self.journal.update_info(info)
        self.info_changed.emit()

    def add_tag(self, name: str) -> str:
        tag = self.journal.add_tag(name)
        self.info_changed.emit()
        return tag

    def rename_tag(self, old: str, new: str) -> None:
        changed = self.journal.rename_tag(old, new)
        self.info_changed.emit()
        if changed:
            self.entries_changed.emit(Changes(changed=changed))

    def delete_tag(self, name: str) -> None:
        changed = self.journal.delete_tag(name)
        self.info_changed.emit()
        if changed:
            self.entries_changed.emit(Changes(changed=changed))

    def attach(self, entry_id: str, paths: Iterable[Path]) -> Entry:
        entry = self.journal.attach(entry_id, paths)
        self.entries_changed.emit(Changes(changed=(entry_id,)))
        return entry

    def detach(self, entry_id: str, text: str) -> Entry:
        entry = self.journal.detach(entry_id, text)
        self.entries_changed.emit(Changes(changed=(entry_id,)))
        return entry

    def save_search(self, name: str, query: str) -> None:
        self.journal.save_search(name, query)
        self.info_changed.emit()

    def remove_search(self, name: str) -> None:
        self.journal.remove_search(name)
        self.info_changed.emit()

    def close(self) -> None:
        self.journal.close()

    # Inside

    def _folder_changed(self, path: str) -> None:
        folder = Path(path)
        if folder == self.root / ENTRIES:
            self.sync()
        elif folder == self.root / INBOX:
            self.inbox_changed.emit()
