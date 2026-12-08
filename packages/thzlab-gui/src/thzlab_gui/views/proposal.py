"""What the model read again, against the text now: take the new one or keep the current."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QLabel,
    QWidget,
)
from thzlab_core.domain.entry import Entry

from thzlab_gui.widgets.markdown_editor import MarkdownEditor


def _labels(entry: Entry) -> str:
    tags = " ".join(f"#{t}" for t in entry.tags)
    devices = " ".join(f"@{d}" for d in entry.devices)
    return "  ".join(p for p in (entry.title, tags, devices) if p)


class ProposalDialog(QDialog):
    def __init__(self, current: Entry, proposal: Entry, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Модель прочла заново")
        self.resize(1100, 680)
        grid = QGridLayout(self)
        for column, (title, entry) in enumerate(
            (("Сейчас", current), ("Предлагает модель", proposal))
        ):
            heading = QLabel(title)
            heading.setProperty("role", "heading")
            labels = QLabel(_labels(entry))
            labels.setProperty("role", "muted")
            labels.setWordWrap(True)
            text = MarkdownEditor()
            text.set_text(entry.body)
            text.setReadOnly(True)
            grid.addWidget(heading, 0, column)
            grid.addWidget(labels, 1, column)
            grid.addWidget(text, 2, column)
        buttons = QDialogButtonBox()
        take = buttons.addButton("Взять новое", QDialogButtonBox.AcceptRole)
        take.setProperty("accent", "true")
        buttons.addButton("Оставить текущее", QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        grid.addWidget(buttons, 3, 0, 1, 2)
