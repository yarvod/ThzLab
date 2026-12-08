"""The first window when no journal is chosen: make one, open one, or one of the recent."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from thzlab_gui import settings, theme

PATH = Qt.UserRole + 1


class Welcome(QWidget):
    """`open_requested(path)` for a journal there is, `create_requested(path, name)` for
    a new one; the application opens it."""

    open_requested = Signal(object)
    create_requested = Signal(object, str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("ThzLab")
        self.setWindowIcon(theme.app_icon())
        self.resize(560, 460)
        logo = QLabel()
        logo.setPixmap(theme.icon_pixmap(96))
        logo.setAlignment(Qt.AlignCenter)
        title = QLabel("ThzLab")
        title.setProperty("role", "title")
        title.setAlignment(Qt.AlignCenter)
        about = QLabel(
            "Электронный лабораторный журнал: сфотографируйте страницы тетради —\n"
            "модель перепишет их в текст, таблицы и диаграммы рядом с оригиналом."
        )
        about.setProperty("role", "muted")
        about.setAlignment(Qt.AlignCenter)
        new = QPushButton(theme.icon("plus"), "Новый журнал…")
        new.setProperty("accent", "true")
        new.clicked.connect(self._new)
        existing = QPushButton(theme.icon("folder-open-outline"), "Открыть журнал…")
        existing.clicked.connect(self._open)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(new)
        buttons.addWidget(existing)
        buttons.addStretch(1)
        self.recent = QListWidget()
        for path in settings.recent_journals():
            item = QListWidgetItem(theme.icon("notebook-outline"), str(path))
            item.setData(PATH, path)
            self.recent.addItem(item)
        self.recent.itemActivated.connect(
            lambda item: self.open_requested.emit(item.data(PATH))
        )
        recent_title = QLabel("Недавние")
        recent_title.setProperty("role", "heading")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 24, 30, 24)
        layout.addWidget(logo)
        layout.addWidget(title)
        layout.addWidget(about)
        layout.addSpacing(10)
        layout.addLayout(buttons)
        layout.addSpacing(10)
        layout.addWidget(recent_title)
        layout.addWidget(self.recent, 1)
        recent_title.setVisible(self.recent.count() > 0)
        self.recent.setVisible(self.recent.count() > 0)

    def _new(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Папка нового журнала")
        if not folder:
            return
        name, ok = QInputDialog.getText(
            self, "Новый журнал", "Имя журнала:", text=Path(folder).name
        )
        if ok:
            self.create_requested.emit(Path(folder), name)

    def _open(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Папка журнала")
        if folder:
            self.open_requested.emit(Path(folder))
