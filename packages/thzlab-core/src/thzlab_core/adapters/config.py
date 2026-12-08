"""Settings: the journal's `thzlab.toml`, and the program's model servers
(`providers.toml` in the person's settings folder, keys in the system's keyring)."""

from __future__ import annotations

import os
from pathlib import Path

import keyring
import keyring.errors
import msgspec
import platformdirs

from thzlab_core.adapters.atomic import write_atomic
from thzlab_core.application.errors import JournalError, NotAJournal
from thzlab_core.application.providers import Provider
from thzlab_core.domain.info import JournalInfo, Notebook, SavedSearch

JOURNAL_FILE = "thzlab.toml"
PROVIDERS_FILE = "providers.toml"
KEYRING_SERVICE = "thzlab"
# Another settings folder for the program (tests, a second setup)
CONFIG_DIR_VARIABLE = "THZLAB_CONFIG_DIR"


def program_config_dir() -> Path:
    override = os.environ.get(CONFIG_DIR_VARIABLE)
    if override:
        return Path(override)
    return Path(platformdirs.user_config_dir("ThzLab", appauthor=False))


class _NotebookFile(msgspec.Struct, omit_defaults=True):
    name: str
    pages: int | None = None


class _SearchFile(msgspec.Struct):
    name: str
    query: str


class _JournalFile(msgspec.Struct, omit_defaults=True):
    name: str = ""
    instructions: str = ""
    inbox_watch: str = ""
    notebooks: list[_NotebookFile] = msgspec.field(default_factory=list)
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
        watch = Path(data.inbox_watch).expanduser() if data.inbox_watch else None
        return JournalInfo(
            name=data.name or self._root.name,
            root=self._root,
            notebooks=tuple(Notebook(n.name, n.pages) for n in data.notebooks),
            instructions=data.instructions,
            inbox_watch=self._root / watch
            if watch and not watch.is_absolute()
            else watch,
            searches=tuple(SavedSearch(s.name, s.query) for s in data.searches),
        )

    def save(self, info: JournalInfo) -> None:
        data = _JournalFile(
            name=info.name,
            instructions=info.instructions,
            inbox_watch=str(info.inbox_watch) if info.inbox_watch else "",
            notebooks=[_NotebookFile(n.name, n.pages) for n in info.notebooks],
            searches=[_SearchFile(s.name, s.query) for s in info.searches],
        )
        write_atomic(self._file, msgspec.toml.encode(data))


class _ProviderFile(msgspec.Struct):
    name: str
    base_url: str
    model: str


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
        providers = [Provider(p.name, p.base_url, p.model) for p in data.providers]
        return providers, data.default or None

    def save(self, providers: list[Provider], default: str | None) -> None:
        data = _ProvidersFile(
            default=default or "",
            providers=[_ProviderFile(p.name, p.base_url, p.model) for p in providers],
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
