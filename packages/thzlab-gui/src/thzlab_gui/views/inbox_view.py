"""The inbox: photos that are not entries yet, in the order taken (dragging changes it).
They go to the model together, all of them or those chosen: it splits them into entries
by the dates written, each with the photos it is on."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from PySide6.QtCore import QDate, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from thzlab_core.domain.grouping import InboxItem

from thzlab_gui import theme
from thzlab_gui.models.entries import day_label
from thzlab_gui.models.inbox import InboxModel
from thzlab_gui.models.thumbnails import Thumbnails

PICTURE = 140
ITEM = Qt.UserRole + 1
EMPTY = (
    "Инбокс пуст.\n\nФото страниц приходят сюда: бросьте их в окно, вставьте (Ctrl+V)\n"
    "или импортируйте (Ctrl+I)."
)
HOW = (
    "Модель сама разделит фото на записи по датам на страницах, и каждой записи "
    "достанутся только её фото. Порядок — по времени съёмки; перетаскиванием его можно "
    "поправить."
)


def taken_text(items: Sequence[InboxItem], today: date) -> str:
    """When the photos were taken: a day and a time, or from and to."""
    first, last = items[0].taken_at, items[-1].taken_at
    start = f"{day_label(first.date(), today)} {first:%H:%M}"
    if first.date() != last.date():
        return f"{start} — {day_label(last.date(), today)} {last:%H:%M}"
    if f"{last:%H:%M}" != f"{first:%H:%M}":
        return f"{start}–{last:%H:%M}"
    return start


class InboxView(QWidget):
    import_requested = Signal()
    sent = Signal(int)  # how many photos went to the model

    def __init__(
        self,
        inbox: InboxModel,
        thumbnails: Thumbnails,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._inbox = inbox
        self._thumbnails = thumbnails
        title = QLabel()
        title.setProperty("role", "title")
        self._title = title
        importing = QPushButton(theme.icon("tray-arrow-down"), "Импорт…")
        importing.clicked.connect(self.import_requested)
        self.digitize_button = QPushButton()
        self.digitize_button.setProperty("accent", "true")
        self.digitize_button.clicked.connect(self._digitize)
        self._trash = QPushButton(theme.icon("trash-can-outline"), "В корзину")
        self._trash.clicked.connect(self._discard_selected)
        bar = QHBoxLayout()
        bar.setContentsMargins(16, 12, 16, 4)
        bar.addWidget(title)
        bar.addStretch(1)
        bar.addWidget(importing)
        bar.addWidget(self._trash)
        bar.addWidget(self.digitize_button)
        self._taken = QLabel()
        self._taken.setProperty("role", "muted")
        how = QLabel(HOW)
        how.setWordWrap(True)
        how.setProperty("role", "muted")
        self._how = how
        self.photos = QListWidget()
        self.photos.setViewMode(QListWidget.IconMode)
        self.photos.setIconSize(QSize(PICTURE, PICTURE))
        self.photos.setGridSize(QSize(PICTURE + 16, PICTURE + 30))
        self.photos.setResizeMode(QListWidget.Adjust)
        self.photos.setMovement(QListWidget.Snap)
        self.photos.setDragDropMode(QAbstractItemView.InternalMove)
        self.photos.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.photos.setWrapping(True)
        self.photos.setFrameShape(QListWidget.NoFrame)
        self.photos.setProperty("surface", "base")
        self.photos.itemSelectionChanged.connect(self._show_buttons)
        self._empty = QLabel(EMPTY)
        self._empty.setProperty("role", "empty")
        self._empty.setAlignment(Qt.AlignCenter)
        notes = QVBoxLayout()
        notes.setContentsMargins(16, 0, 16, 8)
        notes.addWidget(self._taken)
        notes.addWidget(how)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(bar)
        layout.addLayout(notes)
        layout.addWidget(self.photos, 1)
        layout.addWidget(self._empty, 1)
        inbox.changed.connect(self.rebuild)
        thumbnails.ready.connect(self._picture_ready)
        self.rebuild()

    def items(self) -> list[InboxItem]:
        """The photos in the order shown (dragging changes it)."""
        return [self.photos.item(i).data(ITEM) for i in range(self.photos.count())]

    def selected(self) -> list[InboxItem]:
        rows = sorted(self.photos.selectedItems(), key=self.photos.row)
        return [row.data(ITEM) for row in rows]

    def rebuild(self) -> None:
        self.photos.clear()
        for item in self._inbox.items:
            row = QListWidgetItem(f"{item.taken_at:%d.%m %H:%M}")
            row.setData(ITEM, item)
            row.setToolTip(f"{item.name}\n{item.taken_at:%Y-%m-%d %H:%M:%S}")
            self.photos.addItem(row)
        self._picture_ready(None)
        count = self._inbox.count
        self._title.setText(f"Инбокс · {count} фото" if count else "Инбокс")
        today = QDate.currentDate().toPython()
        self._taken.setText(
            "Снято " + taken_text(self._inbox.items, today) if count else ""
        )
        for widget in (self.photos, self._taken, self._how):
            widget.setVisible(bool(count))
        self._empty.setVisible(not count)
        self._show_buttons()

    def _show_buttons(self) -> None:
        count, chosen = self._inbox.count, len(self.photos.selectedItems())
        self.digitize_button.setText(
            f"Распознать выбранные ({chosen})" if chosen else "Распознать все"
        )
        self.digitize_button.setEnabled(bool(count))
        self._trash.setEnabled(bool(chosen))

    def _picture_ready(self, _key) -> None:
        for i in range(self.photos.count()):
            row = self.photos.item(i)
            image = self._thumbnails.image(row.data(ITEM).path, PICTURE * 2)
            if image is not None and row.icon().isNull():
                row.setIcon(QIcon(QPixmap.fromImage(image)))

    def _digitize(self) -> None:
        chosen = self.selected() or self.items()
        if chosen:
            self._inbox.digitize(chosen)
            self.sent.emit(len(chosen))

    def _discard_selected(self) -> None:
        chosen = self.selected()
        if chosen:
            self._inbox.discard(chosen)
