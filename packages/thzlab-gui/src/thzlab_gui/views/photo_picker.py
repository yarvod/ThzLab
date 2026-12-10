"""Photos to add to an entry: from the inbox, where photos taken out of entries wait,
or from disk."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from thzlab_core.domain.grouping import InboxItem

from thzlab_gui import theme
from thzlab_gui.models.thumbnails import Thumbnails
from thzlab_gui.widgets.drops import PHOTOS
from thzlab_gui.widgets.photo_grid import PhotoGrid

HOW = (
    "Фото инбокса — и те, что убраны из записей. Выберите одно или несколько (Shift, "
    "Ctrl); фото с диска — «С диска…»."
)


class PhotoPicker(QDialog):
    """The inbox's photos to choose from; `paths` the photos chosen, from it or from
    disk."""

    def __init__(
        self,
        items: Sequence[InboxItem],
        thumbnails: Thumbnails,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Добавить фото в запись")
        self.resize(720, 480)
        self.paths: list[Path] = []
        how = QLabel(HOW)
        how.setWordWrap(True)
        how.setProperty("role", "muted")
        self.photos = PhotoGrid(thumbnails.image)
        self.photos.show_photos(items)
        thumbnails.ready.connect(self.photos.picture_ready)
        buttons = QDialogButtonBox()
        buttons.addButton("Отмена", QDialogButtonBox.RejectRole)
        self.add = QPushButton(theme.icon("image-plus-outline"), "Добавить")
        self.add.setProperty("accent", "true")
        self.add.setEnabled(False)
        buttons.addButton(self.add, QDialogButtonBox.AcceptRole)
        disk = buttons.addButton("С диска…", QDialogButtonBox.ActionRole)
        disk.clicked.connect(self._from_disk)
        buttons.accepted.connect(self._chosen)
        buttons.rejected.connect(self.reject)
        self.photos.itemSelectionChanged.connect(
            lambda: self.add.setEnabled(bool(self.photos.selectedItems()))
        )
        self.photos.itemDoubleClicked.connect(lambda _row: self._chosen())
        layout = QVBoxLayout(self)
        layout.addWidget(how)
        layout.addWidget(self.photos, 1)
        layout.addWidget(buttons)

    def _chosen(self) -> None:
        self.paths = [item.path for item in self.photos.selected()]
        if self.paths:
            self.accept()

    def _from_disk(self) -> None:
        self.paths = from_disk(self)
        if self.paths:
            self.accept()


def from_disk(parent: QWidget) -> list[Path]:
    files, _ = QFileDialog.getOpenFileNames(parent, "Добавить фото", "", PHOTOS)
    return [Path(f) for f in files]


def choose_pages(
    parent: QWidget, items: Sequence[InboxItem], thumbnails: Thumbnails
) -> list[Path]:
    """Photos to be an entry's pages: of the inbox, when it has any, or from disk."""
    if not items:
        return from_disk(parent)
    picker = PhotoPicker(items, thumbnails, parent)
    return picker.paths if picker.exec() == QDialog.Accepted else []
