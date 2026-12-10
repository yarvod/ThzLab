"""One entry to read: its title, date and tags (a click searches by them), what is
attached to it, then its text as a document, its original pages, both side by side, or
its reports.

Folders and files dropped on it are attached; photos among them become its last pages
(the model reads them when a person asks: «Распознать заново»). A page turned to read it
stays turned.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMenu,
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
from thzlab_gui.widgets.image_viewer import PHOTO_WORDS, PageViewer

TEXT_TAB, ORIGINAL_TAB, SIDE_TAB, PHOTOS_TAB, REPORTS_TAB = 0, 1, 2, 3, 4
NAMES_SHOWN = 3  # of what is dragged over the entry


@dataclass(frozen=True)
class Banner:
    """What the entry's status asks of a person, above its text."""

    kind: str  # the label's look
    text: str
    action: str  # the button's text, "" for none
    action_key: str  # which of the view's requests the button sends


BANNERS = {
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


def drop_hint(
    photos: list, others: list, reading: bool = False, as_photos: bool = False
) -> str:
    """What a drop on the entry will do, told while it is dragged over: photos become
    its pages, or on its tab of photos its photos of the set-up; while the model reads
    its pages, photos wait (pages added now would not be read)."""
    parts = []
    if others:
        names = [path.name for path in others]
        more = len(names) - NAMES_SHOWN
        parts.append(
            "прикрепить к записи: "
            + ", ".join(names[:NAMES_SHOWN])
            + (f" и ещё {more}" if more > 0 else "")
        )
    if photos and reading:
        parts.append(f"фото ({len(photos)}) — нельзя, пока модель читает страницы")
    elif photos and as_photos:
        parts.append(f"фото ({len(photos)}) — к фото установки (модель их не читает)")
    elif photos:
        parts.append(f"фото ({len(photos)}) — страницами в конец записи")
    return "Отпустите: " + "  ·  ".join(parts)


class EntryView(QWidget):
    token_clicked = Signal(str)
    edit_requested = Signal(str)
    retry_requested = Signal(str)
    redigitize_requested = Signal(str)
    delete_requested = Signal(str)
    attempts_requested = Signal(str)  # what the model was told and answered
    pages_dropped = Signal(str, list)  # entry id, Paths of photos to be its pages
    photos_dropped = Signal(str, list)  # entry id, Paths of photos of its set-up
    page_removed = Signal(bool)  # whether the photo went back to the inbox
    # Photos dropped: added once the drop is over (queued), since the program they were
    # dragged from waits for the drop to end (Explorer stands still)
    _pages_landed = Signal(str, list)  # the entry's id, Paths
    _photos_landed = Signal(str, list)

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
        self._rendered: tuple | None = None  # what the text views show: id, body, marks
        self._banner_actions = {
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
            viewer.rotated.connect(self._rotate_page)
            viewer.add_requested.connect(self._add_pages)
            viewer.retyped.connect(self._page_to_photo)
        self._photos = PageViewer(thumbnails.image, PAGE_SIZE, PHOTO_WORDS)
        thumbnails.ready.connect(self._photos.picture_ready)
        self._photos.moved.connect(self._move_photo)
        self._photos.removed.connect(self._remove_photo)
        self._photos.rotated.connect(self._rotate_photo)
        self._photos.add_requested.connect(self._add_photos)
        self._photos.retyped.connect(self._photo_to_page)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self._text, "Текст")
        self.tabs.addTab(self._original, "Оригинал")
        self.tabs.addTab(side, "Рядом")
        self.tabs.addTab(self._photos, "Фото")
        self.tabs.setTabToolTip(
            PHOTOS_TAB,
            "Фото установки, приборов, экранов: хранятся с записью, модель их не читает",
        )
        self.reports = ReportView()
        self.tabs.addTab(self.reports, "Отчёты")
        self.setAcceptDrops(True)
        self._pages_landed.connect(self.pages_dropped, Qt.QueuedConnection)
        self._photos_landed.connect(self.photos_dropped, Qt.QueuedConnection)
        for view in (
            self._text,
            self._side_text,
            self._original,
            self._side_original,
            self._photos,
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
        rotations = [entry.rotation(i) for i in entry.images]
        photos = [self._journal.journal.page_path(entry.id, i) for i in entry.photos]
        self._photos.set_pages(photos, [entry.rotation(i) for i in entry.photos])
        self.tabs.setTabText(PHOTOS_TAB, f"Фото ({len(photos)})" if photos else "Фото")
        for viewer in (self._original, self._side_original):
            viewer.set_pages(pages, rotations)
        # Not while the model reads them: it gives the entries it finds their pages and
        # photos
        for viewer in (self._original, self._side_original, self._photos):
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
        self.drop_hint.setText(
            drop_hint(photos, others, self._reading(), self._on_photos())
        )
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
        if others:
            self.attachments.attach(others)
        if photos and not self._reading():
            landed = self._photos_landed if self._on_photos() else self._pages_landed
            landed.emit(self.entry.id, photos)

    def _move_page(self, index: int, to: int) -> None:
        """A page moved earlier or later; read the entry again to have the model read
        them so."""
        if self.entry is not None:
            self._journal.move_page(self.entry.id, index, to)

    def _rotate_page(self, index: int, degrees: int) -> None:
        """A page turned to read it: kept, the model gets it so too."""
        if self.entry is not None:
            self._journal.rotate_page(self.entry.id, index, degrees)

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

    def _move_photo(self, index: int, to: int) -> None:
        if self.entry is not None:
            self._journal.move_photo(self.entry.id, index, to)

    def _rotate_photo(self, index: int, degrees: int) -> None:
        if self.entry is not None:
            self._journal.rotate_photo(self.entry.id, index, degrees)

    def _remove_photo(self, index: int) -> None:
        if self.entry is not None:
            self._journal.remove_photo(self.entry.id, index)

    def _page_to_photo(self, index: int) -> None:
        """A page that is a photo of the set-up; its text stays until the pages left
        are read again."""
        if self.entry is not None:
            self._journal.page_to_photo(self.entry.id, index)

    def _photo_to_page(self, index: int) -> None:
        """A photo that is a page: the entry's last page, read when a person asks."""
        if self.entry is not None:
            self._journal.photo_to_page(self.entry.id, index)

    def _add_photos(self) -> None:
        """Photos chosen, of the inbox or from disk, to be the entry's photos."""
        if self.entry is None:
            return
        paths = choose_pages(self, self._journal.journal.inbox(), self._thumbnails)
        if paths:
            self.photos_dropped.emit(self.entry.id, paths)

    def _on_photos(self) -> bool:
        """The entry's photos are shown: what is dropped is photos of the set-up."""
        return self.tabs.currentIndex() == PHOTOS_TAB

    def _reading(self) -> bool:
        """The model reads the entry's pages now: it gives the entries it finds their
        pages, and a page added meanwhile would be lost to them."""
        return self.entry is not None and self._waiting(self.entry.id)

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
        """The text again, when it or the search's words changed: a page turned or
        moved leaves it, and where it was read to, as it is."""
        if self.entry is None:
            return
        marks = self._search.marks()
        shown = (self.entry.id, self.entry.body, marks)
        if shown == self._rendered:
            return
        self._rendered = shown
        page = render(self.entry.body, marks=marks, mermaid=mermaid_script())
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
