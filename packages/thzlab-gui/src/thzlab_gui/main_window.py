"""The ThzLab window. It only assembles: the view models over the journal, the header with
the search, the sidebar, the screens on the right (models/, views/), the menus and the
status bar, and connects what one part asks of another."""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QDesktopServices,
    QGuiApplication,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from thzlab_core.application.bot import BotEvent, Read, Reading
from thzlab_core.domain.entry import Status

from thzlab_gui import settings, theme
from thzlab_gui.models.bot import BotModel, BotState
from thzlab_gui.models.digitizing import DigitizeQueue, State
from thzlab_gui.models.entries import EntryListModel
from thzlab_gui.models.inbox import InboxModel
from thzlab_gui.models.journal import JournalModel
from thzlab_gui.models.log import LogBook
from thzlab_gui.models.navigation import NavigationModel
from thzlab_gui.models.providers import ProvidersModel
from thzlab_gui.models.review import ReviewModel
from thzlab_gui.models.search import SearchModel
from thzlab_gui.models.tables import TablesModel
from thzlab_gui.models.thumbnails import Thumbnails
from thzlab_gui.models.update_check import UpdateCheck
from thzlab_gui.screens import Screen
from thzlab_gui.version import __version__
from thzlab_gui.views.attempts_view import AttemptsDialog
from thzlab_gui.views.calendar_view import CalendarView
from thzlab_gui.views.entry_list import EntryList
from thzlab_gui.views.entry_view import EntryView
from thzlab_gui.views.inbox_view import InboxView
from thzlab_gui.views.log_view import LogDialog
from thzlab_gui.views.queue_view import QueueView
from thzlab_gui.views.review_view import ReviewView
from thzlab_gui.views.search_bar import SearchBar
from thzlab_gui.views.settings_dialog import SettingsDialog, state_text
from thzlab_gui.views.sidebar import Sidebar
from thzlab_gui.views.tables_view import TablesView
from thzlab_gui.views.update_dialog import UpdateDialog
from thzlab_gui.widgets.drops import PHOTOS, local_paths
from thzlab_gui.widgets.html_view import default_factory

ENTRIES_SPLITTER = "entries"
BODY_SPLITTER = "body"
STATUS_MESSAGE_MS = 6000


