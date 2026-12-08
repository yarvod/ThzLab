"""The reports attached to an entry (PDFs: files attached, or found in a measurement's
folder), one shown at a time in the window, any of them in the system's PDF viewer."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from thzlab_core.domain.attachment import Attachment, Kind

from thzlab_gui import programs, theme


@dataclass(frozen=True)
class Report:
    label: str  # `folder / sub / report.pdf` for one found in a folder
    path: Path


def reports_of(attachments: list[Attachment]) -> list[Report]:
    found: list[Report] = []
    for attachment in attachments:
        for path in attachment.reports:
            label = (
                f"{attachment.name} / {path.relative_to(attachment.path).as_posix()}"
                if attachment.kind is Kind.FOLDER
                else path.name
            )
            found.append(Report(label, path))
    return found


class ReportView(QWidget):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.reports: list[Report] = []
        self.document = QPdfDocument(self)
        self._shown = QBuffer(self)  # the bytes of the report shown
        self.pdf = QPdfView()
        self.pdf.setDocument(self.document)
        self.pdf.setPageMode(QPdfView.PageMode.MultiPage)
        self.pdf.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        self.choice = QComboBox()
        self.choice.setMinimumContentsLength(30)
        self.choice.currentIndexChanged.connect(self._chosen)
        fit = QPushButton(theme.icon("arrow-expand-horizontal"), "")
        fit.setToolTip("По ширине")
        fit.clicked.connect(lambda: self.pdf.setZoomMode(QPdfView.ZoomMode.FitToWidth))
        whole = QPushButton(theme.icon("fit-to-page-outline"), "")
        whole.setToolTip("Страница целиком")
        whole.clicked.connect(lambda: self.pdf.setZoomMode(QPdfView.ZoomMode.FitInView))
        outside = QPushButton(theme.icon("open-in-new"), "Открыть в программе")
        outside.clicked.connect(lambda: self._open(lambda p: p))
        folder = QPushButton(theme.icon("folder-open-outline"), "Папка")
        folder.setToolTip("Папка, где лежит отчёт")
        folder.clicked.connect(lambda: self._open(lambda p: p.parent))
        row = QHBoxLayout()
        row.setContentsMargins(12, 6, 12, 6)
        row.addWidget(self.choice, 1)
        row.addWidget(fit)
        row.addWidget(whole)
        row.addWidget(outside)
        row.addWidget(folder)
        self.problem = QLabel()
        self.problem.setProperty("role", "empty")
        self.problem.setAlignment(Qt.AlignCenter)
        self._stack = QStackedWidget()
        self._stack.addWidget(self.pdf)
        self._stack.addWidget(self.problem)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(row)
        layout.addWidget(self._stack, 1)

    @property
    def current(self) -> Report | None:
        index = self.choice.currentIndex()
        return self.reports[index] if 0 <= index < len(self.reports) else None

    def show_reports(self, reports: list[Report]) -> None:
        """The entry's reports; the one shown stays shown while it is among them."""
        if reports == self.reports:
            return
        shown = self.current
        self.reports = reports
        paths = [report.path for report in reports]
        self.choice.blockSignals(True)
        self.choice.clear()
        self.choice.addItems([report.label for report in reports])
        if shown is not None and shown.path in paths:
            self.choice.setCurrentIndex(paths.index(shown.path))
        self.choice.blockSignals(False)
        if self.current != shown:
            self._load(self.current)

    def show_report(self, path: Path) -> None:
        paths = [report.path for report in self.reports]
        if path in paths:
            self.choice.setCurrentIndex(paths.index(path))

    def _chosen(self, _index: int) -> None:
        self._load(self.current)

    def _load(self, report: Report | None) -> None:
        self.document.close()
        self._shown.close()
        if report is None:
            return
        # QPdfDocument keeps a file it loads open, after close() too, and Windows lets
        # nobody delete, move or write an open file (a script making the report again):
        # the report is read whole and shown from memory.
        try:
            self._shown.setData(QByteArray(report.path.read_bytes()))
        except OSError as error:
            self._fail(report, error.strerror or str(error))
            return
        self._shown.open(QIODevice.OpenModeFlag.ReadOnly)
        self.document.load(self._shown)  # at once: a buffer holds it all
        if self.document.status() is QPdfDocument.Status.Error:
            self._fail(report, self.document.error().name)
        else:
            self._stack.setCurrentWidget(self.pdf)

    def _fail(self, report: Report, why: str) -> None:
        self.problem.setText(f"Не открыть {report.path.name}: {why}")
        self._stack.setCurrentWidget(self.problem)

    def _open(self, where) -> None:
        if self.current is not None:
            programs.open_in_system(where(self.current.path))
