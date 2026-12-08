"""What is attached to an entry, under its title: a measurement's folder, its reports, any
file. A click opens it (the folder in the file manager, a report in the window, a file
in its program); its menu opens it in VS Code, copies where it is, or takes it off the
entry. Folders and files are attached from here too."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QFileDialog,
    QMenu,
    QMessageBox,
    QToolButton,
    QWidget,
)
from thzlab_core.domain.attachment import Attachment, Kind

from thzlab_gui import programs, settings, theme
from thzlab_gui.models.journal import JournalModel
from thzlab_gui.widgets.flow import FlowLayout

EDITOR_TITLE = "Открыть в VS Code"


@dataclass(frozen=True)
class Look:
    """How an attachment shows and what it does."""

    icon: str
    tip: str  # {path}
    click: str  # what a click does: "system", "report" (in the window), "" nothing
    click_text: str  # the menu's first item: what a click does
    lists_reports: bool = False  # a folder: the reports found in it
    outside: bool = True  # opens in VS Code or in the system's program


LOOKS = {
    Kind.FOLDER: Look(
        "folder-outline", "Папка: {path}", "system", "Открыть папку", True
    ),
    Kind.FILE: Look("file-outline", "Файл: {path}", "system", "Открыть"),
    Kind.MISSING: Look(
        "file-question-outline",
        "Не найдено на этом компьютере: {path}",
        "",
        "",
        outside=False,
    ),
}
REPORT = Look("file-pdf-box", "Отчёт: {path}", "report", "Показать отчёт")


def look_of(attachment: Attachment) -> Look:
    """A PDF attached is a report; else the look of its kind."""
    report = attachment.kind is Kind.FILE and bool(attachment.reports)
    return REPORT if report else LOOKS[attachment.kind]


class AttachmentsBar(QWidget):
    report_requested = Signal(object)  # Path of a report to show in the window

    def __init__(self, journal: JournalModel, parent: QWidget | None = None):
        super().__init__(parent)
        self._journal = journal
        self.entry_id: str | None = None
        self.attachments: list[Attachment] = []
        self._chips: list[QToolButton] = []
        self._clicks: dict[str, Callable[[Attachment], None]] = {
            "system": lambda a: programs.open_in_system(a.path),
            "report": lambda a: self.report_requested.emit(a.path),
            "": lambda a: None,
        }
        self._flow = FlowLayout(self, spacing=6)
        self._add = QToolButton()
        self._add.setIcon(theme.icon("paperclip"))
        self._add.setText("Прикрепить")
        self._add.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self._add.setAutoRaise(True)
        self._add.setToolTip("Папку с данными измерения или файлы отчёта")
        self._add.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self._add)
        menu.addAction(
            theme.icon("folder-plus-outline"), "Папку с данными…", self.attach_folder
        )
        menu.addAction(theme.icon("file-plus-outline"), "Файлы…", self.attach_files)
        self._add.setMenu(menu)
        self._flow.addWidget(self._add)

    def show_attachments(self, entry_id: str, attachments: list[Attachment]) -> None:
        self.entry_id = entry_id
        self.attachments = attachments
        for chip in self._chips:
            self._flow.removeWidget(chip)
            chip.deleteLater()
        self._chips = [self._chip(a) for a in attachments]
        self._flow.removeWidget(self._add)
        for chip in self._chips:
            self._flow.addWidget(chip)
        self._flow.addWidget(self._add)  # last, after what is attached

    # What a person asks of an attachment

    def open(self, attachment: Attachment) -> None:
        """What a click does: a report in the window, else in the system's program."""
        self._clicks[look_of(attachment).click](attachment)

    def open_in_editor(self, attachment: Attachment) -> None:
        code = programs.code_command()
        chosen = None if code else self._editor()
        command = programs.editor_command(attachment.path, code, chosen)
        if command is None:
            return
        if not programs.start(command):
            settings.set_editor_program(None)  # asked again next time
            QMessageBox.warning(self, EDITOR_TITLE, f"Не запустить {command[0]}")

    def detach(self, attachment: Attachment) -> None:
        """Off the entry; the folder or file itself stays where it is."""
        if self.entry_id is not None:
            self._journal.detach(self.entry_id, attachment.text)

    def attach_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Папка с данными измерения")
        if folder:
            self._attach([Path(folder)])

    def attach_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self, "Файлы к записи", "", "Отчёты (*.pdf);;Все файлы (*)"
        )
        if files:
            self._attach([Path(f) for f in files])

    # Inside

    def _attach(self, paths: list[Path]) -> None:
        if self.entry_id is not None:
            self._journal.attach(self.entry_id, paths)

    def _editor(self) -> str | None:
        """The program a person chose for want of VS Code (asked once)."""
        chosen = settings.editor_program()
        if chosen is not None:
            return chosen
        chosen, _ = QFileDialog.getOpenFileName(
            self, "VS Code не найден: программа, чтобы открывать папки"
        )
        settings.set_editor_program(chosen or None)
        return chosen or None

    def _chip(self, attachment: Attachment) -> QToolButton:
        look = look_of(attachment)
        chip = QToolButton()
        chip.setProperty("attachment", attachment.kind.value)
        chip.setIcon(theme.icon(look.icon))
        chip.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        count = len(attachment.reports) if look.lists_reports else 0
        chip.setText(attachment.name + (f"  · отчётов: {count}" if count else ""))
        chip.setToolTip(look.tip.format(path=attachment.path))
        chip.setPopupMode(QToolButton.MenuButtonPopup)
        chip.clicked.connect(lambda: self.open(attachment))
        chip.setMenu(self._menu(attachment, look, chip))
        return chip

    def _menu(self, attachment: Attachment, look: Look, chip: QWidget) -> QMenu:
        menu = QMenu(chip)
        items: list[tuple[str, str, Callable[[], None]]] = []
        if look.click:
            items.append(
                ("open-in-new", look.click_text, lambda: self.open(attachment))
            )
        if look.outside and look.click != "system":
            items.append(
                (
                    "open-in-new",
                    "Открыть в программе",
                    lambda: programs.open_in_system(attachment.path),
                )
            )
        if look.outside:
            items.append(
                (
                    "microsoft-visual-studio-code",
                    "Открыть в VS Code",
                    lambda: self.open_in_editor(attachment),
                )
            )
        for report in attachment.reports if look.lists_reports else ():
            items.append(
                (
                    "file-pdf-box",
                    f"Отчёт: {report.relative_to(attachment.path).as_posix()}",
                    lambda r=report: self.report_requested.emit(r),
                )
            )
        items.append(
            (
                "content-copy",
                "Скопировать путь",
                lambda: QGuiApplication.clipboard().setText(str(attachment.path)),
            )
        )
        for icon, text, slot in items:
            menu.addAction(theme.icon(icon), text, slot)
        menu.addSeparator()
        menu.addAction(
            theme.icon("link-variant-off"), "Открепить", lambda: self.detach(attachment)
        )
        return menu
