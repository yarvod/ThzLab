"""The open journal for the window: whatever changes it — this window, the command line,
an editor, git — is told as signals, so every view follows.

Writes of the window go through here and tell what they changed. Changes made elsewhere
come by the folders' watcher (entries added or removed, photos in the inbox, the phone's
folder) and, for edits inside an entry, by `looked_at` when the window becomes active:
watching every entry.md would take a file handle each.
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
        self._watch()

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

    def import_watched(self) -> list[InboxItem]:
        added = self.journal.import_watched()
        if added:
            self.inbox_changed.emit()
        return added

    def looked_at(self) -> None:
        """The window became active: catch up with edits made meanwhile."""
        self.sync()
        self.import_watched()

    def touched(self, *entry_ids: str) -> None:
        """Entries a worker of this window wrote."""
        self.entries_changed.emit(Changes(changed=tuple(entry_ids)))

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

    def new_entry(self, title: str = "", body: str = "") -> Entry:
        entry = self.journal.new_entry(title, body)
        self.entries_changed.emit(Changes(added=(entry.id,)))
        return entry

    def save(self, entry: Entry) -> Entry:
        saved = self.journal.save(entry)
        self.entries_changed.emit(Changes(changed=(entry.id,)))
        return saved

    def accept(self, entry_id: str) -> Entry:
        accepted = self.journal.accept(entry_id)
        self.entries_changed.emit(Changes(changed=(entry_id,)))
        return accepted

    def delete(self, entry_id: str) -> None:
        self.journal.delete(entry_id)
        self.entries_changed.emit(Changes(removed=(entry_id,)))

    def update_info(self, info: JournalInfo) -> None:
        self.journal.update_info(info)
        self._watch()
        self.info_changed.emit()

    def save_search(self, name: str, query: str) -> None:
        self.journal.save_search(name, query)
        self.info_changed.emit()

    def remove_search(self, name: str) -> None:
        self.journal.remove_search(name)
        self.info_changed.emit()

    def close(self) -> None:
        self.journal.close()

    # Inside

    def _watch(self) -> None:
        folders = [self.root / ENTRIES, self.root / INBOX]
        if self.info.inbox_watch is not None:
            folders.append(self.info.inbox_watch)
        wanted = {str(f) for f in folders if f.is_dir()}
        watched = set(self._watcher.directories())
        if watched - wanted:
            self._watcher.removePaths(sorted(watched - wanted))
        if wanted - watched:
            self._watcher.addPaths(sorted(wanted - watched))

    def _folder_changed(self, path: str) -> None:
        folder = Path(path)
        if folder == self.root / ENTRIES:
            self.sync()
        elif folder == self.root / INBOX:
            self.inbox_changed.emit()
        else:
            self.import_watched()
