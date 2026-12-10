"""The review, the main screen: the photographed pages on the left, what the model read on
the right to correct — its doubts lit, F8 to the next — and the metadata it filled in.
Above them, what the model found of the pages: one missing after them or before them,
another order of them, a reading out of date. Accept (Ctrl+Enter) keeps the entry and
opens the next draft."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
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
from thzlab_core.domain.digitized import DigitizedEntry, ReadingNotes, page_date
from thzlab_core.domain.entry import Entry, normalize_label

from thzlab_gui import settings, theme
from thzlab_gui.models.entries import long_date
from thzlab_gui.models.journal import JournalModel
from thzlab_gui.models.navigation import NavigationModel
from thzlab_gui.models.review import ReviewModel
from thzlab_gui.models.thumbnails import PAGE_SIZE, Thumbnails
from thzlab_gui.render import mermaid_script, render
from thzlab_gui.views.photo_picker import choose_pages
from thzlab_gui.views.proposal import ProposalDialog
from thzlab_gui.widgets.chips import ChipInput
from thzlab_gui.widgets.image_viewer import PageViewer
from thzlab_gui.widgets.markdown_editor import MarkdownEditor

SPLITTER = "review"
NO_DATE = "без даты"
DATE_TIP = "Дата, написанная на странице. Поправить — на вкладке «Метаданные»."
NO_DATE_TIP = (
    "Модель не нашла даты этой записи. Текст в начале фото до первой даты — обычно\n"
    "продолжение записи с предыдущей страницы: «Присоединить к…» внизу добавит его к ней.\n"
    "Дату можно и вписать на вкладке «Метаданные»."
)
JOIN_TIP = (
    "Продолжение другой записи: фото и текст этого черновика добавятся к ней,\n"
    "она прочтётся заново со всеми страницами, а черновик уйдёт в корзину журнала."
)
NO_CANDIDATES = "Нет записей, снятых в те же дни"
NEW_TAG = "Такого тега в журнале ещё нет: он появится, когда вы примете запись."
STALE = (
    "Страницы менялись после того, как модель их прочла (добавлены, убраны или "
    "переставлены): распознайте заново, чтобы она прочла их все по порядку."
)
BEGINS_BEFORE = "Начало этой записи — на странице раньше этих фото."
GOES_ON = "Запись обрывается на последнем фото: похоже, нужна следующая страница."


@dataclass(frozen=True)
class Note:
    """One thing the model found of the pages, and the button that sees to it."""

    kind: str  # which of the view's actions the button does
    text: str
    action: str


def notes_for(entry: Entry, said: ReadingNotes, may_join: bool) -> list[Note]:
    """What to tell a person of the model's last reading, the most pressing first."""
    found = []
    if said.stale:
        found.append(Note("stale", STALE, "Распознать заново"))
    if said.order:
        numbers = ", ".join(str(entry.images.index(page) + 1) for page in said.order)
        found.append(
            Note(
                "order",
                f"Модель считает, что страницы идут так: {numbers}; "
                "текст она прочла в этом порядке.",
                "Переставить",
            )
        )
    if said.begins_before and may_join:
        found.append(Note("begins_before", BEGINS_BEFORE, "Присоединить к…"))
    if said.goes_on:
        found.append(Note("goes_on", GOES_ON, "Добавить страницы…"))
    return found


def parse_date(text: str) -> date | None | bool:
    """A date, None for an empty field, False when it is not one."""
    text = text.strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return False


def date_text(day: date | None) -> str:
    return long_date(day) if day else NO_DATE


