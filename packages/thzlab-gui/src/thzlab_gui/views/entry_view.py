"""One entry to read: its title, date and tags (a click searches by them), what is
attached to it, then its text as a document, its original pages, both side by side, or
its reports.

Folders and files dropped on it are attached; photos among them become its last pages
(it is read again over all of them) or go to the inbox, as a person answers.
"""

from __future__ import annotations

import enum
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from thzlab_core.application.errors import EntryNotFound
from thzlab_core.domain.entry import Entry, Status

from thzlab_gui import theme
from thzlab_gui.models.entries import short_date
from thzlab_gui.models.journal import JournalModel
from thzlab_gui.models.search import SearchModel
from thzlab_gui.models.thumbnails import PAGE_SIZE, Thumbnails
from thzlab_gui.render import mermaid_script, render
from thzlab_gui.views.attachments_view import AttachmentsBar
from thzlab_gui.views.photo_picker import choose_pages
from thzlab_gui.views.report_view import ReportView, reports_of
from thzlab_gui.widgets.chips import ChipRow
from thzlab_gui.widgets.drops import local_paths, pass_drops
from thzlab_gui.widgets.image_viewer import PageViewer

TEXT_TAB, ORIGINAL_TAB, SIDE_TAB, REPORTS_TAB = 0, 1, 2, 3
NAMES_SHOWN = 3  # of what is dragged over the entry


@dataclass(frozen=True)
class Banner:
    """What the entry's status asks of a person, above its text."""

    kind: str  # the label's look
    text: str
    action: str  # the button's text, "" for none
    action_key: str  # which of the view's requests the button sends


BANNERS = {
    Status.DRAFT: Banner(
        "draft", "Черновик: проверьте текст рядом с фото", "Проверить", "review"
    ),
    Status.FAILED: Banner(
        "failed", "Распознать не удалось: {error}", "Повторить", "retry"
    ),
}
READING = Banner("digitizing", "Модель читает страницы…", "", "")
# Digitizing, but nobody reads it: the program was closed while the model read
INTERRUPTED = Banner(
    "failed", "Распознавание прервалось, страницы не прочитаны", "Распознать", "retry"
)


def banner_for(entry: Entry, waiting: bool) -> Banner | None:
    if entry.status is Status.DIGITIZING:
        return READING if waiting else INTERRUPTED
    return BANNERS.get(entry.status)


class Destination(enum.Enum):
    """Where photos dropped on an entry go."""

    PAGES = "pages"  # its last pages
    INBOX = "inbox"


def drop_hint(photos: list, others: list) -> str:
    """What a drop on the entry will do, told while it is dragged over."""
    parts = []
    if others:
        names = [path.name for path in others]
        more = len(names) - NAMES_SHOWN
        parts.append(
            "прикрепить к записи: "
            + ", ".join(names[:NAMES_SHOWN])
            + (f" и ещё {more}" if more > 0 else "")
        )
    if photos:
        parts.append(f"фото ({len(photos)}) — страницами записи или в инбокс")
    return "Отпустите: " + "  ·  ".join(parts)


def photos_destination(parent: QWidget, count: int, title: str) -> Destination | None:
    """Asks where photos dropped on an entry go; None: nowhere."""
    box = QMessageBox(
        QMessageBox.Question,
        "Фото на запись",
        f"Фото: {count}. Добавить их страницами записи «{title}»?\n\n"
        "Страницы встанут после её страниц, и запись прочтётся заново со всеми.\n"
        "Новая дата на них станет отдельным черновиком.",
        parent=parent,
    )
    pages = box.addButton("Страницами записи", QMessageBox.AcceptRole)
    inbox = box.addButton("В инбокс", QMessageBox.ActionRole)
    box.addButton(QMessageBox.Cancel)
    box.setDefaultButton(pages)
    box.exec()
    if box.clickedButton() is pages:
        return Destination.PAGES
    if box.clickedButton() is inbox:
        return Destination.INBOX
    return None


