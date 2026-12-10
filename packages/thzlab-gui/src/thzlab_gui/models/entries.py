"""The list of entries a search finds: days with their entries when it has no words, the
best matches with the piece of text where they matched when it has.

It is read a page at a time as the view scrolls down to its end (`fetchMore`): a journal
of years has thousands of entries, and a search is typed a letter at a time."""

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
PAGE = 100  # entries read at a time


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
        self._query = search.query()
        self._read = 0  # entries read of those the search finds
        self.total = 0  # entries the search finds
        search.changed.connect(self.refresh)
        journal.entries_changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        self.beginResetModel()
        self._query = self._search.query()
        self.total = self._journal.journal.count(self._query)
        self._rows, self._read = [], 0
        self._rows += self._rows_of(self._next_page())
        self.endResetModel()
        self.refreshed.emit()

    # The model's rows

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def canFetchMore(self, parent: QModelIndex = QModelIndex()) -> bool:
        return not parent.isValid() and self._read < self.total

    def fetchMore(self, parent: QModelIndex = QModelIndex()) -> None:
        if not self.canFetchMore(parent):
            return
        rows = self._rows_of(self._next_page())
        if not rows:  # fewer entries than counted: one was removed meanwhile
            self.total = self._read
            return
        self.beginInsertRows(
            QModelIndex(), len(self._rows), len(self._rows) + len(rows) - 1
        )
        self._rows += rows
        self.endInsertRows()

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
        """Where the entry is in the list; pages are read on until it is found."""
        start = 0
        while True:
            for i in range(start, len(self._rows)):
                row = self._rows[i]
                if isinstance(row, EntryRow) and row.entry.id == entry_id:
                    return self.index(i)
            if not self.canFetchMore():
                return QModelIndex()
            start = len(self._rows)
            self.fetchMore()

    def first_entry(self) -> QModelIndex:
        for i, row in enumerate(self._rows):
            if isinstance(row, EntryRow):
                return self.index(i)
        return QModelIndex()

    def entry_ids(self) -> list[str]:
        """The entries read so far, in the list's order."""
        return [r.entry.id for r in self._rows if isinstance(r, EntryRow)]

    # Inside

    def _next_page(self) -> list[Hit]:
        hits = self._journal.journal.search(self._query, PAGE, self._read)
        self._read += len(hits)
        return hits

    def _rows_of(self, hits: list[Hit]) -> list[DayRow | EntryRow]:
        """Rows of entries read after those listed: by day with headings when the
        search has no words (a day's heading only where its first entry is), else by
        relevance with the text where they matched."""
        if self._query.has_text:
            return [EntryRow(hit.entry, hit.snippet, hit.marks) for hit in hits]
        today = QDate.currentDate().toPython()
        last = next(
            (r.entry.day for r in reversed(self._rows) if isinstance(r, EntryRow)), None
        )
        rows: list[DayRow | EntryRow] = []
        for hit in hits:
            day = hit.entry.day
            if day != last:
                rows.append(DayRow(day_label(day, today)))
                last = day
            rows.append(EntryRow(hit.entry, "", ()))
        return rows
