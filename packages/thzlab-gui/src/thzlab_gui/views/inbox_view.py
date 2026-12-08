"""The inbox: photos that are not entries yet, grouped as taken one after another (likely
one entry). A group goes to the model as one entry or an entry per photo; dragging
changes the order of its pages."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QDate, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QScrollArea,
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
    "Инбокс пуст.\n\nФото страниц приходят сюда: бросьте их в окно, вставьте (Ctrl+V),\n"
    "импортируйте (Ctrl+I) или укажите папку телефона в настройках журнала."
)


def group_title(group: tuple[InboxItem, ...], today) -> str:
    first, last = group[0].taken_at, group[-1].taken_at
    when = f"{day_label(first.date(), today)} {first:%H:%M}"
    if len(group) > 1 and f"{last:%H:%M}" != f"{first:%H:%M}":
        when += f"–{last:%H:%M}"
    count = f"{len(group)} фото"
    if len(group) > 1:
        return f"{when} · {count} · похоже на одну запись"
    return f"{when} · {count}"


class _Group(QWidget):
    """One group: its heading, what to do with it, its photos in the order they go."""

    digitize = Signal(object, bool)  # items, together

    def __init__(self, group: tuple[InboxItem, ...], picture: Callable, today):
        super().__init__()
        self._picture = picture
        title = QLabel(group_title(group, today))
        title.setProperty("role", "heading")
        together = QPushButton(
            "Распознать как одну" if len(group) > 1 else "Распознать"
        )
        together.setProperty("accent", "true")
        together.clicked.connect(lambda: self.digitize.emit(self.items(), True))
        header = QHBoxLayout()
        header.addWidget(title)
        header.addStretch(1)
        if len(group) > 1:
            each = QPushButton("Каждую отдельно")
            each.clicked.connect(lambda: self.digitize.emit(self.items(), False))
            header.addWidget(each)
        header.addWidget(together)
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
        for item in group:
            row = QListWidgetItem(f"{item.taken_at:%H:%M}")
            row.setData(ITEM, item)
            row.setToolTip(f"{item.name}\n{item.taken_at:%Y-%m-%d %H:%M:%S}")
            self.photos.addItem(row)
        rows = (len(group) * (PICTURE + 16)) // 900 + 1
        self.photos.setMinimumHeight(rows * (PICTURE + 30) + 8)
        self.refresh_pictures()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 6)
        layout.addLayout(header)
        layout.addWidget(self.photos)

    def items(self) -> tuple[InboxItem, ...]:
        """Its photos in the order shown (dragging changes it)."""
        return tuple(self.photos.item(i).data(ITEM) for i in range(self.photos.count()))

    def selected(self) -> list[InboxItem]:
        rows = sorted(self.photos.selectedItems(), key=self.photos.row)
        return [row.data(ITEM) for row in rows]

    def refresh_pictures(self) -> None:
        for i in range(self.photos.count()):
            row = self.photos.item(i)
            image = self._picture(row.data(ITEM).path, PICTURE * 2)
            if image is not None and row.icon().isNull():
                row.setIcon(QIcon(QPixmap.fromImage(image)))


class InboxView(QWidget):
    import_requested = Signal()
    entries_made = Signal(list)  # ids of the entries sent to the model

    def __init__(
        self,
        inbox: InboxModel,
        thumbnails: Thumbnails,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._inbox = inbox
        self._thumbnails = thumbnails
        self._groups: list[_Group] = []
        title = QLabel()
        title.setProperty("role", "title")
        self._title = title
        importing = QPushButton(theme.icon("tray-arrow-down"), "Импорт…")
        importing.clicked.connect(self.import_requested)
        self._digitize = QPushButton("Распознать выбранные")
        self._digitize.setProperty("menu", "true")
        menu = QMenu(self)
        menu.addAction("Одной записью", lambda: self._digitize_selected(True))
        menu.addAction("Каждую отдельно", lambda: self._digitize_selected(False))
        self._digitize.setMenu(menu)
        self._trash = QPushButton(theme.icon("trash-can-outline"), "В корзину")
        self._trash.clicked.connect(self._discard_selected)
        bar = QHBoxLayout()
        bar.setContentsMargins(16, 12, 16, 8)
        bar.addWidget(title)
        bar.addStretch(1)
        bar.addWidget(importing)
        bar.addWidget(self._digitize)
        bar.addWidget(self._trash)
        self._list = QWidget()
        self._list.setProperty("surface", "base")
        self._list_layout = QVBoxLayout(self._list)
        self._list_layout.setContentsMargins(0, 0, 0, 0)
        self._list_layout.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self._list)
        self._empty = QLabel(EMPTY)
        self._empty.setProperty("role", "empty")
        self._empty.setAlignment(Qt.AlignCenter)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(bar)
        layout.addWidget(scroll, 1)
        layout.addWidget(self._empty, 1)
        self._scroll = scroll
        inbox.changed.connect(self.rebuild)
        thumbnails.ready.connect(self._picture_ready)
        self.rebuild()

    @property
    def groups(self) -> list[_Group]:
        return list(self._groups)

    def rebuild(self) -> None:
        for group in self._groups:
            group.deleteLater()
        self._groups = []
        while self._list_layout.count():
            self._list_layout.takeAt(0)
        today = QDate.currentDate().toPython()
        for items in reversed(self._inbox.groups):  # the newest first
            group = _Group(items, self._thumbnails.image, today)
            group.digitize.connect(self._digitize_group)
            self._list_layout.addWidget(group)
            self._groups.append(group)
        self._list_layout.addStretch(1)
        count = self._inbox.count
        self._title.setText(f"Инбокс · {count} фото" if count else "Инбокс")
        self._scroll.setVisible(bool(count))
        self._empty.setVisible(not count)
        self._digitize.setEnabled(bool(count))
        self._trash.setEnabled(bool(count))

    def _picture_ready(self, _key) -> None:
        for group in self._groups:
            group.refresh_pictures()

    def _selected(self) -> list[InboxItem]:
        chosen = [item for group in self._groups for item in group.selected()]
        return sorted(chosen, key=lambda item: (item.taken_at, item.name))

    def _digitize_group(self, items, together: bool) -> None:
        self.entries_made.emit(self._inbox.digitize(items, together))

    def _digitize_selected(self, together: bool) -> None:
        chosen = self._selected()
        if chosen:
            self.entries_made.emit(self._inbox.digitize(chosen, together))

    def _discard_selected(self) -> None:
        chosen = self._selected()
        if chosen:
            self._inbox.discard(chosen)
