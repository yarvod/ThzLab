"""The tables of the entries the search finds: each apart or, with Merge, those with the
same columns as one; copy, CSV, JSON; a row's double click opens its entry."""

from __future__ import annotations

from PySide6.QtCore import QModelIndex, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSplitter,
    QStyledItemDelegate,
    QTableView,
    QVBoxLayout,
    QWidget,
)
from thzlab_core.domain.aggregate import TableGroup, to_csv, to_json, to_tsv

from thzlab_gui import colors, theme
from thzlab_gui.models.search import SearchModel
from thzlab_gui.models.tables import GroupGrid, TablesModel


class _DoubtCells(QStyledItemDelegate):
    """Cells the model was unsure of, in the doubts' colours."""

    def __init__(self, grid: GroupGrid, parent=None):
        super().__init__(parent)
        self._grid = grid

    def initStyleOption(self, option, index: QModelIndex) -> None:
        super().initStyleOption(option, index)
        if self._grid.doubtful(index):
            option.backgroundBrush = QBrush(QColor(colors.DOUBT_BACKGROUND))
            option.palette.setColor(
                option.palette.ColorRole.Text, QColor(colors.DOUBT_TEXT)
            )


class TablesView(QWidget):
    entry_requested = Signal(str)

    def __init__(
        self, model: TablesModel, search: SearchModel, parent: QWidget | None = None
    ):
        super().__init__(parent)
        self.model = model
        self._search = search
        title = QLabel("Таблицы")
        title.setProperty("role", "title")
        self._summary = QLabel()
        self._summary.setProperty("role", "muted")
        self.merge = QCheckBox("Склеить с одинаковыми столбцами")
        self.merge.setChecked(model.merged)
        self.merge.toggled.connect(model.set_merged)
        copy = QPushButton(theme.icon("content-copy"), "Копировать")
        copy.clicked.connect(self.copy)
        csv_button = QPushButton("CSV…")
        csv_button.clicked.connect(lambda: self._export("CSV (*.csv)", ".csv", to_csv))
        json_button = QPushButton("JSON…")
        json_button.clicked.connect(
            lambda: self._export("JSON (*.json)", ".json", to_json)
        )
        self._buttons = (copy, csv_button, json_button)
        bar = QHBoxLayout()
        bar.setContentsMargins(16, 12, 16, 4)
        bar.addWidget(title)
        bar.addSpacing(12)
        bar.addWidget(self._summary, 1)
        bar.addWidget(self.merge)
        for button in self._buttons:
            bar.addWidget(button)

        self.list = QListWidget()
        self.list.setProperty("roomy", "true")
        self.list.currentRowChanged.connect(self._chosen)
        self.grid = GroupGrid(self)
        self.table = QTableView()
        self.table.setModel(self.grid)
        self.table.setItemDelegate(_DoubtCells(self.grid, self.table))
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.doubleClicked.connect(self._open_row)
        self._empty = QLabel(
            "В найденных записях нет таблиц.\nПоиск сверху выбирает записи: #iv, from:2026-11…"
        )
        self._empty.setProperty("role", "empty")
        self._empty.setAlignment(Qt.AlignCenter)
        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self.list)
        splitter.addWidget(self.table)
        splitter.setSizes([300, 800])
        self._splitter = splitter
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(bar)
        layout.addWidget(splitter, 1)
        layout.addWidget(self._empty, 1)
        model.changed.connect(self.refresh)
        self.refresh()

    @property
    def group(self) -> TableGroup | None:
        return self.grid.group

    def refresh(self) -> None:
        groups = self.model.groups
        current = self.list.currentRow()
        self.list.blockSignals(True)
        self.list.clear()
        for group in groups:
            entries = len({ref.entry_id for ref in group.sources})
            rows = sum(len(ref.table.rows) for ref in group.sources)
            columns = ", ".join(group.header()[2:])
            item = QListWidgetItem(
                f"{group.title or 'Без названия'}\n{columns}\n"
                f"записей: {entries} · строк: {rows}"
            )
            self.list.addItem(item)
        self.list.blockSignals(False)
        self._summary.setText(
            f"{len(self.model.refs)} табл. в найденных записях"
            + (f" · поиск: {self._search.text}" if self._search.text.strip() else "")
        )
        found = bool(groups)
        self._splitter.setVisible(found)
        self._empty.setVisible(not found)
        for button in self._buttons:
            button.setEnabled(found)
        self.list.setCurrentRow(min(max(current, 0), len(groups) - 1) if found else -1)
        self._chosen(self.list.currentRow())

    def copy(self) -> None:
        if self.group is not None:
            QGuiApplication.clipboard().setText(to_tsv(self.group))

    def _chosen(self, row: int) -> None:
        groups = self.model.groups
        self.grid.show(groups[row] if 0 <= row < len(groups) else None)

    def _export(self, kind: str, suffix: str, write) -> None:
        if self.group is None:
            return
        name = (self.group.title or "table").replace("/", "-") + suffix
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить таблицу", name, kind)
        if path:
            with open(path, "w", encoding="utf-8", newline="") as file:
                file.write(write(self.group))

    def _open_row(self, index: QModelIndex) -> None:
        self.entry_requested.emit(self.grid.source(index.row()).entry_id)
