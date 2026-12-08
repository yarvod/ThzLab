"""The Markdown of an entry to edit: headings, tables, code and Mermaid told apart by
colour, the model's doubts ⟦?…⟧ in yellow; F8 / Shift+F8 go to the next / previous
doubt and select it, Ctrl+. takes a doubt's marks away and leaves its text."""

from __future__ import annotations

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QKeySequence,
    QShortcut,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import QPlainTextEdit, QWidget
from thzlab_core.domain.markdown import doubts

from thzlab_gui import colors

_HEADING = re.compile(r"^ {0,3}#{1,6}\s.*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
_PIPE = re.compile(r"\|")
_EMPHASIS = re.compile(r"(\*\*[^*]+\*\*|__[^_]+__|\*[^*\s][^*]*\*|`[^`]+`)")
_DOUBT = re.compile(r"⟦\?.*?⟧")

_PROSE, _FENCED = 0, 1


def _format(color: str, bold: bool = False, background: str | None = None):
    result = QTextCharFormat()
    result.setForeground(QColor(color))
    if bold:
        result.setFontWeight(QFont.Bold)
    if background:
        result.setBackground(QColor(background))
    return result


class MarkdownHighlighter(QSyntaxHighlighter):
    def __init__(self, document):
        super().__init__(document)
        self._heading = _format(colors.ACCENT, bold=True)
        self._code = _format(colors.MUTED)
        self._rule = _format(colors.BORDER)
        self._pipe = _format(colors.MUTED)
        self._emphasis = _format(colors.TEXT, bold=True)
        self._doubt = _format(colors.DOUBT_TEXT, background=colors.DOUBT_BACKGROUND)

    def highlightBlock(self, text: str) -> None:
        inside = self.previousBlockState() == _FENCED
        fence = _FENCE.match(text)
        if inside or fence:
            self.setFormat(0, len(text), self._code)
            self.setCurrentBlockState(_PROSE if (inside and fence) else _FENCED)
        else:
            self.setCurrentBlockState(_PROSE)
            if _HEADING.match(text):
                self.setFormat(0, len(text), self._heading)
            elif _TABLE_RULE.match(text):
                self.setFormat(0, len(text), self._rule)
            else:
                for match in _PIPE.finditer(text):
                    self.setFormat(match.start(), 1, self._pipe)
                for match in _EMPHASIS.finditer(text):
                    self.setFormat(match.start(), len(match.group(0)), self._emphasis)
        for match in _DOUBT.finditer(text):
            self.setFormat(match.start(), len(match.group(0)), self._doubt)


class MarkdownEditor(QPlainTextEdit):
    """`edited(text)` on every change a person makes, not when text is set."""

    edited = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setProperty("code", "true")  # the fixed-width font of the theme
        self.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self._highlighter = MarkdownHighlighter(self.document())
        self._setting = False
        self.textChanged.connect(self._changed)
        for keys, slot in (
            (QKeySequence(Qt.Key_F8), self.next_doubt),
            (QKeySequence(Qt.SHIFT | Qt.Key_F8), self.previous_doubt),
            (QKeySequence(Qt.CTRL | Qt.Key_Period), self.unmark_doubt),
        ):
            shortcut = QShortcut(keys, self)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(slot)

    def set_text(self, text: str) -> None:
        """Replace the text without telling it as an edit; the cursor at its start."""
        if text == self.toPlainText():
            return
        self._setting = True
        self.setPlainText(text)
        self._setting = False

    def doubt_count(self) -> int:
        return len(doubts(self.toPlainText()))

    def next_doubt(self) -> bool:
        cursor = self.textCursor()
        after = max(cursor.selectionStart(), cursor.selectionEnd())
        found = doubts(self.toPlainText())
        target = next(
            (d for d in found if d.start >= after), found[0] if found else None
        )
        return self._select(target)

    def previous_doubt(self) -> bool:
        before = self.textCursor().selectionStart()
        found = doubts(self.toPlainText())
        earlier = [d for d in found if d.end <= before]
        target = earlier[-1] if earlier else (found[-1] if found else None)
        return self._select(target)

    def unmark_doubt(self) -> bool:
        """The doubt under the cursor (or selected) keeps its text, loses its marks."""
        position = self.textCursor().position()
        text = self.toPlainText()
        for doubt in doubts(text):
            if doubt.start <= position <= doubt.end:
                cursor = self.textCursor()
                cursor.beginEditBlock()
                cursor.setPosition(doubt.start)
                cursor.setPosition(doubt.end, QTextCursor.KeepAnchor)
                cursor.insertText(doubt.text)
                cursor.endEditBlock()
                self.setTextCursor(cursor)
                return True
        return False

    def _select(self, doubt) -> bool:
        if doubt is None:
            return False
        cursor = self.textCursor()
        cursor.setPosition(doubt.start)
        cursor.setPosition(doubt.end, QTextCursor.KeepAnchor)
        self.setTextCursor(cursor)
        self.centerCursor()
        return True

    def _changed(self) -> None:
        if not self._setting:
            self.edited.emit(self.toPlainText())
