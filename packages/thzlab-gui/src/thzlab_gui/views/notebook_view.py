"""A paper notebook's map: its pages 1…N as a grid, the digitized ones lit; a gap shows a
page not photographed yet, a click opens the entry of a page."""

from __future__ import annotations

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget
from thzlab_core.domain.info import NotebookPages

from thzlab_gui import colors
from thzlab_gui.models.journal import JournalModel
from thzlab_gui.models.navigation import NavigationModel

CELL = 34
GAP = 4


class PageGrid(QWidget):
    page_clicked = Signal(int)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.pages: NotebookPages | None = None
        self.setMinimumHeight(CELL * 3)

    def show_pages(self, pages: NotebookPages | None) -> None:
        self.pages = pages
        self.setMinimumHeight(self.heightForWidth(max(self.width(), 400)))
        self.update()

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        count = self.pages.pages if self.pages else 0
        per_row = max(1, width // (CELL + GAP))
        return ((count + per_row - 1) // per_row) * (CELL + GAP) + GAP

    def cell(self, page: int) -> QRect:
        per_row = max(1, self.width() // (CELL + GAP))
        row, column = divmod(page - 1, per_row)
        return QRect(column * (CELL + GAP), row * (CELL + GAP), CELL, CELL)

    def paintEvent(self, event) -> None:
        if self.pages is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        for page in range(1, self.pages.pages + 1):
            rect = self.cell(page)
            covered = page in self.pages.entries
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(colors.TEAL if covered else colors.ALTERNATE))
            painter.drawRoundedRect(rect, 4, 4)
            painter.setPen(QColor(colors.ON_ACCENT if covered else colors.MUTED))
            painter.drawText(rect, Qt.AlignCenter, str(page))

    def mouseReleaseEvent(self, event) -> None:
        if self.pages is None:
            return
        for page in self.pages.entries:
            if self.cell(page).contains(event.position().toPoint()):
                self.page_clicked.emit(page)
                return


class NotebookView(QWidget):
    entry_requested = Signal(str)
    notebook_changed = Signal(str)

    def __init__(
        self,
        journal: JournalModel,
        navigation: NavigationModel,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._journal = journal
        self._navigation = navigation
        title = QLabel("Тетрадь")
        title.setProperty("role", "title")
        self.choice = QComboBox()
        self.choice.setMinimumWidth(200)
        self.choice.currentTextChanged.connect(self._show)
        self._summary = QLabel()
        self._summary.setProperty("role", "muted")
        bar = QHBoxLayout()
        bar.setContentsMargins(16, 12, 16, 4)
        bar.addWidget(title)
        bar.addSpacing(10)
        bar.addWidget(self.choice)
        bar.addSpacing(12)
        bar.addWidget(self._summary, 1)
        self.grid = PageGrid()
        self.grid.page_clicked.connect(self._page_clicked)
        self._empty = QLabel(
            "Тетрадей нет.\nДобавьте их в настройках журнала: имя и число страниц."
        )
        self._empty.setProperty("role", "empty")
        self._empty.setAlignment(Qt.AlignCenter)
        body = QVBoxLayout()
        body.setContentsMargins(16, 8, 16, 16)
        body.addWidget(self.grid)
        body.addStretch(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(bar)
        layout.addLayout(body, 1)
        layout.addWidget(self._empty, 1)
        navigation.changed.connect(self.refresh)
        self.refresh()

    @property
    def notebook(self) -> str:
        return self.choice.currentText()

    def show_notebook(self, name: str) -> None:
        self.choice.setCurrentText(name)
        self._show(name)

    def refresh(self) -> None:
        names = [n.name for n in self._navigation.notebooks]
        current = self.choice.currentText()
        self.choice.blockSignals(True)
        self.choice.clear()
        self.choice.addItems(names)
        self.choice.setCurrentText(
            current if current in names else (names[0] if names else "")
        )
        self.choice.blockSignals(False)
        self._empty.setVisible(not names)
        self.grid.setVisible(bool(names))
        self._show(self.choice.currentText())

    def _show(self, name: str) -> None:
        if not name:
            self.grid.show_pages(None)
            self._summary.setText("")
            return
        pages = self._journal.journal.notebook_pages(name)
        missing = len(pages.missing())
        self._summary.setText(
            f"оцифровано страниц: {len(pages.entries)} из {pages.pages}"
            + (f" · пропущено: {missing}" if missing else "")
        )
        self.grid.show_pages(pages)
        self.notebook_changed.emit(name)

    def _page_clicked(self, page: int) -> None:
        pages = self.grid.pages
        if pages is not None and pages.entries.get(page):
            self.entry_requested.emit(pages.entries[page][0])
