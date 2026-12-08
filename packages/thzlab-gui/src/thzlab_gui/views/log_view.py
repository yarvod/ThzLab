"""The program's log in a window: lines as they come (what goes to the model, what it
answers, what failed), the model's alone if asked, and the log file or its folder in the
system's programs."""

from __future__ import annotations

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QFont, QFontDatabase
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from thzlab_gui import theme
from thzlab_gui.models.log import LogBook

MODEL = " thzlab_core.model:"  # the model's lines (adapters/openai_digitizer.py…)


class LogDialog(QDialog):
    def __init__(self, book: LogBook, parent: QWidget | None = None):
        super().__init__(parent)
        self._book = book
        self.setWindowTitle("Журнал программы")
        self.resize(980, 620)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.NoWrap)
        font = QFontDatabase.systemFont(QFontDatabase.FixedFont)
        font.setStyleHint(QFont.Monospace)
        self.text.setFont(font)
        self.model_only = QCheckBox("Только модель")
        self.model_only.toggled.connect(self._fill)
        open_file = QPushButton(theme.icon("open-in-new"), "Открыть файл")
        open_file.clicked.connect(lambda: self._open(book.file))
        folder = QPushButton(theme.icon("folder-open-outline"), "Папка логов")
        folder.clicked.connect(lambda: self._open(book.file.parent))
        for button in (open_file, folder):
            button.setEnabled(book.file is not None)
        close = QPushButton("Закрыть")
        close.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addWidget(self.model_only)
        row.addStretch(1)
        row.addWidget(open_file)
        row.addWidget(folder)
        row.addWidget(close)
        layout = QVBoxLayout(self)
        layout.addWidget(self.text, 1)
        layout.addLayout(row)
        book.line.connect(self._came)
        self._fill()

    def _shown(self, line: str) -> bool:
        return not self.model_only.isChecked() or MODEL in line

    def _fill(self) -> None:
        self.text.setPlainText(
            "\n".join(line for line in self._book.lines if self._shown(line))
        )
        self.text.verticalScrollBar().setValue(self.text.verticalScrollBar().maximum())

    def _came(self, line: str) -> None:
        if self._shown(line):
            self.text.appendPlainText(line)

    @staticmethod
    def _open(path) -> None:
        if path is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
