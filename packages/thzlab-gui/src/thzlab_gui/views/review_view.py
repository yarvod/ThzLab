"""The review, the main screen: the photographed pages on the left, what the model read on
the right to correct — its doubts lit, F8 to the next — and the metadata it filled in.
Accept (Ctrl+Enter) keeps the entry and opens the next draft."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from thzlab_core.domain.entry import Entry, normalize_label

from thzlab_gui import settings, theme
from thzlab_gui.models.journal import JournalModel
from thzlab_gui.models.navigation import NavigationModel
from thzlab_gui.models.review import ReviewModel
from thzlab_gui.models.thumbnails import PAGE_SIZE, Thumbnails
from thzlab_gui.render import mermaid_script, render
from thzlab_gui.views.proposal import ProposalDialog
from thzlab_gui.widgets.chips import ChipInput
from thzlab_gui.widgets.image_viewer import PageViewer
from thzlab_gui.widgets.markdown_editor import MarkdownEditor

SPLITTER = "review"
_PAGE_SPAN = re.compile(r"^\s*(\d+)\s*[-–]\s*(\d+)\s*$")


def parse_pages(text: str) -> tuple[int, ...] | None:
    """`41, 42` or `41–43` → page numbers; None when it is neither."""
    text = text.strip()
    if not text:
        return ()
    span = _PAGE_SPAN.match(text)
    if span:
        first, last = int(span.group(1)), int(span.group(2))
        return tuple(range(first, last + 1)) if first <= last else None
    parts = [p.strip() for p in re.split(r"[,\s]+", text) if p.strip()]
    return tuple(int(p) for p in parts) if all(p.isdigit() for p in parts) else None


def pages_line(pages: tuple[int, ...]) -> str:
    return ", ".join(str(p) for p in pages)


def parse_date(text: str) -> date | None | bool:
    """A date, None for an empty field, False when it is not one."""
    text = text.strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return False


class _Metadata(QWidget):
    """The form of what the model read about the pages: a person corrects it here."""

    def __init__(self, model: ReviewModel, navigation: NavigationModel):
        super().__init__()
        self._model = model
        self._navigation = navigation
        self.title = QLineEdit()
        self.title.textEdited.connect(lambda t: model.edit(title=t))
        self.date = QLineEdit()
        self.date.setPlaceholderText("ГГГГ-ММ-ДД")
        self.date.textEdited.connect(self._date_edited)
        self.notebook = QComboBox()
        self.notebook.setEditable(True)
        self.notebook.currentTextChanged.connect(
            lambda t: model.edit(notebook=t.strip())
        )
        self.pages = QLineEdit()
        self.pages.setPlaceholderText("41, 42  или  41–43")
        self.pages.textEdited.connect(self._pages_edited)
        self.tags = ChipInput(normalize_label, "true", "тег, Enter")
        self.tags.changed.connect(lambda v: model.edit(tags=v))
        self.summary = QPlainTextEdit()
        self.summary.setFixedHeight(80)
        self.summary.textChanged.connect(
            lambda: model.edit(summary=self.summary.toPlainText())
        )
        form = QFormLayout(self)
        form.setContentsMargins(16, 14, 16, 14)
        form.setVerticalSpacing(10)
        form.addRow("Заголовок", self.title)
        form.addRow("Дата", self.date)
        form.addRow("Тетрадь", self.notebook)
        form.addRow("Страницы", self.pages)
        form.addRow("Теги", self.tags)
        form.addRow("Кратко", self.summary)

    def fill(self, entry: Entry) -> None:
        """Show an entry; what is set here is not an edit of a person."""
        blockers = [QSignalBlocker(w) for w in (self.notebook, self.summary, self.tags)]
        self.title.setText(entry.title)
        self.date.setText(entry.date.isoformat() if entry.date else "")
        self._mark(self.date, False)
        self.notebook.clear()
        names = self._navigation.notebooks
        self.notebook.addItems(
            names if entry.notebook in names else [*names, entry.notebook]
        )
        self.notebook.setCurrentText(entry.notebook)
        self.pages.setText(pages_line(entry.pages))
        self._mark(self.pages, False)
        self.tags.set_words(self._navigation.tags_of_journal)
        self.tags.set_values(entry.tags)
        self.summary.setPlainText(entry.summary)
        for blocker in blockers:
            blocker.unblock()

    def _date_edited(self, text: str) -> None:
        value = parse_date(text)
        self._mark(self.date, value is False)
        if value is not False:
            self._model.edit(date=value)

    def _pages_edited(self, text: str) -> None:
        value = parse_pages(text)
        self._mark(self.pages, value is None)
        if value is not None:
            self._model.edit(pages=value)

    @staticmethod
    def _mark(field: QLineEdit, invalid: bool) -> None:
        field.setProperty("invalid", invalid)
        theme.repolish(field)


class ReviewView(QWidget):
    back_requested = Signal()
    attempts_requested = Signal(str)  # what the model was told and answered

    def __init__(
        self,
        model: ReviewModel,
        journal: JournalModel,
        navigation: NavigationModel,
        thumbnails: Thumbnails,
        html_view: Callable[[], QWidget],
        providers: Callable[[], list[str]],
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.model = model
        self._journal = journal
        self._providers = providers

        back = QPushButton(theme.icon("arrow-left"), "Назад")
        back.setProperty("flat", "true")
        back.clicked.connect(self.leave)
        self._position = QLabel()
        self._position.setProperty("role", "heading")
        self._name = QLabel()
        self._name.setProperty("role", "muted")
        self._attempt = QToolButton()
        self._attempt.setAutoRaise(True)
        self._attempt.setIcon(theme.icon("text-box-search-outline"))
        self._attempt.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self._attempt.setToolTip("Ответ модели: что ей сказали, что она ответила")
        self._attempt.clicked.connect(self._attempts_clicked)
        top = QHBoxLayout()
        top.setContentsMargins(10, 8, 14, 8)
        top.addWidget(back)
        top.addSpacing(8)
        top.addWidget(self._position)
        top.addSpacing(10)
        top.addWidget(self._name, 1)
        top.addWidget(self._attempt)
        top_bar = QWidget()
        top_bar.setProperty("bar", "header")
        top_bar.setLayout(top)

        self.pages = PageViewer(thumbnails.image, PAGE_SIZE)
        thumbnails.ready.connect(self.pages.picture_ready)
        self.editor = MarkdownEditor()
        self.editor.edited.connect(self._body_edited)
        self._preview = html_view()
        self._text_stack = QStackedWidget()
        self._text_stack.addWidget(self.editor)
        self._text_stack.addWidget(self._preview)
        self._mode = QPushButton("Просмотр")
        self._mode.setToolTip("Код / Просмотр (Ctrl+Shift+V)")
        self._mode.setCheckable(True)
        self._mode.toggled.connect(self._show_preview)
        self.metadata = _Metadata(model, navigation)
        self._doubts = QLabel()
        self._doubts.setProperty("role", "doubts")
        previous = QToolButton()
        previous.setIcon(theme.icon("chevron-up"))
        previous.setToolTip("Предыдущее сомнение (Shift+F8)")
        previous.clicked.connect(self._previous_doubt)
        following = QToolButton()
        following.setIcon(theme.icon("chevron-down"))
        following.setToolTip("Следующее сомнение (F8)")
        following.clicked.connect(self._next_doubt)
        corner = QWidget()
        corner_layout = QHBoxLayout(corner)
        corner_layout.setContentsMargins(0, 0, 6, 0)
        corner_layout.addWidget(self._doubts)
        corner_layout.addWidget(previous)
        corner_layout.addWidget(following)
        corner_layout.addWidget(self._mode)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self._text_stack, "Текст")
        self.tabs.addTab(self.metadata, "Метаданные")
        self.tabs.setCornerWidget(corner, Qt.TopRightCorner)
        self._splitter = QSplitter(Qt.Horizontal)
        self._splitter.addWidget(self.pages)
        self._splitter.addWidget(self.tabs)
        self._splitter.setSizes([560, 640])
        state = settings.splitter_state(SPLITTER)
        if state is not None:
            self._splitter.restoreState(state)
        self._splitter.splitterMoved.connect(
            lambda *_: settings.set_splitter_state(SPLITTER, self._splitter.saveState())
        )

        self._redigitize = QPushButton(theme.icon("refresh"), "Распознать заново")
        self._redigitize.setProperty("menu", "true")
        self._redigitize_menu = QMenu(self)
        self._redigitize_menu.aboutToShow.connect(self._fill_redigitize)
        self._redigitize.setMenu(self._redigitize_menu)
        trash = QPushButton(theme.icon("trash-can-outline"), "В корзину")
        trash.clicked.connect(self._trash)
        self._waiting = QLabel("Модель читает страницы заново…")
        self._waiting.setProperty("role", "muted")
        self._save = QPushButton("Сохранить черновик")
        self._save.setToolTip("Ctrl+S")
        self._save.clicked.connect(model.save)
        self.accept_button = QPushButton()
        self.accept_button.setProperty("accent", "true")
        self.accept_button.clicked.connect(model.accept)
        bottom = QHBoxLayout()
        bottom.setContentsMargins(12, 8, 12, 8)
        bottom.addWidget(self._redigitize)
        bottom.addWidget(trash)
        bottom.addSpacing(10)
        bottom.addWidget(self._waiting)
        bottom.addStretch(1)
        bottom.addWidget(self._save)
        bottom.addWidget(self.accept_button)
        bottom_bar = QWidget()
        bottom_bar.setProperty("bar", "footer")
        bottom_bar.setLayout(bottom)

        work = QWidget()
        work_layout = QVBoxLayout(work)
        work_layout.setContentsMargins(0, 0, 0, 0)
        work_layout.setSpacing(0)
        work_layout.addWidget(top_bar)
        work_layout.addWidget(self._splitter, 1)
        work_layout.addWidget(bottom_bar)
        done = QWidget()
        done_layout = QVBoxLayout(done)
        done_label = QLabel("Всё проверено ✓")
        done_label.setProperty("role", "title")
        done_label.setAlignment(Qt.AlignCenter)
        hint = QLabel(
            "Черновиков нет: новые появятся, когда модель прочтёт фото инбокса."
        )
        hint.setProperty("role", "muted")
        hint.setAlignment(Qt.AlignCenter)
        to_entries = QPushButton("К записям")
        to_entries.clicked.connect(self.back_requested)
        done_layout.addStretch(1)
        done_layout.addWidget(done_label)
        done_layout.addWidget(hint)
        done_layout.addWidget(to_entries, 0, Qt.AlignCenter)
        done_layout.addStretch(1)
        self._stack = QStackedWidget()
        self._stack.addWidget(done)
        self._stack.addWidget(work)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._stack)

        for keys, slot in (
            (QKeySequence(Qt.CTRL | Qt.Key_Return), model.accept),
            (QKeySequence(Qt.CTRL | Qt.Key_Enter), model.accept),
            (QKeySequence.Save, model.save),
            (QKeySequence(Qt.CTRL | Qt.SHIFT | Qt.Key_V), self._mode.toggle),
            (QKeySequence(Qt.Key_F8), self._next_doubt),
            (QKeySequence(Qt.SHIFT | Qt.Key_F8), self._previous_doubt),
        ):
            shortcut = QShortcut(keys, self)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(slot)

        model.opened.connect(self._opened)
        model.counted.connect(self._show_position)
        model.edited.connect(self._edited)
        model.proposed.connect(self._proposed)
        model.redigitize_failed.connect(self._redigitize_failed)
        self._opened()

    def leave(self) -> None:
        """Back to the entries; unsaved changes are asked about first."""
        if self.model.dirty:
            answer = QMessageBox.question(
                self,
                "Изменения не сохранены",
                "Сохранить изменения записи?",
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            )
            if answer == QMessageBox.Cancel:
                return
            if answer == QMessageBox.Save:
                self.model.save()
        self.back_requested.emit()

    def _opened(self) -> None:
        entry = self.model.entry
        self._stack.setCurrentIndex(1 if entry else 0)
        if entry is None:
            return
        self._show_position()
        self.accept_button.setText(
            "✓ Принять  Ctrl+↵" if self.model.drafts else "✓ Сохранить  Ctrl+↵"
        )
        self._save.setVisible(self.model.drafts)
        attempt = self.model.attempt()
        self._attempt.setText(_attempt_text(attempt) if attempt else "")
        self._attempt.setVisible(attempt is not None)
        self.pages.set_pages(
            [self._journal.journal.page_path(entry.id, i) for i in entry.images]
        )
        self._redigitize.setEnabled(bool(entry.images))
        self.editor.set_text(entry.body)
        self.metadata.fill(entry)
        self.tabs.setCurrentIndex(0)
        self._edited()
        self.editor.setFocus()
        if self.editor.doubt_count():
            self.editor.next_doubt()

    def _attempts_clicked(self) -> None:
        if self.model.entry is not None:
            self.attempts_requested.emit(self.model.entry.id)

    def _show_position(self) -> None:
        self._position.setText(
            f"Проверка {self.model.position} из {self.model.count}"
            if self.model.drafts
            else "Правка записи"
        )

    def _edited(self) -> None:
        entry = self.model.entry
        if entry is None:
            return
        self._name.setText(entry.title or "Без названия")
        count = self.editor.doubt_count()
        self._doubts.setText(f"⚠ {count}" if count else "")
        self._save.setEnabled(self.model.dirty)
        self._waiting.setVisible(self.model.waiting)
        if self._mode.isChecked():
            self._show_preview(True)

    def _body_edited(self, text: str) -> None:
        self.model.edit(body=text)

    def _show_preview(self, on: bool) -> None:
        if on and self.model.entry is not None:
            self._preview.show_page(
                render(self.model.entry.body, mermaid=mermaid_script())
            )
        self._mode.setText("Код" if on else "Просмотр")
        self._text_stack.setCurrentIndex(1 if on else 0)

    def _next_doubt(self) -> None:
        self._mode.setChecked(False)
        self.tabs.setCurrentIndex(0)
        self.editor.setFocus()
        self.editor.next_doubt()

    def _previous_doubt(self) -> None:
        self._mode.setChecked(False)
        self.tabs.setCurrentIndex(0)
        self.editor.setFocus()
        self.editor.previous_doubt()

    def _fill_redigitize(self) -> None:
        menu = self._redigitize_menu
        menu.clear()
        menu.addAction("Той же моделью", lambda: self.model.redigitize())
        names = self._providers()
        if names:
            menu.addSection("Модель")
            for name in names:
                menu.addAction(name, lambda n=name: self.model.redigitize(n))
        menu.addSeparator()
        menu.addAction("С подсказкой…", self._redigitize_with_hint)

    def _redigitize_with_hint(self) -> None:
        hint, ok = QInputDialog.getMultiLineText(
            self,
            "Распознать заново",
            "Подсказка модели (например: «таблица в два столбца, второй — ток в мкА»):",
        )
        if ok and hint.strip():
            self.model.redigitize(hint=hint.strip())

    def _proposed(self, proposal: Entry) -> None:
        if self.model.entry is None:
            return
        dialog = ProposalDialog(self.model.entry, proposal, self)
        if dialog.exec():
            self.model.take(proposal)
            self.editor.set_text(proposal.body)
            self.metadata.fill(self.model.entry)
            self._edited()

    def _redigitize_failed(self, message: str) -> None:
        QMessageBox.warning(self, "Распознать не удалось", message)

    def _trash(self) -> None:
        answer = QMessageBox.question(
            self,
            "В корзину",
            "Убрать запись в корзину журнала? Её папка останется в .trash/.",
        )
        if answer == QMessageBox.Yes:
            self.model.trash()


def _attempt_text(attempt) -> str:
    parts = [attempt.model]
    if attempt.seconds is not None:
        parts.append(f"{attempt.seconds:.0f} с")
    tokens = (attempt.tokens_in or 0) + (attempt.tokens_out or 0)
    if tokens:
        parts.append(
            f"{tokens / 1000:.1f}k ток." if tokens >= 1000 else f"{tokens} ток."
        )
    return " · ".join(parts)
