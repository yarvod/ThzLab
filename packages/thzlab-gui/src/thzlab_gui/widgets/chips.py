"""Chips: tags shown as small rounded buttons, clicked to search by them,
and a field that takes them with completion from the journal's own words."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from PySide6.QtCore import QStringListModel, Qt, Signal
from PySide6.QtWidgets import (
    QCompleter,
    QFrame,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from thzlab_gui.widgets.flow import FlowLayout

REMOVE = "  ✕"


class ChipRow(QWidget):
    """Chips in rows that wrap; `clicked(token)` with the chip's token."""

    clicked = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._layout = FlowLayout(self)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)

    def show_chips(self, chips: Sequence[tuple[str, str, str]]) -> None:
        """(text, token, kind) each; kind names its look: `true` (a tag)."""
        self._layout.clear()
        for text, token, kind in chips:
            button = QPushButton(text)
            button.setProperty("chip", kind)
            button.setCursor(Qt.PointingHandCursor)
            button.setToolTip(f"Искать {token}")
            button.clicked.connect(lambda _=False, t=token: self.clicked.emit(t))
            self._layout.addWidget(button)
        self.setVisible(bool(chips))
        self.updateGeometry()


class ChipInput(QFrame):
    """Labels typed one after another: Enter or a comma makes a chip, Backspace in the
    empty field takes the last one back, ✕ on a chip removes it. Some may be marked
    (a tag the journal has not yet)."""

    changed = Signal(tuple)

    def __init__(
        self,
        normalize: Callable[[str], str],
        kind: str = "true",
        placeholder: str = "",
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._normalize = normalize
        self._kind = kind
        self._values: tuple[str, ...] = ()
        self._marked: frozenset[str] = frozenset()
        self._marked_tip = ""
        self.setFrameShape(QFrame.StyledPanel)
        self._layout = FlowLayout(self, spacing=4)
        self._layout.setContentsMargins(4, 4, 4, 4)
        self._field = QLineEdit()
        self._field.setPlaceholderText(placeholder)
        self._field.setFrame(False)
        self._field.setMinimumWidth(120)
        self._field.returnPressed.connect(self._take_field)
        self._field.textEdited.connect(self._typed)
        self._field.installEventFilter(self)
        self._words = QStringListModel(self)
        completer = QCompleter(self._words, self)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setFilterMode(Qt.MatchContains)
        completer.activated.connect(self._completed)
        self._field.setCompleter(completer)
        self._rebuild()

    @property
    def values(self) -> tuple[str, ...]:
        return self._values

    @property
    def field(self) -> QLineEdit:
        return self._field

    def set_values(self, values: Sequence[str]) -> None:
        values = tuple(values)
        if values != self._values:
            self._values = values
            self._rebuild()

    def mark(self, values: Sequence[str], tip: str) -> None:
        """These of the values shown apart, `tip` telling why."""
        marked = frozenset(values)
        if (marked, tip) != (self._marked, self._marked_tip):
            self._marked, self._marked_tip = marked, tip
            self._rebuild()

    @property
    def marked(self) -> frozenset[str]:
        return self._marked & set(self._values)

    def set_words(self, words: Sequence[str]) -> None:
        """What completion offers: the journal's labels."""
        self._words.setStringList(list(words))

    def add(self, text: str) -> None:
        value = self._normalize(text)
        if value and value not in self._values:
            self._values = (*self._values, value)
            self._rebuild()
            self.changed.emit(self._values)

    def remove(self, value: str) -> None:
        if value in self._values:
            self._values = tuple(v for v in self._values if v != value)
            self._rebuild()
            self.changed.emit(self._values)

    def eventFilter(self, watched, event) -> bool:
        if (
            watched is self._field
            and event.type() == event.Type.KeyPress
            and event.key() == Qt.Key_Backspace
            and not self._field.text()
            and self._values
        ):
            self.remove(self._values[-1])
            return True
        return super().eventFilter(watched, event)

    def _typed(self, text: str) -> None:
        if "," in text:
            for part in text.split(",")[:-1]:
                self.add(part)
            self._field.setText(text.split(",")[-1].lstrip())

    def _take_field(self) -> None:
        self.add(self._field.text())
        self._field.clear()

    def _completed(self, text: str) -> None:
        self.add(text)
        # The completer writes its word into the field after this
        self._field.clear()

    def _rebuild(self) -> None:
        self._layout.removeWidget(self._field)
        self._layout.clear()
        for value in self._values:
            chip = QPushButton(value + REMOVE)
            marked = value in self._marked
            chip.setProperty("chip", "marked" if marked else self._kind)
            chip.setToolTip(f"{self._marked_tip}\nУбрать" if marked else "Убрать")
            chip.clicked.connect(lambda _=False, v=value: self.remove(v))
            self._layout.addWidget(chip)
        self._layout.addWidget(self._field)
        self.updateGeometry()
