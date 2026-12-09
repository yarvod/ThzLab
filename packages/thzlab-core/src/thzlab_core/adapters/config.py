"""Settings: the journal's `thzlab.toml`, and the program's model servers
(`providers.toml` in the person's settings folder, keys in the system's keyring), its
Telegram bot (`bot.toml`, the token in the keyring) and where its log goes."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated

import keyring
import keyring.errors
import msgspec
import platformdirs

from thzlab_core.adapters.atomic import write_atomic
from thzlab_core.application.errors import JournalError, NotAJournal
from thzlab_core.application.providers import Kind, Provider
from thzlab_core.domain.info import JournalInfo, SavedSearch

JOURNAL_FILE = "thzlab.toml"
PROVIDERS_FILE = "providers.toml"
BOT_FILE = "bot.toml"
LOG_FILE = "thzlab.log"
KEYRING_SERVICE = "thzlab"
# The bot's token apart from the keys of model servers, which are named by the person
BOT_KEYRING_SERVICE = "thzlab-bot"
# Another settings folder for the program (tests, a second setup)
CONFIG_DIR_VARIABLE = "THZLAB_CONFIG_DIR"


def program_config_dir() -> Path:
    override = os.environ.get(CONFIG_DIR_VARIABLE)
    if override:
        return Path(override)
    return Path(platformdirs.user_config_dir("ThzLab", appauthor=False))


def program_log_file() -> Path:
    """The program's log: in the person's log folder, or in the settings folder the
    tests (or a second setup) name."""
    override = os.environ.get(CONFIG_DIR_VARIABLE)
    folder = (
        Path(override) / "logs"
        if override
        else Path(platformdirs.user_log_dir("ThzLab", appauthor=False))
    )
    return folder / LOG_FILE


class _SearchFile(msgspec.Struct):
    name: str
    query: str


class _JournalFile(msgspec.Struct, omit_defaults=True):
    name: str = ""
    instructions: str = ""
    model_tags: bool = False
    model_tags_limit: Annotated[int, msgspec.Meta(ge=1)] = 1
    tags: list[str] = msgspec.field(default_factory=list)
    searches: list[_SearchFile] = msgspec.field(default_factory=list)


class TomlConfig:
    """A journal's `thzlab.toml`."""

    def __init__(self, root: Path):
        self._root = root
        self._file = root / JOURNAL_FILE

    def load(self) -> JournalInfo:
        try:
            data = msgspec.toml.decode(self._file.read_bytes(), type=_JournalFile)
        except FileNotFoundError:
            raise NotAJournal(
                f"{self._root} is not a journal (no {JOURNAL_FILE}): `thzlab init` makes one"
            ) from None
        except msgspec.DecodeError as error:
            raise JournalError(f"{self._file}: {error}") from error
        return JournalInfo(
            name=data.name or self._root.name,
            root=self._root,
            instructions=data.instructions,
            tags=tuple(data.tags),
            model_tags=data.model_tags,
            model_tags_limit=data.model_tags_limit,
            searches=tuple(SavedSearch(s.name, s.query) for s in data.searches),
        )

    def save(self, info: JournalInfo) -> None:
        data = _JournalFile(
            name=info.name,
            instructions=info.instructions,
            model_tags=info.model_tags,
            model_tags_limit=info.model_tags_limit,
            tags=list(info.tags),
            searches=[_SearchFile(s.name, s.query) for s in info.searches],
        )
        write_atomic(self._file, msgspec.toml.encode(data))


class _ProviderFile(msgspec.Struct, omit_defaults=True):
    name: str
    base_url: str = ""
    model: str = ""
    kind: str = Kind.API.value
    command: str = ""

    @staticmethod
    def of(provider: Provider) -> "_ProviderFile":
        return _ProviderFile(
            provider.name,
            provider.base_url,
            provider.model,
            provider.kind.value,
            provider.command,
        )

    def provider(self) -> Provider:
        return Provider(
            self.name,
            self.base_url,
            self.model,
            kind=Kind(self.kind),
            command=self.command,
        )


class _ProvidersFile(msgspec.Struct, omit_defaults=True):
    default: str = ""
    providers: list[_ProviderFile] = msgspec.field(default_factory=list)


class ProvidersFile:
    """`providers.toml`: the servers without their keys."""

    def __init__(self, folder: Path):
        self._file = folder / PROVIDERS_FILE

    def load(self) -> tuple[list[Provider], str | None]:
        try:
            data = msgspec.toml.decode(self._file.read_bytes(), type=_ProvidersFile)
        except FileNotFoundError:
            return [], None
        except msgspec.DecodeError as error:
            raise JournalError(f"{self._file}: {error}") from error
        try:
            providers = [p.provider() for p in data.providers]
        except ValueError as error:  # a kind this version does not know
            raise JournalError(f"{self._file}: {error}") from error
        return providers, data.default or None

    def save(self, providers: list[Provider], default: str | None) -> None:
        data = _ProvidersFile(
            default=default or "",
            providers=[_ProviderFile.of(p) for p in providers],
        )
        write_atomic(self._file, msgspec.toml.encode(data))


class KeyringKeys:
    """Keys of model servers in the system's keyring, never in a file."""

    def __init__(self, service: str = KEYRING_SERVICE):
        self._service = service

    def get(self, name: str) -> str | None:
        return keyring.get_password(self._service, name)

    def set(self, name: str, key: str) -> None:
        keyring.set_password(self._service, name, key)

    def delete(self, name: str) -> None:
        try:
            keyring.delete_password(self._service, name)
        except keyring.errors.PasswordDeleteError:
            pass  # it had no key


class _BotFile(msgspec.Struct, omit_defaults=True):
    admins: list[str] = msgspec.field(default_factory=list)


class BotFile:
    """`bot.toml`: the people the Telegram bot talks to (its token is in the keyring)."""

    def __init__(self, folder: Path):
        self._file = folder / BOT_FILE

    def load(self) -> tuple[str, ...]:
        try:
            data = msgspec.toml.decode(self._file.read_bytes(), type=_BotFile)
        except FileNotFoundError:
            return ()
        except msgspec.DecodeError as error:
            raise JournalError(f"{self._file}: {error}") from error
        return tuple(data.admins)

    def save(self, admins: tuple[str, ...]) -> None:
        write_atomic(self._file, msgspec.toml.encode(_BotFile(list(admins))))
