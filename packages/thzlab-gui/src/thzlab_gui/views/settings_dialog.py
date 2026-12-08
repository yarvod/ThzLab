"""Settings: the models that read pages (APIs with keys kept in the system's keyring,
Codex through its ACP adapter), the journal (name, paper notebooks, instructions for the
model), its tags and updates."""

from __future__ import annotations

from dataclasses import dataclass, replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from thzlab_core.application.errors import JournalError
from thzlab_core.application.providers import CODEX_COMMAND, Kind, Provider
from thzlab_core.domain.entry import normalize_label
from thzlab_core.domain.info import JournalInfo, Notebook

from thzlab_gui import settings, theme
from thzlab_gui.models.journal import JournalModel
from thzlab_gui.models.providers import ProvidersModel

PROVIDER = Qt.UserRole + 1
TAG = Qt.UserRole + 2
INSTRUCTIONS_HINT = (
    "Язык записей, обозначения и сокращения: «Записи на русском. Vb — напряжение "
    "смещения, I — ток смесителя в мкА, LO — гетеродин»."
)


@dataclass(frozen=True)
class KindLook:
    """How a kind of model is set up in the tab."""

    title: str
    hint: str
    model_hint: str
    fields: tuple[str, ...]  # the tab's fields of this kind, by attribute
    key_note: bool  # tell when it has no key


KINDS = {
    Kind.API: KindLook(
        "API (OpenAI-совместимый)",
        "Любой сервер с OpenAI-совместимым API и моделью, которая видит картинки: "
        "OpenAI, Gemini, OpenRouter, vLLM, Ollama…",
        "gpt-4.1, gemini-2.5-pro, …",
        ("base_url", "key"),
        True,
    ),
    Kind.CODEX: KindLook(
        "Codex (через ACP)",
        "Codex через его адаптер ACP (codex-acp): входит вашим аккаунтом "
        "(в терминале один раз `codex login`), ключ не нужен. Адаптер ставит npx из "
        "Node.js, или впишите свою команду. Codex читает страницы только для чтения.",
        "пусто — модель Codex по умолчанию",
        ("command",),
        False,
    ),
}


