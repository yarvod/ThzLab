"""What the journal needs from outside — files, the index, photos, the model, the clock —
and adapters give it."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Protocol

from thzlab_core.domain.attachment import Attachment
from thzlab_core.domain.digitized import Attempt, DigitizeContext, Digitization
from thzlab_core.domain.entry import Entry, EntrySummary, Version
from thzlab_core.domain.grouping import InboxItem
from thzlab_core.domain.info import JournalInfo
from thzlab_core.domain.query import Facets, Hit, Query, TableRef


class Clock(Protocol):
    def now(self) -> datetime:
        """The time now, aware of the local time zone, to the second."""


class ConfigStore(Protocol):
    """The journal's `thzlab.toml`."""

    def load(self) -> JournalInfo:
        ...

    def save(self, info: JournalInfo) -> None:
        ...


class EntryStore(Protocol):
    """Entries as folders of files."""

    def stamps(self) -> dict[str, str]:
        """Every entry's id and the stamp of its `entry.md`: a stamp changes when the
        file does."""

    def exists(self, entry_id: str) -> bool:
        ...

    def read(self, entry_id: str) -> Entry:
        """Raises EntryNotFound, BrokenEntry."""

    def write(self, entry: Entry, keep_history: bool) -> str:
        """Write `entry.md` (the previous one into `.history/` when asked) and `data.json`;
        the new stamp."""

    def create(
        self, entry: Entry, files: Sequence[Path], copied: Collection[Path] = ()
    ) -> tuple[Entry, str]:
        """Write a new entry, these photos its pages (as `add_pages` puts them): the
        entry with them, and its stamp. All of it or nothing: raises PhotosNotTaken."""

    def entry_dir(self, entry_id: str) -> Path:
        ...

    def entry_file(self, entry_id: str) -> Path:
        ...

    def add_pages(
        self, entry_id: str, files: Sequence[Path], copied: Collection[Path] = ()
    ) -> tuple[str, ...]:
        """Move photos into the entry's `pages/`, those among `copied` staying where
        they are; their names relative to its folder. Here and in the three below all
        of them go or none: raises PhotosNotTaken."""

    def copy_pages(self, entry_id: str, files: Sequence[Path]) -> tuple[str, ...]:
        """Copy photos (another entry's pages, a photo on disk) into the entry's
        `pages/`; they stay where they are. Their names relative to its folder."""

    def add_photos(
        self, entry_id: str, files: Sequence[Path], copied: Collection[Path] = ()
    ) -> tuple[str, ...]:
        """Move photos that are no pages (the set-up, a device) into the entry's
        `photos/`: of the inbox, or its own pages the model found to be none; those
        among `copied` stay where they are. Their names relative to its folder."""

    def copy_photos(self, entry_id: str, files: Sequence[Path]) -> tuple[str, ...]:
        """Copy such photos (another entry's, a photo on disk) into the entry's
        `photos/`; they stay where they are. Their names relative to its folder."""

    def remove_pictures(self, entry_id: str, images: Sequence[str]) -> None:
        """Delete pages or photos of an entry that are kept elsewhere: copies in other
        entries (a reading gave them to those), in the inbox, or in the trash."""

    def trash_picture(self, entry_id: str, image: str) -> None:
        """A page or photo of an entry into the journal's `.trash/`."""

    def picture_files(self) -> list[Path]:
        """Every original page and photo of every entry."""

    def attempts(self, entry_id: str) -> list[Attempt]:
        ...

    def add_attempt(self, entry_id: str, attempt: Attempt) -> None:
        ...

    def versions(self, entry_id: str) -> list[Version]:
        """Earlier versions, the newest first."""

    def read_version(self, entry_id: str, name: str) -> Entry:
        ...

    def trash(self, entry_id: str) -> None:
        ...


class InboxStore(Protocol):
    """Photos not yet in an entry."""

    def files(self) -> list[Path]:
        ...

    def photos(self, paths: Iterable[Path]) -> list[Path]:
        """The photos among `paths` and in the folders among them (a folder that is not
        there has none)."""

    def is_photo(self, path: Path) -> bool:
        """A file that is a photo of pages (a folder is not)."""

    def add(self, source: Path) -> Path:
        """Copy a photo in; where it is now."""

    def trash(self, path: Path) -> None:
        ...


class SearchIndex(Protocol):
    """What makes entries quick to find; built again from the files at any time."""

    def stamps(self) -> dict[str, str]:
        ...

    def put(self, entry: Entry, stamp: str) -> None:
        ...

    def remove(self, entry_id: str) -> None:
        ...

    def clear(self) -> None:
        ...

    def search(self, query: Query, limit: int, offset: int) -> list[Hit]:
        ...

    def summary(self, entry_id: str) -> EntrySummary | None:
        ...

    def count(self, query: Query) -> int:
        ...

    def facets(self, query: Query) -> Facets:
        ...

    def tables(self, query: Query) -> list[TableRef]:
        ...

    def close(self) -> None:
        ...


class Attachments(Protocol):
    """Folders and files of this computer attached to entries."""

    def spell(self, path: Path) -> str:
        """How an entry keeps where `path` is."""

    def describe(self, text: str) -> Attachment:
        """What is now where an entry says (`text` as `spell` gave it)."""


class Images(Protocol):
    def describe(self, path: Path) -> InboxItem:
        """Raises ImageError."""

    def sha256(self, path: Path) -> str:
        ...

    def thumbnail(self, path: Path, size: int) -> Path:
        """A JPEG no larger than `size` on its long side, turned as the photo was held."""

    def for_model(self, path: Path, rotation: int = 0) -> bytes:
        """The photo as the model gets it: a JPEG, turned as it was held and then by
        `rotation` degrees clockwise, not too large. Raises ImageError."""


class Digitizer(Protocol):
    """A vision model that reads pages."""

    model: str
    server: str

    def digitize(
        self, pages: Sequence[bytes], context: DigitizeContext
    ) -> Digitization:
        """Raises DigitizeError saying what failed."""

    def check(self) -> str:
        """Ask the model a tiny question with a picture; its answer. Raises DigitizeError."""
