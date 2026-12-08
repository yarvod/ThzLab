"""The search line every view follows: the sidebar, the list, the tables, the calendar
all show what it finds, and the sidebar's items only change it."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from thzlab_core.domain.query import Query, parse, toggle, tokens


class SearchModel(QObject):
    changed = Signal(str)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._text = ""

    @property
    def text(self) -> str:
        return self._text

    def query(self) -> Query:
        return parse(self._text)

    def marks(self) -> tuple[str, ...]:
        """The words to highlight in what it finds."""
        query = self.query()
        return (*query.words, *query.phrases)

    def set_text(self, text: str) -> None:
        if text != self._text:
            self._text = text
            self.changed.emit(text)

    def toggle(self, token: str) -> None:
        """Add a filter (`#sis`), or take it away when it is there."""
        self.set_text(toggle(self._text, token))

    def set_filter(self, key: str, token: str) -> None:
        """One filter of a kind: `date:2026-12-08` replaces the `date:` there was."""
        kept = [t for t in tokens(self._text) if not t.startswith(f"{key}:")]
        self.set_text(" ".join([*kept, token]))

    def has(self, token: str) -> bool:
        return token in tokens(self._text)
