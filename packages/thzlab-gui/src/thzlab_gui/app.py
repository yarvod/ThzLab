"""The ThzLab application: which journal to open, the window over it, and opening
another one from it.

    thzlab-gui [--journal FOLDER] [--simulate] [--quit-after SECONDS]

The journal: --journal, else $THZLAB_JOURNAL, else the one opened last, else the one this
folder is in; else the welcome window asks. --simulate reads pages with a model that
answers at once, without a network; --quit-after closes the window that many seconds
after it shows (the release's smoke test).
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QObject, Qt, QTimer, Slot
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget
from thzlab_core.adapters.config import JOURNAL_FILE, program_log_file
from thzlab_core.application.errors import JournalError
from thzlab_core.compose import (
    find_journal,
    init_journal,
    open_bot_settings,
    open_journal,
    open_providers,
)

from thzlab_gui import programs, settings, theme, updates
from thzlab_gui.main_window import MainWindow
from thzlab_gui.models.bot import BotModel
from thzlab_gui.models.journal import JournalModel
from thzlab_gui.models.providers import ProvidersModel
from thzlab_gui.models.update_check import UpdateCheck
from thzlab_gui.version import __version__
from thzlab_gui.views.welcome import Welcome

JOURNAL_VARIABLE = "THZLAB_JOURNAL"


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="thzlab-gui", description=__doc__.split("\n\n")[0]
    )
    parser.add_argument("--journal", type=Path, help="the journal's folder")
    parser.add_argument(
        "--simulate", action="store_true", help="read pages without a model server"
    )
    parser.add_argument(
        "--quit-after", type=float, metavar="SECONDS", help="close after showing"
    )
    parser.add_argument("--version", action="version", version=__version__)
    return parser.parse_args(argv)


def chosen_journal(args: argparse.Namespace) -> Path | None:
    """Where the journal to open is, when something names one."""
    if args.journal is not None:
        return args.journal
    if os.environ.get(JOURNAL_VARIABLE):
        return Path(os.environ[JOURNAL_VARIABLE])
    last = settings.last_journal()
    if last is not None and (last / JOURNAL_FILE).is_file():
        return last
    return find_journal()


class Application(QObject):
    """One window at a time: the welcome, or the window over a journal; opening another
    journal replaces the window.

    A QObject, so the windows' requests reach it as Qt connections to its slots, which
    Qt drops with either end: a signal connected to a method of a plain Python object
    is kept by PySide, which may touch a deleted window once the object is collected."""

    def __init__(
        self,
        simulate: bool,
        quit_after: float | None,
        html_view: Callable[[], QWidget] | None = None,
    ):
        super().__init__()
        self._simulate = simulate
        self._quit_after = quit_after
        self._html_view = html_view
        self._providers = ProvidersModel(open_providers(), self)
        self.window: QWidget | None = None

    def start(self, journal: Path | None) -> None:
        updates.clean_leftovers()
        if journal is None:
            self._welcome()
        else:
            self.open(journal)

    @Slot(object)
    def open(self, folder: Path) -> None:
        try:
            journal = open_journal(folder, simulate=self._simulate)
        except JournalError as error:
            self._refused(str(error))
            return
        self._show_journal(JournalModel(journal))

    @Slot(object, str)
    def create(self, folder: Path, name: str) -> None:
        try:
            journal = init_journal(folder, name, simulate=self._simulate)
        except JournalError as error:
            self._refused(str(error))
            return
        self._show_journal(JournalModel(journal))

    def _show_journal(self, journal: JournalModel) -> None:
        settings.remember_journal(journal.root)
        # The Telegram bot of this journal: started and stopped with its window
        bot = BotModel(
            open_bot_settings(), programs.bot_command(), journal.root, self._simulate
        )
        window = MainWindow(
            journal,
            self._providers,
            UpdateCheck(),
            self._html_view,
            log_file=program_log_file(),
            bot=bot,
        )
        window.open_requested.connect(self.open)
        window.create_requested.connect(self.create)
        self._replace(window)
        if settings.flag(settings.CHECK_UPDATES, True):
            window.check_updates_quietly()

    def _welcome(self) -> None:
        welcome = Welcome()
        welcome.open_requested.connect(self.open)
        welcome.create_requested.connect(self.create)
        self._replace(welcome)

    def _replace(self, window: QWidget) -> None:
        previous = self.window
        self.window = window
        window.setAttribute(Qt.WA_DeleteOnClose)
        window.show()
        if previous is not None:
            previous.close()
        if self._quit_after is not None:
            QTimer.singleShot(int(self._quit_after * 1000), window.close)

    def _refused(self, message: str) -> None:
        QMessageBox.warning(self.window, "ThzLab", message)
        if self.window is None:
            self._welcome()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    # Qt WebEngine shares OpenGL contexts with the window: set before the application
    QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    from thzlab_gui.widgets.html_view import web_engine_available

    web_engine_available()  # its module is imported before the application exists
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setOrganizationName(settings.ORGANIZATION)
    app.setApplicationName(settings.APPLICATION)
    app.setApplicationVersion(__version__)
    app.setWindowIcon(theme.app_icon())
    theme.apply(app)
    application = Application(args.simulate, args.quit_after)
    application.start(chosen_journal(args))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
