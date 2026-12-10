"""Settings: the models that read pages (APIs with keys kept in the system's keyring,
Codex through its ACP adapter), the journal (name, instructions for the model), its
tags, the Telegram bot (its token, the people it talks to, started and stopped here) and
updates."""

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
    QRadioButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from thzlab_core.application.bot import username
from thzlab_core.application.errors import BotError, JournalError
from thzlab_core.application.providers import CODEX_COMMAND, Kind, Provider
from thzlab_core.domain.entry import normalize_label
from thzlab_core.domain.info import JournalInfo

from thzlab_gui import settings, theme
from thzlab_gui.models.bot import BotModel, BotState
from thzlab_gui.models.journal import JournalModel
from thzlab_gui.models.providers import ProvidersModel
from thzlab_gui.widgets.chips import ChipInput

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
        self.instructions = QPlainTextEdit(info.instructions)
        self.instructions.setPlaceholderText(INSTRUCTIONS_HINT)
        form = QFormLayout(self)
        form.addRow("Имя", self.name)
        form.addRow("Для модели", self.instructions)

    def apply(self, info: JournalInfo) -> JournalInfo:
        """`info` with what this tab sets."""
        return replace(
            info,
            name=self.name.text().strip() or info.name,
            instructions=self.instructions.toPlainText().strip(),
        )


MODEL_TAGS_RULE = (
    "Модели называют теги, которые вы завели здесь или которые есть у записей. "
    "Новый тег модели — одно-два слова без цифр; он сразу попадает в список журнала: "
    "лишний уберите у записи или удалите здесь."
)
MOST_NEW_TAGS = 5


class TagsTab(QWidget):
    """Whether the model may make tags of its own and how many an entry, then the
    journal's tags, made, renamed and deleted by a person at once (renaming and
    deleting change every entry with the tag)."""

    def __init__(self, journal: JournalModel):
        super().__init__()
        self._journal = journal
        info = journal.info
        heading = QLabel("Теги от модели")
        heading.setProperty("role", "heading")
        self.known_only = QRadioButton("Только из тегов журнала")
        self.model_tags = QRadioButton("Может предлагать новые, не больше")
        (self.model_tags if info.model_tags else self.known_only).setChecked(True)
        self.limit = QSpinBox()
        self.limit.setRange(1, MOST_NEW_TAGS)
        self.limit.setValue(info.model_tags_limit)
        self.limit.setSuffix(" на запись")
        self.limit.setEnabled(info.model_tags)
        self.model_tags.toggled.connect(self.limit.setEnabled)
        new = QHBoxLayout()
        new.addWidget(self.model_tags)
        new.addWidget(self.limit)
        new.addStretch(1)
        rule = QLabel(MODEL_TAGS_RULE)
        rule.setWordWrap(True)
        rule.setProperty("role", "muted")
        listed = QLabel("Теги журнала")
        listed.setProperty("role", "heading")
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
        layout.addWidget(heading)
        layout.addWidget(self.known_only)
        layout.addLayout(new)
        layout.addWidget(rule)
        layout.addSpacing(8)
        layout.addWidget(listed)
        layout.addWidget(self.list, 1)
        layout.addLayout(buttons)
        self.refresh()

    def apply(self, info: JournalInfo) -> JournalInfo:
        return replace(
            info,
            model_tags=self.model_tags.isChecked(),
            model_tags_limit=self.limit.value(),
        )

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


BOT_HINT = (
    "Фото, присланные боту в Telegram, модель читает вместе и делает из них записи "
    "этого журнала: страницы — текстом, фото установки и приборов — фото записи "
    "(подпись к фото подскажет модели, что на нём). Бот отвечает только людям "
    "из списка; остальным не отвечает вовсе. Создайте бота у @BotFather и вставьте "
    "его токен. Бот работает, пока открыто окно."
)
TOKEN_SAVED = "токен сохранён: оставьте пустым, чтобы не менять"
TOKEN_NEW = "токен от @BotFather (хранится в связке ключей системы)"
NOT_INSTALLED = (
    "Бот не установлен: в этой сборке нет программы thzlab-bot "
    "(из PyPI: uv tool install 'thzlab[all]')."
)


