"""The tables of the entries a search finds: each apart, or those with the same columns
put together into one, ready to copy or to write as CSV or JSON."""

from __future__ import annotations

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, Qt, Signal
from thzlab_core.domain.aggregate import TableGroup, group_tables, single
from thzlab_core.domain.query import TableRef

from thzlab_gui.models.journal import JournalModel
from thzlab_gui.models.search import SearchModel

NUMBER_FORMAT = "{:g}"
ENTRY = 0  # the column of the entry a row came from: its id, shown by its title


class TablesModel(QObject):
    changed = Signal()

    def __init__(
        self, journal: JournalModel, search: SearchModel, parent: QObject | None = None
    ):
        super().__init__(parent)
        self._journal = journal
        self._search = search
        self._merged = True
        self.refs: list[TableRef] = []
        self.groups: list[TableGroup] = []
        search.changed.connect(self.refresh)
        journal.entries_changed.connect(self.refresh)
        self.refresh()

    @property
    def merged(self) -> bool:
        return self._merged

    def set_merged(self, merged: bool) -> None:
        if merged != self._merged:
            self._merged = merged
            self.refresh()

    def refresh(self) -> None:
        self.refs = self._journal.journal.tables(self._search.query())
        self.groups = (
            group_tables(self.refs) if self._merged else [single(r) for r in self.refs]
        )
        self.changed.emit()


class GroupGrid(QAbstractTableModel):
    """One group of tables as a grid: entry, date, then its columns; a doubt's cell is
    told by `doubtful`."""

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.group: TableGroup | None = None
        self._rows: tuple = ()
        self._header: tuple[str, ...] = ()
        self._sources: tuple[TableRef, ...] = ()
        self._doubts: set[tuple[int, int]] = set()

    def show(self, group: TableGroup | None) -> None:
        self.beginResetModel()
        self.group = group
        self._rows = group.rows() if group else ()
        self._header = group.header() if group else ()
        self._sources = group.sources_of_rows() if group else ()
        self._doubts = self._doubtful(group) if group else set()
        self.endResetModel()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._header)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return self._header[section]
        if role == Qt.DisplayRole and orientation == Qt.Vertical:
            return section + 1
        return None

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        value = self._rows[index.row()][index.column()]
        if index.column() == ENTRY and role in (Qt.DisplayRole, Qt.ToolTipRole):
            title = self._sources[index.row()].entry_title
            return (title or value) if role == Qt.DisplayRole else value
        if role == Qt.DisplayRole:
            if value is None:
                return ""
            return NUMBER_FORMAT.format(value) if isinstance(value, float) else value
        if role == Qt.TextAlignmentRole and isinstance(value, float):
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role == Qt.ToolTipRole and (index.row(), index.column()) in self._doubts:
            return "Модель не уверена в этом значении"
        return None

    def doubtful(self, index: QModelIndex) -> bool:
        return (index.row(), index.column()) in self._doubts

    def source(self, row: int) -> TableRef:
        return self._sources[row]

    @staticmethod
    def _doubtful(group: TableGroup) -> set[tuple[int, int]]:
        found = set()
        offset = 0
        lead = len(group.header()) - len(group.columns)
        for ref in group.sources:
            for row, column in ref.table.doubtful():
                found.add((offset + row, lead + column))
            offset += len(ref.table.rows)
        return found