class MainWindow(QMainWindow):
    open_requested = Signal(object)  # the folder of another journal
    create_requested = Signal(object, str)  # a folder and a name for a new journal

    def __init__(
        self,
        journal: JournalModel,
        providers: ProvidersModel,
        update_check: UpdateCheck,
        html_view: Callable[[], QWidget] | None = None,
        parent: QWidget | None = None,
        log_file: Path | None = None,
        *,
        bot: BotModel,
    ):
        super().__init__(parent)
        html_view = html_view or default_factory()
        self.log = LogBook(log_file, self)
        self.journal = journal
        self.providers = providers
        self.update_check = update_check
        self.bot = bot  # a child of this window over its journal
        bot.setParent(self)
        self._asked_for_updates = False

        # View models
        self.search = SearchModel(self)
        self.queue = DigitizeQueue(journal, self)
        self.thumbnails = Thumbnails(journal, self)
        self.inbox = InboxModel(journal, self.queue, self)
        self.navigation = NavigationModel(journal, self.search, self.inbox, self)
        self.entries = EntryListModel(journal, self.search, self)
        self.review = ReviewModel(journal, self.queue, self)
        self.tables = TablesModel(journal, self.search, self)

        # Views
        self.search_bar = SearchBar(self.search, self.navigation)
        self.sidebar = Sidebar(self.navigation, self.search)
        self.entry_list = EntryList(self.entries, journal, self.search, self.thumbnails)
        self.entry_view = EntryView(
            journal, self.search, self.thumbnails, html_view, self.queue.is_waiting
        )
        self.inbox_view = InboxView(self.inbox, self.thumbnails)
        self.review_view = ReviewView(
            self.review,
            journal,
            self.navigation,
            self.thumbnails,
            html_view,
            lambda: [p.name for p in providers.all()],
        )
        self.tables_view = TablesView(self.tables, self.search)
        self.calendar_view = CalendarView(self.navigation)
        self.queue_view = QueueView(self.queue, journal)

        entries_page = QSplitter(Qt.Horizontal)
        entries_page.addWidget(self.entry_list)
        entries_page.addWidget(self.entry_view)
        entries_page.setStretchFactor(1, 1)
        entries_page.setSizes([420, 760])
        self._remember(entries_page, ENTRIES_SPLITTER)
        review_page = QWidget()
        review_layout = QVBoxLayout(review_page)
        review_layout.setContentsMargins(0, 0, 0, 0)
        review_layout.setSpacing(0)
        review_layout.addWidget(self.queue_view)
        review_layout.addWidget(self.review_view, 1)
        self.screens: dict[Screen, QWidget] = {
            Screen.ENTRIES: entries_page,
            Screen.INBOX: self.inbox_view,
            Screen.REVIEW: review_page,
            Screen.TABLES: self.tables_view,
            Screen.CALENDAR: self.calendar_view,
        }
        self.stack = QStackedWidget()
        for screen in self.screens.values():
            self.stack.addWidget(screen)
        body = QSplitter(Qt.Horizontal)
        body.addWidget(self.sidebar)
        body.addWidget(self.stack)
        body.setStretchFactor(1, 1)
        body.setSizes([230, 1210])
        self._remember(body, BODY_SPLITTER)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._header())
        layout.addWidget(body, 1)
        self.setCentralWidget(central)
        self._status_bar()
        self._menus()
        self._shortcuts()
        self._connect()
        self.setAcceptDrops(True)
        self.setWindowIcon(theme.app_icon())
        self.setWindowTitle(f"{journal.info.name} — ThzLab")
        geometry = settings.settings().value(settings.GEOMETRY)
        if geometry is not None:
            self.restoreGeometry(geometry)
        else:
            self.resize(1440, 900)
        self.show_screen(Screen.ENTRIES)
        if settings.flag(settings.BOT_AT_START, False) and bot.can_start:
            bot.start()

    # Screens

    @property
    def screen(self) -> Screen:
        current = self.stack.currentWidget()
        return next(s for s, w in self.screens.items() if w is current)

    def show_screen(self, screen: Screen) -> None:
        if screen is Screen.REVIEW and self.screen is not Screen.REVIEW:
            self.review.open_drafts()
        self.stack.setCurrentWidget(self.screens[screen])
        self.sidebar.mark_screen(screen)

    def open_entry(self, entry_id: str) -> None:
        """Show an entry in the list, the search cleared when it hides the entry."""
        if not self.entries.index_of(entry_id).isValid():
            self.search.set_text("")
        self.show_screen(Screen.ENTRIES)
        self.entry_list.select(entry_id)

    def review_entry(self, entry_id: str) -> None:
        self.review.open_entry(entry_id)
        self.stack.setCurrentWidget(self.screens[Screen.REVIEW])
        self.sidebar.mark_screen(Screen.REVIEW)

    # What the window does

    def import_photos(self, paths: list[Path]) -> int:
        added = self.inbox.import_paths(paths)
        self.statusBar().showMessage(
            f"В инбокс добавлено фото: {added}" if added else "Эти фото уже в журнале",
            STATUS_MESSAGE_MS,
        )
        self.show_screen(Screen.INBOX)
        return added

    def add_pages(self, entry_id: str, paths: list[Path]) -> int:
        """Photos as the entry's last pages, the text as it was: the model reads them
        when a person asks («Распознать заново»)."""
        added = self.journal.add_pages(entry_id, paths)
        if not added:
            self.statusBar().showMessage(
                "У записи уже есть эти фото", STATUS_MESSAGE_MS
            )
            return 0
        self.statusBar().showMessage(
            f"Страниц добавлено: {added}. Текст прежний — «Распознать заново» в меню "
            "записи прочтёт все страницы",
            STATUS_MESSAGE_MS,
        )
        return added

    def choose_photos(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Фото страниц", "", PHOTOS)
        if files:
            self.import_photos([Path(f) for f in files])

    def paste_photo(self) -> None:
        image = QGuiApplication.clipboard().image()
        if image.isNull():
            self.statusBar().showMessage("В буфере нет картинки", STATUS_MESSAGE_MS)
            return
        folder = Path(tempfile.mkdtemp(prefix="thzlab_paste_"))
        path = folder / "pasted.png"
        image.save(str(path))
        self.import_photos([path])

    def new_entry(self) -> None:
        entry = self.journal.new_entry("Новая запись")
        self.review_entry(entry.id)

    def delete_entry(self, entry_id: str) -> None:
        answer = QMessageBox.question(
            self,
            "В корзину",
            "Убрать запись в корзину журнала? Её папка останется в .trash/.",
        )
        if answer == QMessageBox.Yes:
            self.journal.delete(entry_id)

    def save_search(self, query: str) -> None:
        name, ok = QInputDialog.getText(
            self, "Сохранить поиск", "Имя поиска:", text=query
        )
        if ok and name.strip():
            self.journal.save_search(name.strip(), query)

    def open_settings(self) -> SettingsDialog:
        dialog = SettingsDialog(self.journal, self.providers, self.bot, self)
        dialog.check_updates_requested.connect(self.check_updates)
        dialog.open()
        return dialog

    def show_log(self) -> LogDialog:
        dialog = LogDialog(self.log, self)
        dialog.open()
        return dialog

    def show_attempts(self, entry_id: str) -> AttemptsDialog:
        """What the model was told and answered for an entry."""
        journal = self.journal.journal
        summary = journal.summary(entry_id)
        title = (summary.title if summary else "") or entry_id
        dialog = AttemptsDialog(journal.attempts(entry_id), title, self)
        dialog.open()
        return dialog

    def check_updates(self) -> None:
        """Asked by a person: say what came of it either way."""
        self._asked_for_updates = True
        self.update_check.check(settings.flag(settings.PRERELEASES, False))

    def check_updates_quietly(self) -> None:
        """At start: speak only of a newer version."""
        self._asked_for_updates = False
        self.update_check.check(settings.flag(settings.PRERELEASES, False))

    # Qt

    def event(self, event) -> bool:
        if event.type() == QEvent.WindowActivate:
            self.journal.looked_at()
        return super().event(event)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls() or event.mimeData().hasImage():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        paths = local_paths(event.mimeData())
        if paths:
            self.import_photos(paths)
            event.acceptProposedAction()

    def closeEvent(self, event) -> None:
        if self.queue.pending:
            waiting = self.queue.count(State.WAITING)
            later = (
                f" Ещё {waiting} в очереди: их можно будет распознать при следующем "
                "запуске (экран «Проверка»)."
                if waiting
                else ""
            )
            answer = QMessageBox.question(
                self,
                "Модель ещё читает",
                f"Модель читает записей: {self.queue.pending - waiting}. Дождаться их и "
                f"закрыть?{later}",
            )
            if answer != QMessageBox.Yes:
                event.ignore()
                return
        if self.screen is Screen.REVIEW and self.review.dirty:
            self.review.save()
        settings.settings().setValue(settings.GEOMETRY, self.saveGeometry())
        self.queue.wait()
        self.thumbnails.wait()
        self.update_check.wait()
        self.bot.close()
        self.log.close()
        super().closeEvent(event)

    # Assembling

    def _header(self) -> QWidget:
        logo = QLabel()
        logo.setPixmap(theme.icon_pixmap(22))
        brand = QLabel("ThzLab")
        brand.setProperty("role", "brand")
        self._journal_button = QToolButton()
        self._journal_button.setText(f"{self.journal.info.name}  ▾")
        self._journal_button.setToolTip(str(self.journal.root))
        self._journal_button.setPopupMode(QToolButton.InstantPopup)
        journal_menu = QMenu(self)
        journal_menu.aboutToShow.connect(lambda: self._fill_journal_menu(journal_menu))
        self._journal_button.setMenu(journal_menu)
        new = QPushButton(theme.icon("plus"), "Новая")
        new.setProperty("menu", "true")
        new_menu = QMenu(self)
        new_menu.addAction(
            theme.icon("file-document-edit-outline"),
            "Пустая запись\tCtrl+N",
            self.new_entry,
        )
        new_menu.addAction(
            theme.icon("image-multiple-outline"), "Из фото…\tCtrl+I", self.choose_photos
        )
        new_menu.addAction(
            theme.icon("content-paste"), "Из буфера\tCtrl+V", self.paste_photo
        )
        new.setMenu(new_menu)
        gear = QToolButton()
        gear.setIcon(theme.icon("cog-outline"))
        gear.setToolTip("Настройки (Ctrl+,)")
        gear.clicked.connect(self.open_settings)
        row = QHBoxLayout()
        row.setContentsMargins(12, 6, 12, 6)
        row.setSpacing(8)
        row.addWidget(logo)
        row.addWidget(brand)
        row.addWidget(self._journal_button)
        row.addSpacing(16)
        row.addWidget(self.search_bar, 1)
        row.addSpacing(16)
        row.addWidget(new)
        row.addWidget(gear)
        header = QWidget()
        header.setProperty("bar", "header")
        header.setLayout(row)
        return header

    def _fill_journal_menu(self, menu: QMenu) -> None:
        menu.clear()
        menu.addAction(
            theme.icon("folder-outline"), "Показать папку журнала", self._show_folder
        )
        menu.addSeparator()
        menu.addAction(
            theme.icon("folder-open-outline"), "Открыть журнал…", self._choose_journal
        )
        menu.addAction(theme.icon("plus"), "Новый журнал…", self._create_journal)
        recent = [p for p in settings.recent_journals() if p != self.journal.root]
        if recent:
            menu.addSection("Недавние")
            for path in recent:
                menu.addAction(str(path), lambda p=path: self.open_requested.emit(p))

    def _status_bar(self) -> None:
        self._path_label = QLabel(str(self.journal.root))
        self._count_label = QLabel()
        self._busy_label = QToolButton()
        self._busy_label.setAutoRaise(True)
        self._busy_label.setToolTip("Очередь модели: открыть «Проверку»")
        self._busy_label.clicked.connect(lambda: self.show_screen(Screen.REVIEW))
        self._broken_label = QLabel()
        self._bot_label = QToolButton()
        self._bot_label.setAutoRaise(True)
        self._bot_label.clicked.connect(self._open_bot_settings)
        bar = self.statusBar()
        bar.addWidget(self._path_label)
        bar.addWidget(self._count_label)
        bar.addPermanentWidget(self._bot_label)
        bar.addPermanentWidget(self._busy_label)
        bar.addPermanentWidget(self._broken_label)
        self._update_status()
        self._update_bot_status()

    def _update_status(self) -> None:
        found, total = self.navigation.facets.total, self.navigation.total
        self._count_label.setText(
            f"записей: {total}" if found == total else f"найдено {found} из {total}"
        )
        queue = self.queue
        if queue.items and queue.pending:
            paused = " · пауза" if queue.paused else ""
            self._busy_label.setText(
                f"модель: {queue.finished} из {len(queue.items)}{paused}"
            )
        else:
            self._busy_label.setText(
                f"модель читает: {queue.pending}" if queue.pending else ""
            )
        self._busy_label.setVisible(bool(self._busy_label.text()))
        broken = len(self.journal.broken)
        self._broken_label.setText(f"⚠ не читаются записей: {broken}" if broken else "")
        self._broken_label.setToolTip(
            "\n".join(str(error) for error in self.journal.broken)
        )

    def _update_bot_status(self) -> None:
        bot = self.bot
        texts = {
            BotState.STARTING: "бот: запускается",
            BotState.RUNNING: f"бот @{bot.username}",
            BotState.STOPPING: (
                "бот: перезапускается" if bot.restarting else "бот: останавливается"
            ),
            BotState.FAILED: "⚠ бот не работает",
        }
        self._bot_label.setText(texts.get(bot.state, ""))
        self._bot_label.setToolTip(f"Telegram: {state_text(bot)}")
        self._bot_label.setVisible(bot.state is not BotState.OFF)

    def _bot_told(self, event: BotEvent) -> None:
        if isinstance(event, Reading):
            message = f"Бот: от @{event.sender} фото {event.photos}, модель читает"
        elif isinstance(event, Read) and event.error:
            message = f"Бот: фото от @{event.sender} не прочитаны — {event.error}"
        else:
            self.journal.written_elsewhere(*event.drafts)
            for draft in event.drafts:  # one may be the entry under review, joined
                self.review.changed_elsewhere(draft)
            message = f"Бот: от @{event.sender} черновиков {len(event.drafts)}"
        self.statusBar().showMessage(message, STATUS_MESSAGE_MS)

    def _open_bot_settings(self) -> None:
        dialog = self.open_settings()
        dialog.tabs.setCurrentWidget(dialog.bot_tab)

    def _menus(self) -> None:
        bar = self.menuBar()
        file = bar.addMenu("Файл")
        file.addAction("Новая запись", QKeySequence.New, self.new_entry)
        file.addAction("Импорт фото…", QKeySequence("Ctrl+I"), self.choose_photos)
        file.addSeparator()
        file.addAction("Открыть журнал…", self._choose_journal)
        file.addAction("Новый журнал…", self._create_journal)
        file.addAction("Показать папку журнала", self._show_folder)
        file.addSeparator()
        settings_action = file.addAction(
            "Настройки…", QKeySequence("Ctrl+,"), self.open_settings
        )
        settings_action.setMenuRole(QAction.PreferencesRole)
        quit_action = file.addAction("Выход", QKeySequence.Quit, self.close)
        quit_action.setMenuRole(QAction.QuitRole)
        view = bar.addMenu("Вид")
        for screen, title, keys in (
            (Screen.ENTRIES, "Записи", "Ctrl+1"),
            (Screen.INBOX, "Инбокс", "Ctrl+2"),
            (Screen.REVIEW, "Проверка", "Ctrl+3"),
            (Screen.CALENDAR, "Календарь", "Ctrl+4"),
            (Screen.TABLES, "Таблицы", "Ctrl+5"),
        ):
            view.addAction(
                title, QKeySequence(keys), lambda s=screen: self.show_screen(s)
            )
        help_menu = bar.addMenu("Справка")
        help_menu.addAction(
            "Журнал программы…", QKeySequence("Ctrl+Shift+L"), self.show_log
        )
        help_menu.addAction("Проверить обновления…", self.check_updates)
        about = help_menu.addAction("О ThzLab", self._about)
        about.setMenuRole(QAction.AboutRole)

    def _shortcuts(self) -> None:
        for keys, slot in (
            (QKeySequence("Ctrl+K"), self.search_bar.focus),
            (QKeySequence.Find, self.search_bar.focus),
            (QKeySequence.Paste, self.paste_photo),
        ):
            QShortcut(keys, self).activated.connect(slot)

    def _connect(self) -> None:
        self.sidebar.screen_requested.connect(self.show_screen)
        self.search_bar.save_requested.connect(self.save_search)
        self.search.changed.connect(self._searched)
        # The list chose its first entry as it was made, before anyone listened
        self.entry_view.show_entry(self.entry_list.current)
        self.entry_list.current_changed.connect(self.entry_view.show_entry)
        self.entry_list.activated.connect(self._activated)
        self.entry_list.delete_requested.connect(self.delete_entry)
        self.entry_view.token_clicked.connect(self.search.toggle)
        self.entry_view.edit_requested.connect(self.review_entry)
        self.entry_view.review_requested.connect(self.review_entry)
        self.entry_view.retry_requested.connect(self.queue.digitize)
        self.entry_view.redigitize_requested.connect(self._redigitize)
        self.entry_view.delete_requested.connect(self.delete_entry)
        self.entry_view.attempts_requested.connect(self.show_attempts)
        self.entry_view.pages_dropped.connect(self.add_pages)
        self.entry_view.page_removed.connect(self._page_removed)
        self.review_view.page_removed.connect(self._page_removed)
        self.review_view.attempts_requested.connect(self.show_attempts)
        self.inbox_view.import_requested.connect(self.choose_photos)
        self.inbox_view.sent.connect(self._sent_to_model)
        self.review_view.back_requested.connect(self._back_from_review)
        self.tables_view.entry_requested.connect(self.open_entry)
        self.calendar_view.day_chosen.connect(self._day_chosen)
        self.bot.changed.connect(self._update_bot_status)
        self.bot.told.connect(self._bot_told)
        self.journal.entries_changed.connect(self._entries_changed)
        self.journal.info_changed.connect(self._info_changed)
        self.navigation.changed.connect(self._update_status)
        self.queue.busy_changed.connect(lambda _n: self._update_status())
        self.queue.progress.connect(self._update_status)
        self.queue_view.entry_requested.connect(self._queue_entry)
        self.queue.failed.connect(
            lambda entry_id, message: self.statusBar().showMessage(
                f"Не распознано: {message}", STATUS_MESSAGE_MS
            )
        )
        self.queue.digitized.connect(
            lambda entry_id: self.statusBar().showMessage(
                "Модель прочла страницы: черновик ждёт проверки", STATUS_MESSAGE_MS
            )
        )
        self.update_check.found.connect(self._update_found)
        self.update_check.latest.connect(self._update_latest)
        self.update_check.failed.connect(self._update_failed)

    def _remember(self, splitter: QSplitter, name: str) -> None:
        state = settings.splitter_state(name)
        if state is not None:
            splitter.restoreState(state)
        splitter.splitterMoved.connect(
            lambda *_: settings.set_splitter_state(name, splitter.saveState())
        )

    # Reactions

    def _searched(self, _text: str) -> None:
        """A search shows what it finds; a draft being corrected is kept first."""
        if self.screen is Screen.REVIEW and self.review.dirty:
            self.review.save()
        if self.screen in (Screen.INBOX, Screen.REVIEW):
            self.show_screen(Screen.ENTRIES)

    def _activated(self, entry_id: str) -> None:
        summary = self.journal.journal.summary(entry_id)
        if summary is not None and summary.status is Status.DRAFT:
            self.review_entry(entry_id)
        else:
            self.entry_view.setFocus()

    def _queue_entry(self, entry_id: str) -> None:
        summary = self.journal.journal.summary(entry_id)
        if summary is not None and summary.status is Status.DRAFT:
            self.review_entry(entry_id)
        elif summary is not None:
            self.open_entry(entry_id)

    def _redigitize(self, entry_id: str) -> None:
        self.review_entry(entry_id)
        self.review.redigitize()

    def _page_removed(self, to_inbox: bool) -> None:
        where = "оно в инбоксе" if to_inbox else "оно осталось у другой записи"
        self.statusBar().showMessage(
            f"Фото убрано из записи, {where}. Текст прежний, пока страницы не "
            "распознаны заново",
            STATUS_MESSAGE_MS,
        )

    def _sent_to_model(self, photos: int) -> None:
        self.statusBar().showMessage(
            f"Модели отправлено фото: {photos}; она разделит их на записи, черновики "
            "появятся в «Проверке»",
            STATUS_MESSAGE_MS,
        )

    def _back_from_review(self) -> None:
        current = self.review.entry.id if self.review.entry else None
        self.show_screen(Screen.ENTRIES)
        if current:
            self.entry_list.select(current)

    def _day_chosen(self, day) -> None:
        self.search.set_filter("date", f"date:{day.isoformat()}")
        self.show_screen(Screen.ENTRIES)

    def _entries_changed(self, changes) -> None:
        shown = self.entry_view.entry
        if shown is not None and shown.id in (
            *changes.changed,
            *changes.added,
            *changes.removed,
        ):
            self.entry_view.refresh()

    def _info_changed(self) -> None:
        self.setWindowTitle(f"{self.journal.info.name} — ThzLab")
        self._journal_button.setText(f"{self.journal.info.name}  ▾")

    def _show_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.journal.root)))

    def _choose_journal(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Папка журнала")
        if folder:
            self.open_requested.emit(Path(folder))

    def _create_journal(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Папка нового журнала")
        if not folder:
            return
        name, ok = QInputDialog.getText(
            self, "Новый журнал", "Имя журнала:", text=Path(folder).name
        )
        if ok:
            self.create_requested.emit(Path(folder), name)

    def _update_found(self, release) -> None:
        dialog = UpdateDialog(release, self.update_check, self)
        dialog.installing.connect(self.close)
        dialog.open()

    def _update_latest(self) -> None:
        if self._asked_for_updates:
            QMessageBox.information(
                self, "Обновления", f"ThzLab {__version__} — последняя версия."
            )

    def _update_failed(self, message: str) -> None:
        if self._asked_for_updates:
            QMessageBox.warning(self, "Обновления", message)

    def _about(self) -> None:
        QMessageBox.about(
            self,
            "О ThzLab",
            f"<b>ThzLab {__version__}</b><br>Электронный лабораторный журнал: страницы "
            "тетради, оцифрованные моделью, рядом с их фото.<br>"
            '<a href="https://github.com/yarvod/ThzLab">github.com/yarvod/ThzLab</a>',
        )
