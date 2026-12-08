"""Photos in the inbox, grouped as the entries they likely are, and what becomes of them:
an entry read by the model, or the trash."""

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
        self.groups: list[tuple[InboxItem, ...]] = []
        journal.inbox_changed.connect(self.refresh)
        self.refresh()

    @property
    def count(self) -> int:
        return sum(len(group) for group in self.groups)

    def refresh(self) -> None:
        self.groups = self._journal.journal.suggest_groups()
        self.changed.emit()

    def import_paths(self, paths: Iterable[Path]) -> int:
        """Copy photos (and folders of them) in; how many were new."""
        return len(self._journal.import_photos(paths))

    def digitize(self, items: Sequence[InboxItem], together: bool) -> list[str]:
        """The photos as one entry (their order its pages), or an entry each; every new
        entry goes to the model. The ids of the entries made."""
        batches = [tuple(items)] if together else [(item,) for item in items]
        made = []
        for batch in batches:
            entry = self._journal.create_entry(batch)
            self._queue.digitize(entry.id)
            made.append(entry.id)
        return made

    def discard(self, items: Sequence[InboxItem]) -> None:
        self._journal.discard(items)
