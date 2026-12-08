"""Pictures of photos at the sizes the window shows them, made in the background.

The core makes them (EXIF turned, HEIC opened, cached in the journal's `.thzlab/thumbs`);
here they are read into QImages off the window's thread and kept while the window lives.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage

from thzlab_gui.models.journal import JournalModel
from thzlab_gui.models.workers import Outcome, Workers

THREADS = 2
# What a page is shown at to read it: the core's thumbnails are JPEGs of this long side
PAGE_SIZE = 2048


class Thumbnails(QObject):
    ready = Signal(object)  # (path, size) whose image is ready

    def __init__(self, journal: JournalModel, parent: QObject | None = None):
        super().__init__(parent)
        self._journal = journal
        self._images: dict[tuple[Path, int], QImage] = {}
        self._asked: set[tuple[Path, int]] = set()
        self._workers = Workers(THREADS, self)
        self._workers.done.connect(self._done)

    def image(self, photo: Path, size: int) -> QImage | None:
        """The picture when made; else None, and `ready` tells when it is."""
        key = (photo, size)
        if key in self._images:
            return self._images[key]
        if key not in self._asked:
            self._asked.add(key)
            journal = self._journal.journal
            self._workers.start(
                key, lambda: QImage(str(journal.thumbnail(photo, size)))
            )
        return None

    @property
    def pending(self) -> int:
        return self._workers.pending

    def wait(self) -> None:
        self._workers.wait()

    def _done(self, outcome: Outcome) -> None:
        self._asked.discard(outcome.key)
        if not outcome.failed and not outcome.result.isNull():
            self._images[outcome.key] = outcome.result
            self.ready.emit(outcome.key)
