"""Settings: the person's model servers (keys kept in the system's keyring), the journal
(name, paper notebooks, instructions for the model, the phone's folder) and updates."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from thzlab_core.application.errors import JournalError
from thzlab_core.application.providers import Provider
from thzlab_core.domain.info import JournalInfo, Notebook

from thzlab_gui import settings, theme
from thzlab_gui.models.journal import JournalModel
from thzlab_gui.models.providers import ProvidersModel

PROVIDER = Qt.UserRole + 1
INSTRUCTIONS_HINT = (
    "Язык записей, обозначения и сокращения: «Записи на русском. Vb — напряжение "
    "смещения, I — ток смесителя в мкА, LO — гетеродин»."
)


class ModelsTab(QWidget):
    def __init__(self, providers: ProvidersModel):
        super().__init__()
        self._providers = providers
        self.list = QListWidget()
        self.list.currentItemChanged.connect(self._chosen)
        self.name = QLineEdit()
        self.base_url = QLineEdit()
        self.base_url.setPlaceholderText("https://api.openai.com/v1")
        self.model = QLineEdit()
        self.model.setPlaceholderText("gpt-4.1, gemini-2.5-pro, …")
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("ключ API (хранится в связке ключей системы)")
        self.default = QCheckBox("Основной: им распознаются страницы")
        form = QFormLayout()
        form.addRow("Имя", self.name)
        form.addRow("Адрес API", self.base_url)
        form.addRow("Модель", self.model)
        form.addRow("Ключ", self.key)
        form.addRow("", self.default)
        save = QPushButton("Сохранить сервер")
        save.setProperty("accent", "true")
        save.clicked.connect(self._save)
        new = QPushButton(theme.icon("plus"), "Новый")
        new.clicked.connect(self._new)
        self.remove = QPushButton(theme.icon("trash-can-outline"), "Удалить")
        self.remove.clicked.connect(self._remove)
        self.check = QPushButton(theme.icon("lan-check"), "Проверить")
        self.check.setToolTip(
            "Спросить модель о картинке: отвечает ли сервер, верен ли ключ"
        )
        self.check.clicked.connect(self._check)
        self.result = QLabel()
        self.result.setWordWrap(True)
        self.result.setProperty("role", "muted")
        buttons = QHBoxLayout()
        buttons.addWidget(new)
        buttons.addWidget(self.remove)
        buttons.addWidget(self.check)
        buttons.addStretch(1)
        buttons.addWidget(save)
        hint = QLabel(
            "Любой сервер с OpenAI-совместимым API и моделью, которая видит картинки: "
            "OpenAI, Gemini, OpenRouter, vLLM, Ollama…"
        )
        hint.setWordWrap(True)
        hint.setProperty("role", "muted")
        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self.list, 1)
        layout.addLayout(form)
        layout.addLayout(buttons)
        layout.addWidget(self.result)
        providers.changed.connect(self.refresh)
        providers.checked.connect(self._checked)
        self.refresh()

    def refresh(self) -> None:
        chosen = self._current_name()
        default = self._providers.default()
        self.list.clear()
        for provider in self._providers.all():
            mark = "★ " if default and provider.name == default.name else ""
            key = "" if provider.has_key else "  · без ключа"
            item = QListWidgetItem(
                f"{mark}{provider.name} — {provider.model} @ {provider.base_url}{key}"
            )
            item.setData(PROVIDER, provider)
            self.list.addItem(item)
            if provider.name == chosen:
                self.list.setCurrentItem(item)
        if self.list.currentItem() is None:
            self._new()

    def _current_name(self) -> str | None:
        item = self.list.currentItem()
        return item.data(PROVIDER).name if item else None

    def _chosen(self, item: QListWidgetItem | None) -> None:
        provider: Provider | None = item.data(PROVIDER) if item else None
        self.remove.setEnabled(provider is not None)
        self.check.setEnabled(provider is not None)
        if provider is None:
            return
        default = self._providers.default()
        self.name.setText(provider.name)
        self.base_url.setText(provider.base_url)
        self.model.setText(provider.model)
        self.key.clear()
        self.key.setPlaceholderText(
            "ключ сохранён: оставьте пустым, чтобы не менять"
            if provider.has_key
            else "ключ API (хранится в связке ключей системы)"
        )
        self.default.setChecked(default is not None and default.name == provider.name)

    def _new(self) -> None:
        self.list.setCurrentItem(None)
        for field in (self.name, self.base_url, self.model, self.key):
            field.clear()
        self.default.setChecked(not self._providers.all())
        self.remove.setEnabled(False)
        self.check.setEnabled(False)

    def _save(self) -> None:
        try:
            provider = self._providers.add(
                self.name.text(),
                self.base_url.text(),
                self.model.text(),
                self.key.text(),
                self.default.isChecked(),
            )
        except JournalError as error:
            self.result.setText(str(error))
            return
        self.result.setText(f"Сервер {provider.name} сохранён")
        self._select(provider.name)

    def _select(self, name: str) -> None:
        for i in range(self.list.count()):
            if self.list.item(i).data(PROVIDER).name == name:
                self.list.setCurrentRow(i)

    def _remove(self) -> None:
        name = self._current_name()
        if name:
            self._providers.remove(name)
            self.result.setText(f"Сервер {name} удалён")

    def _check(self) -> None:
        name = self._current_name()
        if name:
            self.result.setText(f"Спрашиваю {name}…")
            self._providers.check(name)

    def _checked(self, name: str, ok: bool, answer: str) -> None:
        self.result.setText(f"{name}: {'отвечает' if ok else 'не отвечает'} — {answer}")


class JournalTab(QWidget):
    def __init__(self, info: JournalInfo):
        super().__init__()
        self._info = info
        self.name = QLineEdit(info.name)
        self.notebooks = QTableWidget(0, 2)
        self.notebooks.setHorizontalHeaderLabels(["Тетрадь", "Страниц"])
        self.notebooks.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.notebooks.verticalHeader().setVisible(False)
        for notebook in info.notebooks:
            self._add_row(notebook.name, notebook.pages)
        add = QPushButton(theme.icon("plus"), "Тетрадь")
        add.clicked.connect(lambda: self._add_row("", None))
        remove = QPushButton(theme.icon("minus"), "Убрать")
        remove.clicked.connect(
            lambda: self.notebooks.removeRow(self.notebooks.currentRow())
        )
        notebook_buttons = QHBoxLayout()
        notebook_buttons.addWidget(add)
        notebook_buttons.addWidget(remove)
        notebook_buttons.addStretch(1)
        new_entries = QLabel("Новые записи попадают в последнюю тетрадь списка.")
        new_entries.setProperty("role", "muted")
        self.instructions = QPlainTextEdit(info.instructions)
        self.instructions.setPlaceholderText(INSTRUCTIONS_HINT)
        self.inbox_watch = QLineEdit(str(info.inbox_watch or ""))
        self.inbox_watch.setPlaceholderText(
            "папка, куда телефон кладёт фото (iCloud Drive, Google Drive, Syncthing)"
        )
        choose = QPushButton("Выбрать…")
        choose.clicked.connect(self._choose_folder)
        watch_row = QHBoxLayout()
        watch_row.addWidget(self.inbox_watch, 1)
        watch_row.addWidget(choose)
        form = QFormLayout(self)
        form.addRow("Имя", self.name)
        notebooks = QVBoxLayout()
        notebooks.addWidget(self.notebooks)
        notebooks.addLayout(notebook_buttons)
        notebooks.addWidget(new_entries)
        form.addRow("Тетради", notebooks)
        form.addRow("Для модели", self.instructions)
        form.addRow("Фото с телефона", watch_row)

    def info(self) -> JournalInfo:
        notebooks = []
        for row in range(self.notebooks.rowCount()):
            name = (self.notebooks.item(row, 0) or QTableWidgetItem("")).text().strip()
            pages = (self.notebooks.item(row, 1) or QTableWidgetItem("")).text().strip()
            if name:
                notebooks.append(
                    Notebook(name, int(pages) if pages.isdigit() else None)
                )
        folder = self.inbox_watch.text().strip()
        return replace(
            self._info,
            name=self.name.text().strip() or self._info.name,
            notebooks=tuple(notebooks),
            instructions=self.instructions.toPlainText().strip(),
            inbox_watch=Path(folder).expanduser() if folder else None,
        )

    def _add_row(self, name: str, pages: int | None) -> None:
        row = self.notebooks.rowCount()
        self.notebooks.insertRow(row)
        self.notebooks.setItem(row, 0, QTableWidgetItem(name))
        self.notebooks.setItem(
            row, 1, QTableWidgetItem("" if pages is None else str(pages))
        )

    def _choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Папка с фото телефона", self.inbox_watch.text()
        )
        if folder:
            self.inbox_watch.setText(folder)


class UpdatesTab(QWidget):
    check_requested = Signal()

    def __init__(self):
        super().__init__()
        self.at_start = QCheckBox("Проверять обновления при запуске")
        self.at_start.setChecked(settings.flag(settings.CHECK_UPDATES, True))
        self.prereleases = QCheckBox("Предлагать бета-версии")
        self.prereleases.setChecked(settings.flag(settings.PRERELEASES, False))
        now = QPushButton(theme.icon("update"), "Проверить сейчас")
        now.clicked.connect(self.check_requested)
        layout = QVBoxLayout(self)
        layout.addWidget(self.at_start)
        layout.addWidget(self.prereleases)
        layout.addWidget(now, 0, Qt.AlignLeft)
        layout.addStretch(1)

    def save(self) -> None:
        settings.set_flag(settings.CHECK_UPDATES, self.at_start.isChecked())
        settings.set_flag(settings.PRERELEASES, self.prereleases.isChecked())


class SettingsDialog(QDialog):
    check_updates_requested = Signal()

    def __init__(
        self,
        journal: JournalModel,
        providers: ProvidersModel,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._journal = journal
        self.setWindowTitle("Настройки")
        self.resize(760, 600)
        self.models = ModelsTab(providers)
        self.journal_tab = JournalTab(journal.info)
        self.updates = UpdatesTab()
        self.updates.check_requested.connect(self.check_updates_requested)
        tabs = QTabWidget()
        tabs.addTab(self.models, "Модели")
        tabs.addTab(self.journal_tab, "Журнал")
        tabs.addTab(self.updates, "Обновления")
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        layout.addWidget(buttons)

    def accept(self) -> None:
        info = self.journal_tab.info()
        if info != self._journal.info:
            self._journal.update_info(info)
        self.updates.save()
        super().accept()
