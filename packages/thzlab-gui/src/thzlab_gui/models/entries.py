"""The list of entries a search finds: days with their entries when it has no words, the
best matches with the piece of text where they matched when it has."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from PySide6.QtCore import QAbstractListModel, QDate, QModelIndex, QObject, Qt, Signal
from thzlab_core.domain.entry import EntrySummary
from thzlab_core.domain.query import Hit

from thzlab_gui.models.journal import JournalModel
from thzlab_gui.models.search import SearchModel

MONTHS = (
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)
ROW = Qt.UserRole + 1


@dataclass(frozen=True)
class DayRow:
    """A day's heading above its entries."""

    label: str


@dataclass(frozen=True)
class EntryRow:
    entry: EntrySummary
    snippet: str
    marks: tuple[tuple[int, int], ...]


def day_label(day: date, today: date) -> str:
    if day == today:
        return "Сегодня"
    if (today - day).days == 1:
        return "Вчера"
    year = "" if day.year == today.year else f" {day.year}"
    return f"{day.day} {MONTHS[day.month - 1]}{year}"


def short_date(day: date) -> str:
    return f"{day.day} {MONTHS[day.month - 1][:3]} {day.year}"


def long_date(day: date) -> str:
    """A date in full, the month by name: a day and a month read swapped show."""
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


class EntryListModel(QAbstractListModel):
    refreshed = Signal()

    def __init__(
        self, journal: JournalModel, search: SearchModel, parent: QObject | None = None
    ):
        super().__init__(parent)
        self._journal = journal
        self._search = search
        self._rows: list[DayRow | EntryRow] = []
        self.total = 0
        search.changed.connect(self.refresh)
        journal.entries_changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        query = self._search.query()
        hits = self._journal.journal.search(query)
        self.beginResetModel()
        self._rows = self._grouped(hits) if not query.has_text else self._ranked(hits)
        self.total = len(hits)
        self.endResetModel()
        self.refreshed.emit()

    # The model's rows

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        if role == ROW:
            return row
        if role == Qt.DisplayRole:
            return row.label if isinstance(row, DayRow) else row.entry.title
        return None

    def flags(self, index: QModelIndex) -> Qt.ItemFlags:
        # A day's heading is neither selected nor stepped on by the arrow keys
        if isinstance(self._rows[index.row()], DayRow):
            return Qt.ItemNeverHasChildren
        return Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemNeverHasChildren

    def row_at(self, index: QModelIndex) -> DayRow | EntryRow:
        return self._rows[index.row()]

    def entry_at(self, index: QModelIndex) -> EntrySummary | None:
        row = self._rows[index.row()] if index.isValid() else None
        return row.entry if isinstance(row, EntryRow) else None

    def index_of(self, entry_id: str) -> QModelIndex:
        for i, row in enumerate(self._rows):
            if isinstance(row, EntryRow) and row.entry.id == entry_id:
                return self.index(i)
        return QModelIndex()

    def first_entry(self) -> QModelIndex:
        for i, row in enumerate(self._rows):
            if isinstance(row, EntryRow):
                return self.index(i)
        return QModelIndex()

    def entry_ids(self) -> list[str]:
        return [r.entry.id for r in self._rows if isinstance(r, EntryRow)]

    # Inside

    @staticmethod
    def _ranked(hits: list[Hit]) -> list[DayRow | EntryRow]:
        return [EntryRow(hit.entry, hit.snippet, hit.marks) for hit in hits]

    @staticmethod
    def _grouped(hits: list[Hit]) -> list[DayRow | EntryRow]:
        today = QDate.currentDate().toPython()
        rows: list[DayRow | EntryRow] = []
        current = None
        for hit in hits:
            day = hit.entry.day
            if day != current:
                rows.append(DayRow(day_label(day, today)))
                current = day
            rows.append(EntryRow(hit.entry, "", ()))
        return rows