class ModelsTab(QWidget):
    def __init__(self, providers: ProvidersModel):
        super().__init__()
        self._providers = providers
        self.list = QListWidget()
        self.list.currentItemChanged.connect(self._chosen)
        self.kind = QComboBox()
        for kind, look in KINDS.items():
            self.kind.addItem(look.title, kind)
        self.kind.currentIndexChanged.connect(self._show_kind)
        self.name = QLineEdit()
        self.base_url = QLineEdit()
        self.base_url.setPlaceholderText("https://api.openai.com/v1")
        self.command = QLineEdit()
        self.command.setPlaceholderText(CODEX_COMMAND)
        self.model = QLineEdit()
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("ключ API (хранится в связке ключей системы)")
        self.default = QCheckBox("Основной: им распознаются страницы")
        self.form = QFormLayout()
        self.form.addRow("Тип", self.kind)
        self.form.addRow("Имя", self.name)
        self.form.addRow("Адрес API", self.base_url)
        self.form.addRow("Команда адаптера", self.command)
        self.form.addRow("Модель", self.model)
        self.form.addRow("Ключ", self.key)
        self.form.addRow("", self.default)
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
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setProperty("role", "muted")
        layout = QVBoxLayout(self)
        layout.addWidget(self.list, 1)
        layout.addLayout(self.form)
        layout.addWidget(self.hint)
        layout.addLayout(buttons)
        layout.addWidget(self.result)
        providers.changed.connect(self.refresh)
        providers.checked.connect(self._checked)
        self._show_kind()
        self.refresh()

    @property
    def chosen_kind(self) -> Kind:
        return Kind(self.kind.currentData())  # Qt gives a StrEnum back as a str

    def refresh(self) -> None:
        chosen = self._current_name()
        default = self._providers.default()
        self.list.clear()
        for provider in self._providers.all():
            mark = "★ " if default and provider.name == default.name else ""
            no_key = KINDS[provider.kind].key_note and not provider.has_key
            model = provider.model or "своя модель"
            item = QListWidgetItem(
                f"{mark}{provider.name} — {model} @ {provider.where}"
                + ("  · без ключа" if no_key else "")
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
        self.kind.setCurrentIndex(self.kind.findData(provider.kind))
        self.name.setText(provider.name)
        self.base_url.setText(provider.base_url)
        self.command.setText(provider.command)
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
        for field in (self.name, self.base_url, self.command, self.model, self.key):
            field.clear()
        self.default.setChecked(not self._providers.all())
        self.remove.setEnabled(False)
        self.check.setEnabled(False)

    def _save(self) -> None:
        kind = self.chosen_kind
        given = {field: getattr(self, field).text() for field in KINDS[kind].fields}
        try:
            provider = self._providers.add(
                self.name.text(),
                given.get("base_url", ""),
                self.model.text(),
                given.get("key", ""),
                self.default.isChecked(),
                kind=kind,
                command=given.get("command", ""),
            )
        except JournalError as error:
            self.result.setText(str(error))
            return
        self.result.setText(f"Сервер {provider.name} сохранён")
        self._select(provider.name)

    def _show_kind(self) -> None:
        """The fields of the kind chosen, its hint."""
        look = KINDS[self.chosen_kind]
        for field in {f for each in KINDS.values() for f in each.fields}:
            self.form.setRowVisible(getattr(self, field), field in look.fields)
        self.model.setPlaceholderText(look.model_hint)
        self.hint.setText(look.hint)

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
        self.name = QLineEdit(info.name)
        self.notebooks = QListWidget()
        for notebook in info.notebooks:
            self._add_row(notebook.name)
        add = QPushButton(theme.icon("plus"), "Тетрадь")
        add.clicked.connect(self._add_new)
        remove = QPushButton(theme.icon("minus"), "Убрать")
        remove.clicked.connect(
            lambda: self.notebooks.takeItem(self.notebooks.currentRow())
        )
        notebook_buttons = QHBoxLayout()
        notebook_buttons.addWidget(add)
        notebook_buttons.addWidget(remove)
        notebook_buttons.addStretch(1)
        new_entries = QLabel(
            "Тетрадь — бумажный журнал, откуда страницы: запись помнит тетрадь и "
            "номера страниц, чтобы найти оригинал. Новые записи попадают в последнюю "
            "тетрадь списка."
        )
        new_entries.setWordWrap(True)
        new_entries.setProperty("role", "muted")
        self.instructions = QPlainTextEdit(info.instructions)
        self.instructions.setPlaceholderText(INSTRUCTIONS_HINT)
        form = QFormLayout(self)
        form.addRow("Имя", self.name)
        notebooks = QVBoxLayout()
        notebooks.addWidget(self.notebooks)
        notebooks.addLayout(notebook_buttons)
        notebooks.addWidget(new_entries)
        form.addRow("Тетради", notebooks)
        form.addRow("Для модели", self.instructions)

    def apply(self, info: JournalInfo) -> JournalInfo:
        """`info` with what this tab sets."""
        names = [
            self.notebooks.item(i).text().strip() for i in range(self.notebooks.count())
        ]
        return replace(
            info,
            name=self.name.text().strip() or info.name,
            notebooks=tuple(Notebook(n) for n in dict.fromkeys(names) if n),
            instructions=self.instructions.toPlainText().strip(),
        )

    def _add_row(self, name: str) -> QListWidgetItem:
        item = QListWidgetItem(name)
        item.setFlags(item.flags() | Qt.ItemIsEditable)
        self.notebooks.addItem(item)
        return item

    def _add_new(self) -> None:
        item = self._add_row("")
        self.notebooks.setCurrentItem(item)
        self.notebooks.editItem(item)


class TagsTab(QWidget):
    """The journal's tags, made, renamed and deleted by a person at once (renaming and
    deleting change every entry with the tag), and whether the model may make its own.
    """

    def __init__(self, journal: JournalModel):
        super().__init__()
        self._journal = journal
        self.model_tags = QCheckBox("Модель может придумывать новые теги")
        self.model_tags.setChecked(journal.info.model_tags)
        rule = QLabel(
            "Выключено: модель ставит только теги из этого списка (или никаких, пока "
            "список пуст). Включено: может добавить свои."
        )
        rule.setWordWrap(True)
        rule.setProperty("role", "muted")
        self.list = QListWidget()
        self.list.currentItemChanged.connect(self._chosen)
        add = QPushButton(theme.icon("plus"), "Новый тег…")
        add.clicked.connect(self._add)
        self.rename = QPushButton(theme.icon("pencil-outline"), "Переименовать…")
        self.rename.clicked.connect(self._rename)
        self.delete = QPushButton(theme.icon("trash-can-outline"), "Удалить")
        self.delete.clicked.connect(self._delete)
        buttons = QHBoxLayout()
        buttons.addWidget(add)
        buttons.addWidget(self.rename)
        buttons.addWidget(self.delete)
        buttons.addStretch(1)
        layout = QVBoxLayout(self)
        layout.addWidget(self.model_tags)
        layout.addWidget(rule)
        layout.addWidget(self.list, 1)
        layout.addLayout(buttons)
        self.refresh()

    def apply(self, info: JournalInfo) -> JournalInfo:
        return replace(info, model_tags=self.model_tags.isChecked())

    def refresh(self, chosen: str | None = None) -> None:
        self.list.clear()
        for facet in self._journal.journal.tags():
            item = QListWidgetItem(
                f"#{facet.value}    {facet.count} зап."
                if facet.count
                else f"#{facet.value}"
            )
            item.setData(TAG, facet)
            self.list.addItem(item)
            if facet.value == chosen:
                self.list.setCurrentItem(item)
        self._chosen(self.list.currentItem())

    def _current(self):
        item = self.list.currentItem()
        return item.data(TAG) if item else None

    def _chosen(self, item: QListWidgetItem | None) -> None:
        self.rename.setEnabled(item is not None)
        self.delete.setEnabled(item is not None)

    def _add(self) -> None:
        name, ok = QInputDialog.getText(self, "Новый тег", "Тег:")
        if ok and name.strip():
            self._act(lambda: self._journal.add_tag(name))

    def _rename(self) -> None:
        facet = self._current()
        if facet is None:
            return
        name, ok = QInputDialog.getText(
            self, "Переименовать тег", f"Новое имя #{facet.value}:", text=facet.value
        )
        if ok and name.strip() and name.strip() != facet.value:
            self._act(lambda: self._journal.rename_tag(facet.value, name) or name)

    def _delete(self) -> None:
        facet = self._current()
        if facet is None:
            return
        where = f" и из {facet.count} записей" if facet.count else ""
        answer = QMessageBox.question(
            self, "Удалить тег", f"Удалить тег #{facet.value} из журнала{where}?"
        )
        if answer == QMessageBox.Yes:
            self._act(lambda: self._journal.delete_tag(facet.value))

    def _act(self, action) -> None:
        try:
            chosen = action()
        except JournalError as error:
            QMessageBox.warning(self, "Теги", str(error))
            return
        self.refresh(normalize_label(chosen) if isinstance(chosen, str) else None)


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
        self.tags_tab = TagsTab(journal)
        self.updates = UpdatesTab()
        self.updates.check_requested.connect(self.check_updates_requested)
        tabs = QTabWidget()
        tabs.addTab(self.models, "Модели")
        tabs.addTab(self.journal_tab, "Журнал")
        tabs.addTab(self.tags_tab, "Теги")
        tabs.addTab(self.updates, "Обновления")
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        layout.addWidget(buttons)

    def accept(self) -> None:
        # Onto the journal as it is now: the tags tab changed it already
        info = self.tags_tab.apply(self.journal_tab.apply(self._journal.info))
        if info != self._journal.info:
            self._journal.update_info(info)
        self.updates.save()
        super().accept()