class EntryView(QWidget):
    token_clicked = Signal(str)
    edit_requested = Signal(str)
    review_requested = Signal(str)
    retry_requested = Signal(str)
    redigitize_requested = Signal(str)
    delete_requested = Signal(str)
    attempts_requested = Signal(str)  # what the model was told and answered
    photos_dropped = Signal(list)  # Paths of photos dropped on it, for the inbox
    pages_dropped = Signal(str, list)  # entry id, Paths of photos to be its pages
    page_removed = Signal(bool)  # whether the photo went back to the inbox
    # Photos dropped: asked where they go once the drop is over (queued), since the
    # program they were dragged from waits for the drop to end (Explorer stands still)
    _photos_landed = Signal(object, list)  # the Entry, Paths

    def __init__(
        self,
        journal: JournalModel,
        search: SearchModel,
        thumbnails: Thumbnails,
        html_view: Callable[[], QWidget],
        waiting: Callable[[str], bool],
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._journal = journal
        self._search = search
        self._thumbnails = thumbnails
        self._waiting = waiting
        self.entry: Entry | None = None
        self._banner_actions = {
            "review": self.review_requested,
            "retry": self.retry_requested,
        }

        self._title = QLabel()
        self._title.setProperty("role", "title")
        self._title.setWordWrap(True)
        self._title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._meta = QLabel()
        self._meta.setProperty("role", "muted")
        self._chips = ChipRow()
        self._chips.clicked.connect(self.token_clicked)
        self.attachments = AttachmentsBar(journal)
        self.attachments.report_requested.connect(self.show_report)
        edit = QToolButton()
        edit.setIcon(theme.icon("pencil-outline"))
        edit.setToolTip("Править (E)")
        edit.clicked.connect(lambda: self._send(self.edit_requested))
        self._more = QToolButton()
        self._more.setIcon(theme.icon("dots-horizontal"))
        self._more.setToolTip("Ещё")
        self._more.setPopupMode(QToolButton.InstantPopup)
        self._menu = QMenu(self)
        self._menu.aboutToShow.connect(self._fill_menu)
        self._more.setMenu(self._menu)

        self._banner = QLabel()
        self._banner.setWordWrap(True)
        self._banner_button = QPushButton()
        self._banner_button.clicked.connect(self._banner_clicked)
        self._banner_answer = QPushButton("Ответ модели")
        self._banner_answer.setToolTip("Что модели сказали и что она ответила")
        self._banner_answer.clicked.connect(lambda: self._send(self.attempts_requested))
        banner_row = QHBoxLayout()
        banner_row.addWidget(self._banner, 1)
        banner_row.addWidget(self._banner_answer)
        banner_row.addWidget(self._banner_button)
        self._banner_box = QWidget()
        self._banner_box.setLayout(banner_row)
        banner_row.setContentsMargins(0, 0, 0, 0)

        top = QHBoxLayout()
        top.addWidget(self._title, 1)
        top.addWidget(edit, 0, Qt.AlignTop)
        top.addWidget(self._more, 0, Qt.AlignTop)
        header = QVBoxLayout()
        header.setContentsMargins(18, 14, 18, 8)
        header.setSpacing(6)
        header.addLayout(top)
        header.addWidget(self._meta)
        header.addWidget(self._chips)
        header.addWidget(self.attachments)
        self.drop_hint = QLabel()
        self.drop_hint.setWordWrap(True)
        self.drop_hint.setProperty("banner", "drop")
        self.drop_hint.hide()
        header.addWidget(self.drop_hint)
        header.addWidget(self._banner_box)

        self._text = html_view()
        self._original = PageViewer(thumbnails.image, PAGE_SIZE)
        self._side_text = html_view()
        self._side_original = PageViewer(thumbnails.image, PAGE_SIZE)
        side = QSplitter(Qt.Horizontal)
        side.addWidget(self._side_original)
        side.addWidget(self._side_text)
        side.setSizes([500, 500])
        for viewer in (self._original, self._side_original):
            thumbnails.ready.connect(viewer.picture_ready)
            viewer.moved.connect(self._move_page)
            viewer.removed.connect(self._remove_page)
            viewer.add_requested.connect(self._add_pages)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self._text, "Текст")
        self.tabs.addTab(self._original, "Оригинал")
        self.tabs.addTab(side, "Рядом")
        self.reports = ReportView()
        self.tabs.addTab(self.reports, "Отчёты")
        self.setAcceptDrops(True)
        self._photos_landed.connect(self._place_photos, Qt.QueuedConnection)
        for view in (
            self._text,
            self._side_text,
            self._original,
            self._side_original,
            self.reports,
        ):
            pass_drops(view)

        page = QWidget()
        page.setProperty("surface", "base")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(header)
        layout.addWidget(self.tabs, 1)
        self._none = QLabel("Выберите запись слева")
        self._none.setProperty("role", "empty")
        self._none.setAlignment(Qt.AlignCenter)
        self._stack = QStackedWidget()
        self._stack.addWidget(self._none)
        self._stack.addWidget(page)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._stack)

        for keys, slot in (
            (QKeySequence(Qt.Key_Space), self.toggle_original),
            (QKeySequence(Qt.Key_E), lambda: self._send(self.edit_requested)),
        ):
            shortcut = QShortcut(keys, self)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(slot)
        search.changed.connect(self._render)

    def show_entry(self, entry_id: str | None) -> None:
        try:
            self.entry = self._journal.journal.entry(entry_id) if entry_id else None
        except EntryNotFound:
            self.entry = None
        self._stack.setCurrentIndex(1 if self.entry else 0)
        if self.entry is None:
            return
        entry = self.entry
        self._title.setText(entry.title or "Без названия")
        parts = [short_date(entry.day)]
        if entry.doubts:
            parts.append(f"⚠ сомнений: {len(entry.doubts)}")
        self._meta.setText("  ·  ".join(parts))
        self._chips.show_chips([(f"#{t}", f"#{t}", "true") for t in entry.tags])
        self._show_banner(entry)
        attachments = self._journal.journal.attachments(entry)
        self.attachments.show_attachments(entry.id, attachments)
        reports = reports_of(attachments)
        self.reports.show_reports(reports)
        self.tabs.setTabText(REPORTS_TAB, f"Отчёты ({len(reports)})")
        self.tabs.setTabVisible(REPORTS_TAB, bool(reports))
        pages = [self._journal.journal.page_path(entry.id, i) for i in entry.images]
        for viewer in (self._original, self._side_original):
            viewer.set_pages(pages)
            # Not while the model reads them: it gives the entries it finds their pages
            viewer.set_editable(entry.status is not Status.DIGITIZING)
        self._render()

    def refresh(self) -> None:
        self.show_entry(self.entry.id if self.entry else None)

    # Dropped on the entry

    def dragEnterEvent(self, event) -> None:
        photos, others = self._sorted(event)
        if not photos and not others:
            event.ignore()  # no entry shown: the window's
            return
        event.acceptProposedAction()
        self.drop_hint.setText(drop_hint(photos, others))
        self.drop_hint.show()

    def dragMoveEvent(self, event) -> None:
        event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:
        self.drop_hint.hide()

    def dropEvent(self, event) -> None:
        self.drop_hint.hide()
        photos, others = self._sorted(event)
        if not photos and not others:
            event.ignore()
            return
        event.acceptProposedAction()
        entry = self.entry
        if others:
            self.attachments.attach(others)
        if photos:
            self._photos_landed.emit(entry, photos)

    def _move_page(self, index: int, to: int) -> None:
        """A page moved earlier or later; read the entry again to have the model read
        them so."""
        if self.entry is not None:
            self._journal.move_page(self.entry.id, index, to)

    def _remove_page(self, index: int) -> None:
        """A page out of the entry; its text stays (read it again to have the model
        read the pages left)."""
        if self.entry is not None:
            self.page_removed.emit(self._journal.remove_page(self.entry.id, index))

    def _add_pages(self) -> None:
        """Photos chosen, of the inbox or from disk, to be the entry's last pages."""
        if self.entry is None:
            return
        paths = choose_pages(self, self._journal.journal.inbox(), self._thumbnails)
        if paths:
            self.pages_dropped.emit(self.entry.id, paths)

    def _place_photos(self, entry: Entry, photos: list) -> None:
        where = photos_destination(self, len(photos), entry.title or "Без названия")
        if where is Destination.PAGES:
            self.pages_dropped.emit(entry.id, photos)
        elif where is Destination.INBOX:
            self.photos_dropped.emit(photos)

    def _sorted(self, event) -> tuple[list, list]:
        """Photos and what to attach, when an entry is shown to attach it to."""
        if self.entry is None:
            return [], []
        return self._journal.journal.sort_dropped(local_paths(event.mimeData()))

    def show_report(self, path) -> None:
        self.reports.show_report(path)
        self.tabs.setCurrentIndex(REPORTS_TAB)

    def toggle_original(self) -> None:
        self.tabs.setCurrentIndex(
            ORIGINAL_TAB if self.tabs.currentIndex() != ORIGINAL_TAB else TEXT_TAB
        )

    def _render(self) -> None:
        if self.entry is None:
            return
        page = render(
            self.entry.body, marks=self._search.marks(), mermaid=mermaid_script()
        )
        self._text.show_page(page)
        self._side_text.show_page(page)

    def _show_banner(self, entry: Entry) -> None:
        banner = banner_for(entry, self._waiting(entry.id))
        self._banner_box.setVisible(banner is not None)
        if banner is None:
            return
        attempts = self._journal.journal.attempts(entry.id)
        error = attempts[-1].error if attempts and attempts[-1].error else ""
        self._banner.setText(banner.text.format(error=error))
        self._banner.setProperty("banner", banner.kind)
        theme.repolish(self._banner)
        self._banner_button.setText(banner.action)
        self._banner_button.setVisible(bool(banner.action))
        self._banner_answer.setVisible(entry.status is Status.FAILED and bool(attempts))

    def _banner_clicked(self) -> None:
        if self.entry is None:
            return
        banner = banner_for(self.entry, self._waiting(self.entry.id))
        if banner is not None and banner.action_key:
            self._send(self._banner_actions[banner.action_key])

    def _send(self, signal) -> None:
        if self.entry is not None:
            signal.emit(self.entry.id)

    def _fill_menu(self) -> None:
        menu = self._menu
        menu.clear()
        if self.entry is None:
            return
        entry_id = self.entry.id
        menu.addAction(
            theme.icon("pencil-outline"),
            "Править",
            lambda: self._send(self.edit_requested),
        )
        if self.entry.images:
            menu.addAction(
                theme.icon("refresh"),
                "Распознать заново…",
                lambda: self._send(self.redigitize_requested),
            )
        if self._journal.journal.attempts(entry_id):
            menu.addAction(
                theme.icon("text-box-search-outline"),
                "Ответы модели…",
                lambda: self._send(self.attempts_requested),
            )
        history = menu.addMenu(theme.icon("history"), "История версий")
        versions = self._journal.journal.history(entry_id)
        history.setEnabled(bool(versions))
        for version in versions:
            history.addAction(
                f"{version.saved_at:%Y-%m-%d %H:%M}",
                lambda v=version.name: self._restore(entry_id, v),
            )
        menu.addSeparator()
        menu.addAction(
            theme.icon("folder-outline"),
            "Показать папку",
            lambda: QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(self._journal.journal.entry_dir(entry_id)))
            ),
        )
        menu.addAction(
            theme.icon("content-copy"),
            "Скопировать Markdown",
            lambda: QGuiApplication.clipboard().setText(self.entry.body),
        )
        menu.addSeparator()
        menu.addAction(
            theme.icon("trash-can-outline"),
            "В корзину",
            lambda: self._send(self.delete_requested),
        )

    def _restore(self, entry_id: str, version: str) -> None:
        """An earlier version becomes the entry again (the current one goes to history)."""
        self._journal.save(self._journal.journal.version(entry_id, version))
        self.refresh()
