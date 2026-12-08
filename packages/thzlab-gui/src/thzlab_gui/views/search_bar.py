"""The one search line: words and filters (`#sis from:2026-11 has:table`), tags
completed after `#` from the journal's own, ★ to keep it."""

from __future__ import annotations

import re

from PySide6.QtCore import QStringListModel, Qt, Signal
from PySide6.QtWidgets import (
    QCompleter,
    QHBoxLayout,
    QLineEdit,
    QToolButton,
    QWidget,
)
from thzlab_core.domain.query import token_for

from thzlab_gui import theme
from thzlab_gui.models.navigation import NavigationModel
from thzlab_gui.models.search import SearchModel

PLACEHOLDER = "Поиск: слова, #тег, from:2026-11, has:table   (Ctrl+K)"
_LAST = re.compile(r'(\S*|\w+:"[^"]*)$')
# A token starting so completes to one of the journal's tags
_TAG_STARTS = ("#", "tag:")


class SearchBar(QWidget):
    save_requested = Signal(str)

    def __init__(
        self,
        search: SearchModel,
        navigation: NavigationModel,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._search = search
        self._navigation = navigation
        self.field = QLineEdit()
        self.field.setProperty("search", "true")
        self.field.setPlaceholderText(PLACEHOLDER)
        self.field.setClearButtonEnabled(True)
        self.field.addAction(theme.icon("magnify"), QLineEdit.LeadingPosition)
        self.field.textEdited.connect(self._edited)
        self._star = QToolButton()
        self._star.setIcon(theme.icon("star-outline"))
        self._star.setToolTip("Сохранить поиск")
        self._star.clicked.connect(lambda: self.save_requested.emit(search.text))
        self._words = QStringListModel(self)
        self._completer = QCompleter(self._words, self)
        self._completer.setWidget(self.field)
        self._completer.setCaseSensitivity(Qt.CaseInsensitive)
        self._completer.setCompletionMode(QCompleter.PopupCompletion)
        self._completer.activated.connect(self._complete)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self.field, 1)
        layout.addWidget(self._star)
        search.changed.connect(self._shown)
        self._shown(search.text)

    def focus(self) -> None:
        self.field.setFocus(Qt.ShortcutFocusReason)
        self.field.selectAll()

    def _shown(self, text: str) -> None:
        if self.field.text() != text:
            self.field.setText(text)
        problems = self._search.query().problems
        self.field.setProperty("invalid", bool(problems))
        self.field.setToolTip("\n".join(problems))
        theme.repolish(self.field)
        self._star.setEnabled(bool(text.strip()))

    def _edited(self, text: str) -> None:
        self._search.set_text(text)
        self._offer(text[: self.field.cursorPosition()])

    def _offer(self, before_cursor: str) -> None:
        """Complete the token being typed when it is a tag."""
        last = _LAST.search(before_cursor).group(1)
        for start in _TAG_STARTS:
            if last.startswith(start):
                self._show_tags(last, last[len(start) :])
                return
        self._completer.popup().hide()

    def _show_tags(self, token: str, typed: str) -> None:
        tags = self._navigation.labels.tags
        tokens = [token_for("tag", facet.value) for facet in tags]
        self._words.setStringList(tokens)
        self._completer.setCompletionPrefix(token)
        if self._completer.completionCount() and typed != tokens[0][len(token) :]:
            rect = self.field.cursorRect()
            rect.setWidth(320)
            self._completer.complete(rect)
        else:
            self._completer.popup().hide()

    def _complete(self, token: str) -> None:
        text = self.field.text()
        cursor = self.field.cursorPosition()
        last = _LAST.search(text[:cursor]).group(1)
        updated = text[: cursor - len(last)] + token + " " + text[cursor:].lstrip()
        self.field.setText(updated)
        self.field.setCursorPosition(cursor - len(last) + len(token) + 1)
        self._search.set_text(updated)