def found_text(entry: Entry, found: Sequence[DigitizedEntry]) -> tuple[str, str]:
    """Which of the entries found on the same photos this one is, and all of them by
    date, for its tooltip; nothing when the photos held this one alone."""
    if len(found) < 2:
        return "", ""
    place = None
    lines = ["На этих фото модель нашла записи:"]
    for number, read in enumerate(found, 1):
        day = page_date(read.date)
        this = place is None and day == entry.date
        if this:
            place = number
        lines.append(f"{'▸' if this else '   '} {date_text(day)} — {read.title}")
    label = (
        f"{place} из {len(found)} на этих фото"
        if place
        else f"записей на этих фото: {len(found)}"
    )
    return label, "\n".join(lines)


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
        self.tags = ChipInput(normalize_label, "true", "тег, Enter")
        self.tags.changed.connect(self._tags_edited)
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
        form.addRow("Теги", self.tags)
        form.addRow("Кратко", self.summary)

    def fill(self, entry: Entry) -> None:
        """Show an entry; what is set here is not an edit of a person."""
        blockers = [QSignalBlocker(w) for w in (self.summary, self.tags)]
        self.title.setText(entry.title)
        self.date.setText(entry.date.isoformat() if entry.date else "")
        self._mark(self.date, False)
        self.tags.set_words(self._navigation.tags_of_journal)
        self.tags.set_values(entry.tags)
        self.tags.mark(self._model.new_tags(), NEW_TAG)
        self.summary.setPlainText(entry.summary)
        for blocker in blockers:
            blocker.unblock()

    def _tags_edited(self, tags: tuple[str, ...]) -> None:
        self._model.edit(tags=tags)
        self.tags.mark(self._model.new_tags(), NEW_TAG)

    def _date_edited(self, text: str) -> None:
        value = parse_date(text)
        self._mark(self.date, value is False)
        if value is not False:
            self._model.edit(date=value)

    @staticmethod
    def _mark(field: QLineEdit, invalid: bool) -> None:
        field.setProperty("invalid", invalid)
        theme.repolish(field)


class _Notes(QWidget):
    """What the model found of the pages, a row each with its button."""

    acted = Signal(str)  # the note's kind

    def __init__(self):
        super().__init__()
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(12, 8, 12, 0)
        self._layout.setSpacing(6)
        self.shown: list[Note] = []
        self.buttons: dict[str, QPushButton] = {}
        self.hide()

    def show_notes(self, notes: list[Note]) -> None:
        if notes == self.shown:
            return
        while self._layout.count():
            row = self._layout.takeAt(0).widget()
            row.hide()
            row.deleteLater()
        self.shown, self.buttons = notes, {}
        for note in notes:
            label = QLabel(note.text)
            label.setWordWrap(True)
            label.setProperty("banner", "draft")
            button = QPushButton(note.action)
            button.clicked.connect(lambda _=False, k=note.kind: self.acted.emit(k))
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            line.addWidget(label, 1)
            line.addWidget(button)
            self._layout.addWidget(row)
            self.buttons[note.kind] = button
        self.setVisible(bool(notes))


