"""The model's queue, above the review: how far the batch is (read, waiting, failed,
about how long is left), Pause / Resume / Stop, and each entry of it with what came of
it; a click opens the entry. Entries left `digitizing` by an earlier run are offered to
be read again."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from thzlab_gui import colors, theme
from thzlab_gui.models.digitizing import DigitizeQueue, QueueItem, State
from thzlab_gui.models.journal import JournalModel

ENTRY = Qt.UserRole + 1
LIST_HEIGHT = 180

# How an item of the queue looks: its icon, colour and words
LOOKS = {
    State.WAITING: ("clock-outline", colors.MUTED, "ждёт"),
    State.READING: ("progress-clock", colors.ACCENT, "модель читает…"),
    State.DONE: ("check", colors.TEAL, "готово"),
    State.FAILED: ("alert-circle-outline", colors.BAD, "ошибка"),
    State.STOPPED: ("stop-circle-outline", colors.MUTED, "снято с очереди"),
}


def duration(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.0f} с"
    minutes = seconds / 60
    return f"{minutes:.0f} мин" if minutes < 90 else f"{minutes / 60:.1f} ч"


def summary_line(queue: DigitizeQueue) -> str:
    """`Прочитано 37 из 100 · читает 2 · ждут 61 · ошибок 1 · осталось ~12 мин`."""
    parts = [f"Прочитано {queue.count(State.DONE)} из {len(queue.items)}"]
    for state, word in (
        (State.READING, "читает"),
        (State.WAITING, "ждут"),
        (State.FAILED, "ошибок"),
        (State.STOPPED, "снято"),
    ):
        if queue.count(state):
            parts.append(f"{word} {queue.count(state)}")
    left = queue.seconds_left()
    if left is not None:
        parts.append(f"осталось ~{duration(left)}")
    if queue.paused:
        parts.append("пауза")
    return " · ".join(parts)


def item_line(item: QueueItem, title: str) -> str:
    _, _, word = LOOKS[item.state]
    parts = [title, word]
    if item.seconds is not None and item.state is State.DONE:
        parts.append(duration(item.seconds))
    if len(item.drafts) > 1:
        parts.append(f"записей: {len(item.drafts)}")
    if item.message:
        parts.append(item.message)
    return " — ".join(parts[:2]) + "".join(f" · {p}" for p in parts[2:])


class QueueView(QWidget):
    entry_requested = Signal(str)

    def __init__(
        self,
        queue: DigitizeQueue,
        journal: JournalModel,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._queue = queue
        self._journal = journal
        self.setProperty("bar", "queue")
        self._title = QLabel("Очередь модели")
        self._title.setProperty("role", "heading")
        self.line = QLabel()
        self.line.setProperty("role", "muted")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.pause_button = QPushButton()
        self.pause_button.clicked.connect(self._pause_clicked)
        self.stop_button = QPushButton(theme.icon("stop"), "Прервать")
        self.stop_button.setToolTip(
            "Ждущие записи уходят из очереди; те, что модель читает сейчас, дочитаются"
        )
        self.stop_button.clicked.connect(queue.stop)
        self.retry_button = QPushButton(theme.icon("refresh"), "Повторить")
        self.retry_button.setToolTip("Снова отдать модели записи с ошибкой и снятые")
        self.retry_button.clicked.connect(queue.retry_failed)
        self.more = QToolButton()
        self.more.setCheckable(True)
        self.more.setToolTip("Записи очереди")
        self.more.setIcon(theme.icon("format-list-bulleted"))
        self.more.toggled.connect(self._show_list)
        self.left_over = QLabel()
        self.left_over.setProperty("role", "muted")
        self.read_left_over = QPushButton(theme.icon("play"), "Распознать")
        self.read_left_over.clicked.connect(self._read_left_over)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.addWidget(self._title)
        top.addSpacing(10)
        top.addWidget(self.line, 1)
        top.addWidget(self.pause_button)
        top.addWidget(self.stop_button)
        top.addWidget(self.retry_button)
        top.addWidget(self.more)
        left_over_row = QHBoxLayout()
        left_over_row.setContentsMargins(0, 0, 0, 0)
        left_over_row.addWidget(self.left_over, 1)
        left_over_row.addWidget(self.read_left_over)
        self._left_over_box = QWidget()
        self._left_over_box.setLayout(left_over_row)
        self.list = QListWidget()
        self.list.setFixedHeight(LIST_HEIGHT)
        self.list.itemActivated.connect(self._activated)
        self.list.itemClicked.connect(self._activated)
        self.list.setVisible(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(6)
        layout.addLayout(top)
        layout.addWidget(self.bar)
        layout.addWidget(self._left_over_box)
        layout.addWidget(self.list)
        queue.progress.connect(self.refresh)
        journal.entries_changed.connect(lambda _changes: self.refresh())
        self.refresh()

    def refresh(self) -> None:
        queue = self._queue
        batch = bool(queue.items)
        left_over = queue.interrupted()
        self.setVisible(batch or bool(left_over))
        for widget in (self._title, self.line, self.bar, self.more):
            widget.setVisible(batch)
        pending = queue.count(State.WAITING) + queue.count(State.READING)
        self.pause_button.setVisible(batch and pending > 0)
        self.pause_button.setText("Продолжить" if queue.paused else "Пауза")
        self.pause_button.setIcon(theme.icon("play" if queue.paused else "pause"))
        self.stop_button.setVisible(queue.count(State.WAITING) > 0)
        self.retry_button.setVisible(
            queue.count(State.FAILED) + queue.count(State.STOPPED) > 0
        )
        self.list.setVisible(batch and self.more.isChecked())
        if batch:
            self.line.setText(summary_line(queue))
            self.bar.setRange(0, len(queue.items))
            self.bar.setValue(queue.finished)
            self._fill_list()
        stopped = {i.entry_id for i in queue.items if i.state is State.STOPPED}
        not_listed = [e for e in left_over if e not in stopped]
        self._left_over_box.setVisible(bool(not_listed))
        self.left_over.setText(
            f"Не распознаны с прошлого раза (программу закрыли, пока модель читала): "
            f"{len(not_listed)}"
        )
        self._not_listed = not_listed

    def _fill_list(self) -> None:
        current = self.list.currentItem()
        chosen = current.data(ENTRY) if current else None
        self.list.clear()
        for item in self._queue.items:
            summary = self._journal.journal.summary(item.entry_id)
            title = (summary.title if summary else "") or item.entry_id
            icon, color, _ = LOOKS[item.state]
            row = QListWidgetItem(theme.icon(icon, color), item_line(item, title))
            row.setData(ENTRY, item.entry_id)
            row.setToolTip(item.message or item.entry_id)
            self.list.addItem(row)
            if item.entry_id == chosen:
                self.list.setCurrentItem(row)

    def _pause_clicked(self) -> None:
        if self._queue.paused:
            self._queue.resume()
        else:
            self._queue.pause()

    def _show_list(self, on: bool) -> None:
        self.list.setVisible(on and bool(self._queue.items))

    def _read_left_over(self) -> None:
        self._queue.digitize_all(self._not_listed)

    def _activated(self, row: QListWidgetItem) -> None:
        self.entry_requested.emit(row.data(ENTRY))
