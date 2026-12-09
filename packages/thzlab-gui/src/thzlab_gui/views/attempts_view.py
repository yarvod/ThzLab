"""What the model was told and answered for an entry, attempt by attempt: when, which
model, how long, tokens, the hint, the error; the answer word for word, what was read
of it, and what it was told (the photos named by size)."""

from __future__ import annotations

import json

import msgspec
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QListWidget,
    QPlainTextEdit,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from thzlab_core.domain.digitized import Attempt

from thzlab_gui import colors, theme


def attempt_title(attempt: Attempt) -> str:
    """`2026-12-08 14:32 · gpt-4.1 · часть 2 из 3 · 12 с` (✗ when it failed; the
    part only of a reading in parts)."""
    parts = [f"{attempt.at:%Y-%m-%d %H:%M}", attempt.model]
    if attempt.parts > 1:
        parts.append(f"часть {attempt.part} из {attempt.parts}")
    if attempt.seconds is not None:
        parts.append(f"{attempt.seconds:.0f} с")
    mark = "✗ " if attempt.error else ""
    return mark + " · ".join(parts)


def attempt_facts(attempt: Attempt) -> str:
    lines = [f"Модель: {attempt.model} @ {attempt.server}"]
    if attempt.tokens_in is not None or attempt.tokens_out is not None:
        lines.append(
            f"Токены: {attempt.tokens_in} на входе, {attempt.tokens_out} в ответе"
        )
    if attempt.hint:
        lines.append(f"Подсказка: {attempt.hint}")
    if attempt.answer is not None:
        found = len(attempt.answer.entries)
        lines.append(f"Записей на страницах: {found}")
    if attempt.error:
        lines.append(f"Ошибка: {attempt.error}")
    return "\n".join(lines)


def read_text(attempt: Attempt) -> str:
    """What was read of the answer: its entries, one after another."""
    if attempt.answer is None:
        return ""
    data = msgspec.to_builtins(attempt.answer)
    return json.dumps(data, ensure_ascii=False, indent=2)


def raw_text(attempt: Attempt) -> str:
    """The answer word for word; JSON laid out when it is JSON."""
    try:
        return json.dumps(json.loads(attempt.raw), ensure_ascii=False, indent=2)
    except ValueError:
        return attempt.raw


class AttemptsDialog(QDialog):
    def __init__(
        self, attempts: list[Attempt], title: str, parent: QWidget | None = None
    ):
        super().__init__(parent)
        self._attempts = attempts
        self.setWindowTitle(f"Ответы модели — {title}")
        self.resize(1080, 700)
        self.list = QListWidget()
        for attempt in attempts:
            icon = theme.icon(
                "alert-circle-outline" if attempt.error else "check",
                colors.BAD if attempt.error else colors.TEAL,
            )
            self.list.addItem(attempt_title(attempt))
            self.list.item(self.list.count() - 1).setIcon(icon)
        self.list.currentRowChanged.connect(self._show)
        self.facts = QLabel()
        self.facts.setWordWrap(True)
        self.facts.setProperty("role", "muted")
        font = QFontDatabase.systemFont(QFontDatabase.FixedFont)
        font.setStyleHint(QFont.Monospace)
        self.raw = self._text(font)
        self.read = self._text(font)
        self.prompt = self._text(font)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self.raw, "Ответ как есть")
        self.tabs.addTab(self.read, "Прочитано")
        self.tabs.addTab(self.prompt, "Что сказали модели")
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.addWidget(self.facts)
        right_layout.addWidget(self.tabs, 1)
        split = QSplitter()
        split.addWidget(self.list)
        split.addWidget(right)
        split.setSizes([280, 800])
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        none = QLabel("Модель ещё не читала эту запись.")
        none.setProperty("role", "muted")
        layout = QVBoxLayout(self)
        layout.addWidget(split if attempts else none, 1)
        layout.addWidget(buttons)
        if attempts:
            self.list.setCurrentRow(len(attempts) - 1)  # the latest

    @staticmethod
    def _text(font: QFont) -> QPlainTextEdit:
        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setFont(font)
        return text

    def _show(self, row: int) -> None:
        if row < 0:
            return
        attempt = self._attempts[row]
        self.facts.setText(attempt_facts(attempt))
        self.raw.setPlainText(raw_text(attempt) or "(ответа нет)")
        self.read.setPlainText(read_text(attempt) or "(не прочитано)")
        self.prompt.setPlainText(
            attempt.prompt or "(не сохранено: попытка старой версии)"
        )