class ReviewView(QWidget):
    back_requested = Signal()
    attempts_requested = Signal(str)  # what the model was told and answered
    page_removed = Signal(bool)  # whether the photo went back to the inbox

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
        self._thumbnails = thumbnails
        self._providers = providers
        self._found_entries: tuple[DigitizedEntry, ...] = ()

        back = QPushButton(theme.icon("arrow-left"), "Назад")
        back.setProperty("flat", "true")
        back.clicked.connect(self.leave)
        self._position = QLabel()
        self._position.setProperty("role", "heading")
        self._date = QToolButton()
        self._date.setAutoRaise(True)
        self._date.setIcon(theme.icon("calendar-month-outline"))
        self._date.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self._date.setProperty("date", "set")
        self._date.clicked.connect(self._date_clicked)
        self._found = QLabel()
        self._found.setProperty("role", "muted")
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
        top.addWidget(self._date)
        top.addWidget(self._found)
        top.addSpacing(10)
        top.addWidget(self._name, 1)
        top.addWidget(self._attempt)
        top_bar = QWidget()
        top_bar.setProperty("bar", "header")
        top_bar.setLayout(top)

        self.pages = PageViewer(thumbnails.image, PAGE_SIZE)
        self.pages.set_editable(True)
        self.pages.moved.connect(model.move_page)
        self.pages.rotated.connect(model.rotate_page)
        self.pages.removed.connect(self._remove_page)
        self.pages.add_requested.connect(self._add_pages)
        thumbnails.ready.connect(self.pages.picture_ready)
        self.notes = _Notes()
        self._note_actions = {
            "stale": lambda: self.model.redigitize(),
            "order": lambda: self.model.order_pages(self.model.notes().order),
            "begins_before": lambda: self._join.showMenu(),
            "goes_on": self._add_pages,
        }
        self.notes.acted.connect(lambda kind: self._note_actions[kind]())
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
        self._join = QPushButton(theme.icon("link-variant"), "Присоединить к…")
        self._join.setProperty("menu", "true")
        self._join.setToolTip(JOIN_TIP)
        self._join_menu = QMenu(self)
        self._join_menu.aboutToShow.connect(self._fill_join)
        self._join.setMenu(self._join_menu)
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
        bottom.addWidget(self._join)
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
        work_layout.addWidget(self.notes)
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
        model.pages_changed.connect(self._pages_changed)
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
        self._show_attempt()
        self._show_pages(entry)
        self.editor.set_text(entry.body)
        self.metadata.fill(entry)
        self.tabs.setCurrentIndex(0)
        self._edited()
        self.editor.setFocus()
        if self.editor.doubt_count():
            self.editor.next_doubt()

    def _show_attempt(self) -> None:
        """The model's last reading of the pages, and the entries it found on them."""
        attempt = self.model.attempt()
        self._attempt.setText(_attempt_text(attempt) if attempt else "")
        self._attempt.setVisible(attempt is not None)
        self._found_entries = self.model.found()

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
        self._show_date(entry)
        count = self.editor.doubt_count()
        self._doubts.setText(f"⚠ {count}" if count else "")
        self._save.setEnabled(self.model.dirty)
        self._join.setVisible(self.model.may_join)
        self.notes.show_notes(notes_for(entry, self.model.notes(), self.model.may_join))
        self._waiting.setVisible(self.model.waiting)
        if self._mode.isChecked():
            self._show_preview(True)

    def _show_date(self, entry: Entry) -> None:
        """The entry's date as written on the page, and which of the entries on its
        photos it is: one photo may hold several dates."""
        self._date.setText(date_text(entry.date))
        self._date.setToolTip(DATE_TIP if entry.date else NO_DATE_TIP)
        state = "set" if entry.date else "none"
        if self._date.property("date") != state:
            self._date.setProperty("date", state)
            theme.repolish(self._date)
        label, tip = found_text(entry, self._found_entries)
        self._found.setText(label)
        self._found.setToolTip(tip)
        self._found.setVisible(bool(label))

    def _date_clicked(self) -> None:
        self.tabs.setCurrentWidget(self.metadata)
        self.metadata.date.setFocus()
        self.metadata.date.selectAll()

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
        menu.addAction("Добавить страницы и распознать…", self._add_pages)

    def _show_pages(self, entry: Entry) -> None:
        self.pages.set_pages(
            [self._journal.journal.page_path(entry.id, i) for i in entry.images],
            [entry.rotation(i) for i in entry.images],
        )
        self._redigitize.setEnabled(bool(entry.images))

    def _pages_changed(self) -> None:
        self._show_pages(self.model.entry)
        self._edited()

    def _add_pages(self) -> None:
        """Photos chosen (of the inbox or from disk) to be the entry's last pages; the
        pages are read again."""
        paths = choose_pages(self, self.model.inbox(), self._thumbnails)
        if paths and not self.model.add_pages(paths):
            QMessageBox.information(
                self, "Добавить фото", "У записи уже есть эти фото."
            )

    def _remove_page(self, index: int) -> None:
        """A photo the model gave the entry by mistake out of it; its text stays until
        the pages left are read again (the note says so)."""
        self.page_removed.emit(self.model.remove_page(index))

    def _fill_join(self) -> None:
        menu = self._join_menu
        menu.clear()
        candidates = self.model.join_candidates()
        if not candidates:
            menu.addAction(NO_CANDIDATES).setEnabled(False)
            return
        menu.addSection("Продолжение записи")
        for summary in candidates:
            menu.addAction(
                f"{date_text(summary.date)} — {summary.title or 'Без названия'}",
                lambda i=summary.id: self.model.join(i),
            )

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
        self._show_attempt()  # the pages were read again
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
