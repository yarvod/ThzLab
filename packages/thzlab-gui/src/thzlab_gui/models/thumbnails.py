"""Pictures of photos at the sizes the window shows them, made in the background.

The core makes them (EXIF turned, HEIC opened, cached in the journal's `.thzlab/thumbs`);
here they are read into QImages off the window's thread and kept while there is room:
the pictures used longest ago go first once they take more than `BUDGET` bytes (a page
to read is some 12 MB; kept for every entry looked at, they would fill the memory).
A picture let go is read again from the journal's cache when it is asked for.
"""

from __future__ import annotations

from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage

from thzlab_gui.models.journal import JournalModel
from thzlab_gui.models.workers import Outcome, Workers

THREADS = 2
# What a page is shown at to read it: the core's thumbnails are JPEGs of this long side
PAGE_SIZE = 2048
# Bytes of pictures kept: a dozen pages to read, and the small pictures of lists
BUDGET = 192 * 1024 * 1024


class Thumbnails(QObject):
    ready = Signal(object)  # (path, size) whose image is ready

    def __init__(
        self, journal: JournalModel, parent: QObject | None = None, budget: int = BUDGET
    ):
        super().__init__(parent)
        self._journal = journal
        self._budget = budget
        self._images: OrderedDict[tuple[Path, int], QImage] = OrderedDict()
        self._bytes = 0
        self._asked: set[tuple[Path, int]] = set()
        self._workers = Workers(THREADS, self)
        self._workers.done.connect(self._done)

    def image(self, photo: Path, size: int) -> QImage | None:
        """The picture when made; else None, and `ready` tells when it is."""
        key = (photo, size)
        if key in self._images:
            self._images.move_to_end(key)
            return self._images[key]
        if key not in self._asked:
            self._asked.add(key)
            journal = self._journal.journal
            self._workers.start(
                key, lambda: QImage(str(journal.thumbnail(photo, size)))
            )
        return None

    @property
    def kept(self) -> int:
        """Bytes of the pictures kept now."""
        return self._bytes

    @property
    def pending(self) -> int:
        return self._workers.pending

    def wait(self) -> None:
        self._workers.wait()

    def _done(self, outcome: Outcome) -> None:
        self._asked.discard(outcome.key)
        if outcome.failed or outcome.result.isNull():
            return
        self._keep(outcome.key, outcome.result)
        self.ready.emit(outcome.key)

    def _keep(self, key: tuple[Path, int], image: QImage) -> None:
        old = self._images.pop(key, None)
        if old is not None:
            self._bytes -= old.sizeInBytes()
        self._images[key] = image
        self._bytes += image.sizeInBytes()
        # The newest stays, however large: it was asked for to be shown now
        while self._bytes > self._budget and len(self._images) > 1:
            _, gone = self._images.popitem(last=False)
            self._bytes -= gone.sizeInBytes()