class BotTab(QWidget):
    """The Telegram bot: its token, the people it talks to (Telegram usernames), whether
    it starts with the window; started and stopped here, its state shown."""

    def __init__(self, bot: BotModel):
        super().__init__()
        self._bot = bot
        setup = bot.setup()
        hint = QLabel(BOT_HINT)
        hint.setWordWrap(True)
        hint.setProperty("role", "muted")
        self.token = QLineEdit()
        self.token.setEchoMode(QLineEdit.Password)
        self.admins = ChipInput(self._username, placeholder="username, Enter")
        self.admins.set_values(setup.admins)
        self.at_start = QCheckBox("Запускать вместе с окном")
        self.at_start.setChecked(settings.flag(settings.BOT_AT_START, False))
        form = QFormLayout()
        form.addRow("Токен", self.token)
        form.addRow("Кому отвечает", self.admins)
        form.addRow("", self.at_start)
        self.state = QLabel()
        self.state.setWordWrap(True)
        self.state.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.start = QPushButton(theme.icon("play"), "Запустить")
        self.start.setProperty("accent", "true")
        self.start.clicked.connect(self._start)
        self.stop = QPushButton(theme.icon("stop"), "Остановить")
        self.stop.clicked.connect(bot.stop)
        self.restart = QPushButton(theme.icon("restart"), "Перезапустить")
        self.restart.clicked.connect(self._restart)
        self.forget = QPushButton(theme.icon("key-remove"), "Забыть токен")
        self.forget.clicked.connect(bot.forget_token)
        buttons = QHBoxLayout()
        buttons.addWidget(self.forget)
        buttons.addStretch(1)
        buttons.addWidget(self.restart)
        buttons.addWidget(self.stop)
        buttons.addWidget(self.start)
        self.result = QLabel()
        self.result.setWordWrap(True)
        self.result.setProperty("role", "muted")
        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addLayout(form)
        layout.addWidget(self.state)
        layout.addLayout(buttons)
        layout.addWidget(self.result)
        layout.addStretch(1)
        bot.changed.connect(self.refresh)
        self.refresh()

    def save(self) -> None:
        """The token typed, the people, starting with the window. Raises BotError for
        a token or a name Telegram would not take (nothing is saved then)."""
        typed = self.admins.field.text().strip()
        names = [*self.admins.values, *([typed] if typed else [])]
        setup = self._bot.save(self.token.text(), names)
        self.admins.set_values(setup.admins)
        self.admins.field.clear()
        self.token.clear()
        settings.set_flag(settings.BOT_AT_START, self.at_start.isChecked())

    def refresh(self) -> None:
        bot = self._bot
        setup = bot.setup()
        self.token.setPlaceholderText(TOKEN_SAVED if setup.has_token else TOKEN_NEW)
        self.forget.setEnabled(setup.has_token)
        self.start.setEnabled(bot.installed and not bot.running)
        self.stop.setEnabled(bot.running)
        self.restart.setEnabled(bot.running)
        self.state.setText(state_text(bot))

    def _start(self) -> None:
        if self._saved():
            self._bot.start()

    def _restart(self) -> None:
        if self._saved():
            self._bot.restart()

    def _saved(self) -> bool:
        """The form saved and the bot can run with it; else `result` says why."""
        try:
            self.save()
        except BotError as error:
            self.result.setText(str(error))
            return False
        if not self._bot.setup().ready:
            self.result.setText("Боту нужны токен и хотя бы один человек в списке.")
            return False
        self.result.clear()
        return True

    def _username(self, text: str) -> str:
        """A name typed as a chip, as the bot compares it; empty (no chip) for one
        Telegram would not take, told why."""
        try:
            name = username(text)
        except BotError as error:
            self.result.setText(str(error))
            return ""
        self.result.clear()
        return name


def state_text(bot: BotModel) -> str:
    """How the bot is doing, for a person."""
    if not bot.installed:
        return NOT_INSTALLED
    match bot.state:
        case BotState.STARTING:
            return "Запускается…"
        case BotState.RUNNING:
            return f"Работает: @{bot.username} — t.me/{bot.username}"
        case BotState.STOPPING:
            return "Перезапускается…" if bot.restarting else "Останавливается…"
        case BotState.FAILED:
            return f"Не работает: {bot.message}"
    return "Остановлен."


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
        bot: BotModel,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._journal = journal
        self.setWindowTitle("Настройки")
        self.resize(760, 600)
        self.models = ModelsTab(providers)
        self.journal_tab = JournalTab(journal.info)
        self.tags_tab = TagsTab(journal)
        self.bot_tab = BotTab(bot)
        self.updates = UpdatesTab()
        self.updates.check_requested.connect(self.check_updates_requested)
        tabs = QTabWidget()
        tabs.addTab(self.models, "Модели")
        tabs.addTab(self.journal_tab, "Журнал")
        tabs.addTab(self.tags_tab, "Теги")
        tabs.addTab(self.bot_tab, "Telegram")
        tabs.addTab(self.updates, "Обновления")
        self.tabs = tabs
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        layout.addWidget(buttons)

    def accept(self) -> None:
        try:
            self.bot_tab.save()
        except BotError as error:
            self.tabs.setCurrentWidget(self.bot_tab)
            QMessageBox.warning(self, "Telegram", str(error))
            return
        # Onto the journal as it is now: the tags tab changed it already
        info = self.tags_tab.apply(self.journal_tab.apply(self._journal.info))
        if info != self._journal.info:
            self._journal.update_info(info)
        self.updates.save()
        super().accept()
