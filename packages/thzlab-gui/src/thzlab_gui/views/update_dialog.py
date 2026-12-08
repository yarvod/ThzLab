"""A newer ThzLab: what it brings, and Install (a build that can update itself) or its page
on GitHub (anything else)."""

from __future__ import annotations

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from thzlab_gui.models.update_check import UpdateCheck
from thzlab_gui.updates import Release
from thzlab_gui.version import __version__


class UpdateDialog(QDialog):
    installing = Signal()  # the updater runs: the window quits

    def __init__(
        self, release: Release, check: UpdateCheck, parent: QWidget | None = None
    ):
        super().__init__(parent)
        self._release = release
        self._check = check
        self.setWindowTitle("Обновление ThzLab")
        self.resize(560, 440)
        title = QLabel(f"ThzLab {release.tag}")
        title.setProperty("role", "title")
        when = QLabel(f"вышла {release.date} · сейчас {__version__}")
        when.setProperty("role", "muted")
        notes = QTextBrowser()
        notes.setMarkdown(release.notes or "Без описания.")
        notes.setOpenExternalLinks(True)
        self._progress = QProgressBar()
        self._progress.setVisible(False)
        self._status = QLabel()
        self._status.setProperty("role", "muted")
        self._status.setWordWrap(True)
        page = QPushButton("Страница релиза")
        page.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(release.page_url)))
        later = QPushButton("Позже")
        later.clicked.connect(self._later)
        self._install = QPushButton("Установить")
        self._install.setProperty("accent", "true")
        self._install.setVisible(check.can_install and bool(release.download_url))
        self._install.clicked.connect(self._download)
        buttons = QHBoxLayout()
        buttons.addWidget(page)
        buttons.addStretch(1)
        buttons.addWidget(later)
        buttons.addWidget(self._install)
        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(when)
        layout.addWidget(notes, 1)
        layout.addWidget(self._progress)
        layout.addWidget(self._status)
        layout.addLayout(buttons)
        check.progress.connect(self._progressed)
        check.downloaded.connect(self._downloaded)
        check.download_failed.connect(self._failed)

    def _download(self) -> None:
        self._install.setEnabled(False)
        self._progress.setVisible(True)
        self._status.setText("Загрузка…")
        self._check.download(self._release)

    def _progressed(self, done: int, total: int) -> None:
        self._progress.setMaximum(total or 0)
        self._progress.setValue(done)

    def _downloaded(self, source) -> None:
        self._status.setText(
            "Готово: ThzLab закроется, установит новую версию и откроется."
        )
        self._check.install(source)
        self.accept()
        self.installing.emit()

    def _failed(self, message: str) -> None:
        self._status.setText(message)
        self._install.setEnabled(True)
        self._progress.setVisible(False)

    def _later(self) -> None:
        self._check.cancel()
        self.reject()
