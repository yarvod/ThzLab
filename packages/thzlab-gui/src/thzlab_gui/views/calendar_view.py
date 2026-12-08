"""Entries by day: a month as a grid, each day as bright as it has entries (of those the
search finds); a click shows that day's entries."""

from __future__ import annotations

import calendar
from datetime import date

from PySide6.QtCore import QDate, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from thzlab_gui import colors, theme
from thzlab_gui.models.navigation import NavigationModel

MONTHS = (
    "Январь",
    "Февраль",
    "Март",
    "Апрель",
    "Май",
    "Июнь",
    "Июль",
    "Август",
    "Сентябрь",
    "Октябрь",
    "Ноябрь",
    "Декабрь",
)
WEEKDAYS = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")


def heat(count: int, most: int) -> QColor:
    """A tint of the accent, stronger with more entries."""
    color = QColor(colors.ACCENT)
    color.setAlphaF(0.14 + 0.36 * min(1.0, count / max(most, 1)))
    return color


class MonthGrid(QWidget):
    day_clicked = Signal(object)  # date

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.year, self.month = date.today().year, date.today().month
        self.counts: dict[date, int] = {}
        self.setMinimumSize(420, 320)
        self.setMouseTracking(True)

    def show_month(self, year: int, month: int, counts: dict[date, int]) -> None:
        self.year, self.month, self.counts = year, month, counts
        self.update()

    def days(self) -> list[tuple[QRect, date]]:
        """Each day of the month and its cell."""
        weeks = calendar.Calendar().monthdatescalendar(self.year, self.month)
        header = 26
        width = self.width() / 7
        height = (self.height() - header) / len(weeks)
        cells = []
        for row, week in enumerate(weeks):
            for column, day in enumerate(week):
                if day.month == self.month:
                    rect = QRectF(
                        column * width + 3,
                        header + row * height + 3,
                        width - 6,
                        height - 6,
                    ).toRect()
                    cells.append((rect, day))
        return cells

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        width = self.width() / 7
        painter.setPen(QColor(colors.MUTED))
        for i, name in enumerate(WEEKDAYS):
            painter.drawText(
                QRectF(i * width, 0, width, 22).toRect(), Qt.AlignCenter, name
            )
        most = max(self.counts.values(), default=0)
        today = QDate.currentDate().toPython()
        bold = QFont(self.font())
        bold.setBold(True)
        for rect, day in self.days():
            count = self.counts.get(day, 0)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(colors.ALTERNATE))
            painter.drawRoundedRect(rect, 5, 5)
            if count:
                painter.setBrush(heat(count, most))
                painter.drawRoundedRect(rect, 5, 5)
            if day == today:
                painter.setPen(QPen(QColor(colors.ACCENT), 1.5))
                painter.setBrush(Qt.NoBrush)
                painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 5, 5)
            painter.setFont(bold if count else self.font())
            painter.setPen(QColor(colors.TEXT if count else colors.MUTED))
            painter.drawText(
                rect.adjusted(8, 6, -8, -6), Qt.AlignLeft | Qt.AlignTop, str(day.day)
            )
            if count:
                painter.setPen(QColor(colors.ACCENT))
                painter.drawText(
                    rect.adjusted(8, 6, -8, -6),
                    Qt.AlignRight | Qt.AlignBottom,
                    f"{count}",
                )

    def mouseReleaseEvent(self, event) -> None:
        for rect, day in self.days():
            if rect.contains(event.position().toPoint()) and self.counts.get(day):
                self.day_clicked.emit(day)
                return


class CalendarView(QWidget):
    day_chosen = Signal(object)  # date

    def __init__(self, navigation: NavigationModel, parent: QWidget | None = None):
        super().__init__(parent)
        self._navigation = navigation
        today = date.today()
        self._year, self._month = today.year, today.month
        self._title = QLabel()
        self._title.setProperty("role", "title")
        self._summary = QLabel()
        self._summary.setProperty("role", "muted")
        back = QToolButton()
        back.setIcon(theme.icon("chevron-left"))
        back.clicked.connect(lambda: self._step(-1))
        forward = QToolButton()
        forward.setIcon(theme.icon("chevron-right"))
        forward.clicked.connect(lambda: self._step(1))
        now = QPushButton("Сегодня")
        now.clicked.connect(self._today)
        bar = QHBoxLayout()
        bar.setContentsMargins(16, 12, 16, 4)
        bar.addWidget(back)
        bar.addWidget(self._title)
        bar.addWidget(forward)
        bar.addSpacing(12)
        bar.addWidget(self._summary, 1)
        bar.addWidget(now)
        self.grid = MonthGrid()
        self.grid.day_clicked.connect(self.day_chosen)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(bar)
        layout.addWidget(self.grid, 1)
        layout.setStretch(1, 1)
        self.grid.setContentsMargins(16, 0, 16, 16)
        navigation.changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        counts = {}
        for facet in self._navigation.facets.days:
            day = date.fromisoformat(facet.value)
            if (day.year, day.month) == (self._year, self._month):
                counts[day] = facet.count
        self._title.setText(f"{MONTHS[self._month - 1]} {self._year}")
        total = sum(counts.values())
        self._summary.setText(
            f"записей за месяц: {total}" if total else "записей за месяц нет"
        )
        self.grid.show_month(self._year, self._month, counts)

    def _step(self, months: int) -> None:
        index = self._year * 12 + self._month - 1 + months
        self._year, self._month = divmod(index, 12)
        self._month += 1
        self.refresh()

    def _today(self) -> None:
        today = date.today()
        self._year, self._month = today.year, today.month
        self.refresh()
