"""Where the adapters are put together: open a journal, make one, find one, and the
person's model servers.

    from thzlab_core.compose import open_journal
    journal = open_journal("~/journal")
    for hit in journal.search("#iv from:2026-11"):
        print(hit.entry.title)
"""

from __future__ import annotations

from pathlib import Path

from thzlab_core.adapters.clock import SystemClock
from thzlab_core.adapters.config import (
    JOURNAL_FILE,
    KeyringKeys,
    ProvidersFile,
    TomlConfig,
    program_config_dir,
)
from thzlab_core.adapters.files import (
    DERIVED,
    ENTRIES,
    INBOX,
    TRASH,
    FileStore,
    InboxFolder,
)
from thzlab_core.adapters.images import PillowImages
from thzlab_core.adapters.openai_digitizer import OpenAIDigitizer
from thzlab_core.adapters.simulated import SimulatedDigitizer
from thzlab_core.adapters.sqlite_index import SqliteIndex
from thzlab_core.application.errors import JournalError
from thzlab_core.application.journal import Journal
from thzlab_core.application.providers import Provider, Providers
from thzlab_core.domain.info import JournalInfo

INDEX_FILE = "index.sqlite"
# What a journal kept in git leaves out: derived files and the trash
_GITIGNORE = f"{DERIVED}/\n{TRASH}/\n"


def find_journal(start: Path | str | None = None) -> Path | None:
    """The journal this folder is in: the nearest one up from it with a `thzlab.toml`."""
    folder = Path(start or Path.cwd()).expanduser().resolve()
    for candidate in (folder, *folder.parents):
        if (candidate / JOURNAL_FILE).is_file():
            return candidate
    return None


def open_journal(
    path: Path | str, *, simulate: bool = False, config_dir: Path | None = None
) -> Journal:
    """A journal ready to use, its index brought up to its files. `simulate` reads pages
    with a model that answers at once, without a network. Raises NotAJournal."""
    root = Path(path).expanduser().resolve()
    config = TomlConfig(root)
    digitizer = _simulated if simulate else open_providers(config_dir).digitizer
    journal = Journal(
        config=config,
        entries=FileStore(root),
        inbox=InboxFolder(root),
        index=SqliteIndex(root / DERIVED / INDEX_FILE),
        images=PillowImages(root / DERIVED),
        clock=SystemClock(),
        digitizer=digitizer,
    )
    journal.sync()
    return journal


def init_journal(
    path: Path | str,
    name: str = "",
    *,
    simulate: bool = False,
    config_dir: Path | None = None,
) -> Journal:
    """A new journal in a folder (made if missing); its name is the folder's by default."""
    root = Path(path).expanduser().resolve()
    if (root / JOURNAL_FILE).exists():
        raise JournalError(f"{root} is a journal already")
    for folder in (ENTRIES, INBOX):
        (root / folder).mkdir(parents=True, exist_ok=True)
    TomlConfig(root).save(JournalInfo(name=name.strip() or root.name, root=root))
    gitignore = root / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text(_GITIGNORE, encoding="utf-8")
    return open_journal(root, simulate=simulate, config_dir=config_dir)


def open_providers(config_dir: Path | None = None) -> Providers:
    """The person's model servers (`providers.toml` of the program, keys in the keyring)."""
    return Providers(
        ProvidersFile(config_dir or program_config_dir()), KeyringKeys(), _openai
    )


def _simulated(provider: str | None) -> SimulatedDigitizer:
    return SimulatedDigitizer()


def _openai(provider: Provider, key: str | None) -> OpenAIDigitizer:
    return OpenAIDigitizer(provider.base_url, provider.model, key)
