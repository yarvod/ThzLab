"""The list of entries the search finds, as cards; the one chosen opens beside it."""

from __future__ import annotations

from PySide6.QtCore import QItemSelectionModel, QModelIndex, Qt, Signal
from PySide6.QtGui import QImage, QKeySequence, QShortcut
from PySide6.QtWidgets import QLabel, QListView, QStackedLayout, QWidget
from thzlab_core.domain.entry import EntrySummary

from thzlab_gui.models.entries import EntryListModel
from thzlab_gui.models.journal import JournalModel
from thzlab_gui.models.search import SearchModel
from thzlab_gui.models.thumbnails import Thumbnails
from thzlab_gui.views.cards import CardDelegate
from thzlab_gui.widgets.image_viewer import upright

CARD_PICTURE = 128
EMPTY_JOURNAL = "Журнал пуст.\nБросьте фото страниц в окно или нажмите Ctrl+I."
NOTHING_FOUND = "Ничего не найдено"


class EntryList(QWidget):
    current_changed = Signal(object)  # entry id, or None
    activated = Signal(str)  # Enter or a double click
    delete_requested = Signal(str)

    def __init__(
        self,
        model: EntryListModel,
        journal: JournalModel,
        search: SearchModel,
        thumbnails: Thumbnails,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.model = model
        self._journal = journal
        self._search = search
        self._thumbnails = thumbnails
        self._current: str | None = None
        self.view = QListView()
        self.view.setProperty("cards", "true")
        self.view.setModel(model)
        self.view.setItemDelegate(CardDelegate(self._picture, self.view))
        self.view.setMouseTracking(True)
        self.view.setUniformItemSizes(False)
        self.view.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.view.setSelectionMode(QListView.SingleSelection)
        self.view.selectionModel().currentChanged.connect(self._moved)
        self.view.activated.connect(self._activated)
        self._empty = QLabel()
        self._empty.setProperty("role", "empty")
        self._empty.setAlignment(Qt.AlignCenter)
        self._empty.setWordWrap(True)
        self._stack = QStackedLayout(self)
        self._stack.addWidget(self.view)
        self._stack.addWidget(self._empty)
        delete = QShortcut(QKeySequence.Delete, self.view)
        delete.setContext(Qt.WidgetShortcut)
        delete.activated.connect(self._delete)
        thumbnails.ready.connect(lambda _key: self.view.viewport().update())
        model.refreshed.connect(self._refreshed)
        self._refreshed()

    @property
    def current(self) -> str | None:
        return self._current

    def select(self, entry_id: str | None) -> None:
        index = self.model.index_of(entry_id) if entry_id else QModelIndex()
        if not index.isValid():
            index = self.model.first_entry()
        self.view.selectionModel().setCurrentIndex(
            index, QItemSelectionModel.ClearAndSelect
        )
        if index.isValid():
            self.view.scrollTo(index)
        self._set_current(self.model.entry_at(index))

    def _picture(self, entry: EntrySummary) -> QImage | None:
        path = self._journal.journal.page_path(entry.id, entry.image)
        return upright(self._thumbnails.image(path, CARD_PICTURE), entry.rotation)

    def _refreshed(self) -> None:
        empty = self.model.rowCount() == 0
        if empty:
            self._empty.setText(
                NOTHING_FOUND if self._search.text.strip() else EMPTY_JOURNAL
            )
        self._stack.setCurrentWidget(self._empty if empty else self.view)
        # The entry shown stays when the list is found again, if it is still there
        self.select(self._current)

    def _moved(self, current: QModelIndex, _previous: QModelIndex) -> None:
        self._set_current(self.model.entry_at(current))

    def _set_current(self, entry: EntrySummary | None) -> None:
        entry_id = entry.id if entry else None
        if entry_id != self._current:
            self._current = entry_id
            self.current_changed.emit(entry_id)

    def _activated(self, index: QModelIndex) -> None:
        entry = self.model.entry_at(index)
        if entry is not None:
            self.activated.emit(entry.id)

    def _delete(self) -> None:
        if self._current:
            self.delete_requested.emit(self._current)
