"""Photos as a grid of pictures, in order: the inbox, and photos to add to an entry."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QListWidget,
    QListWidgetItem,
    QWidget,
)
from thzlab_core.domain.grouping import InboxItem

PICTURE = 140
ITEM = Qt.UserRole + 1


class PhotoGrid(QListWidget):
    """Photos chosen with Shift/Ctrl, put in another order by dragging when `movable`.
    Pictures come from `picture(path, size)`, which may answer later through
    `picture_ready`."""

    def __init__(
        self,
        picture: Callable[[Path, int], QImage | None],
        movable: bool = False,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._picture = picture
        self.setViewMode(QListWidget.IconMode)
        self.setIconSize(QSize(PICTURE, PICTURE))
        self.setGridSize(QSize(PICTURE + 16, PICTURE + 30))
        self.setResizeMode(QListWidget.Adjust)
        if movable:
            self.setMovement(QListWidget.Snap)
            self.setDragDropMode(QAbstractItemView.InternalMove)
        else:
            self.setMovement(QListWidget.Static)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setWrapping(True)
        self.setFrameShape(QListWidget.NoFrame)

    def show_photos(self, items: Sequence[InboxItem]) -> None:
        self.clear()
        for item in items:
            row = QListWidgetItem(f"{item.taken_at:%d.%m %H:%M}")
            row.setData(ITEM, item)
            row.setToolTip(f"{item.name}\n{item.taken_at:%Y-%m-%d %H:%M:%S}")
            self.addItem(row)
        self.picture_ready(None)

    def photos(self) -> list[InboxItem]:
        """The photos in the order shown."""
        return [self.item(i).data(ITEM) for i in range(self.count())]

    def selected(self) -> list[InboxItem]:
        rows = sorted(self.selectedItems(), key=self.row)
        return [row.data(ITEM) for row in rows]

    def picture_ready(self, _key) -> None:
        for i in range(self.count()):
            row = self.item(i)
            image = self._picture(row.data(ITEM).path, PICTURE * 2)
            if image is not None and row.icon().isNull():
                row.setIcon(QIcon(QPixmap.fromImage(image)))
