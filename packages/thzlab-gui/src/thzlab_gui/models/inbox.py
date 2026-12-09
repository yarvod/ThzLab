"""Photos in the inbox, in the order taken, and what becomes of them: sent to the model
together, which makes as many entries of them as it finds; or the trash."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from thzlab_core.domain.grouping import InboxItem

from thzlab_gui.models.digitizing import DigitizeQueue
from thzlab_gui.models.journal import JournalModel


class InboxModel(QObject):
    changed = Signal()

    def __init__(
        self,
        journal: JournalModel,
        queue: DigitizeQueue,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self._journal = journal
        self._queue = queue
        self.items: list[InboxItem] = []
        journal.inbox_changed.connect(self.refresh)
        self.refresh()

    @property
    def count(self) -> int:
        return len(self.items)

    def refresh(self) -> None:
        self.items = self._journal.journal.inbox()
        self.changed.emit()

    def import_paths(self, paths: Iterable[Path]) -> int:
        """Copy photos (and folders of them) in; how many were new."""
        return len(self._journal.import_photos(paths))

    def digitize(self, items: Sequence[InboxItem]) -> str:
        """The photos to the model together, in this order: it makes as many entries of
        them as it finds, each with its own photos. The id of the entry they wait in."""
        entry = self._journal.create_entry(items)
        self._queue.digitize(entry.id)
        return entry.id

    def discard(self, items: Sequence[InboxItem]) -> None:
        self._journal.discard(items)
