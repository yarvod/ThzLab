"""Photos sent together become entries of the journal, and what the chat is told of it.

The photos (those the journal has already are skipped) become one entry, never passing
through the inbox the window watches, and the model reads it as the window reads one: it
makes as many entries as it finds dates on the pages, each with its own photos, or adds
them to the journal's entry of their day.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from thzlab_core.application.bot import Read
from thzlab_core.application.errors import DigitizeError, PhotosNotTaken
from thzlab_core.application.journal import Journal
from thzlab_core.domain.entry import Entry


class Outcome(Protocol):
    def reply(self) -> str:
        """What the chat is told."""

    def event(self, sender: str) -> Read:
        """What the window is told."""


@dataclass(frozen=True)
class Known:
    """The journal has every one of the photos already."""

    def reply(self) -> str:
        return "Эти фото уже есть в журнале: новых записей нет."

    def event(self, sender: str) -> Read:
        return Read(sender, error="the journal has these photos already")


@dataclass(frozen=True)
class Entries:
    """What the model read went into the journal."""

    entries: tuple[Entry, ...]

    def reply(self) -> str:
        lines = [f"В журнале записей: {len(self.entries)}."]
        lines += [f"• {_line(entry)}" for entry in self.entries]
        return "\n".join(lines)

    def event(self, sender: str) -> Read:
        return Read(sender, [entry.id for entry in self.entries])


@dataclass(frozen=True)
class Failed:
    """The model did not read them; the entry of the photos is `failed`."""

    entry_id: str
    reason: str

    def reply(self) -> str:
        return (
            f"Модель не прочитала фото: {self.reason}\n"
            f"Они в записи {self.entry_id}: распознайте её заново в окне ThzLab."
        )

    def event(self, sender: str) -> Read:
        return Read(sender, error=self.reason)


@dataclass(frozen=True)
class NotTaken:
    """The photos could not be put into the journal: it has none of them."""

    reason: str

    def reply(self) -> str:
        return (
            f"Фото не попали в журнал: {self.reason}\n"
            "Записи нет: пришлите их ещё раз."
        )

    def event(self, sender: str) -> Read:
        return Read(sender, error=self.reason)


@dataclass(frozen=True)
class Refused:
    """The journal refused for a reason of its own (no model is set up, say)."""

    reason: str

    def reply(self) -> str:
        return f"Журнал не принял фото: {self.reason}"

    def event(self, sender: str) -> Read:
        return Read(sender, error=self.reason)


class Reader:
    """Synchronous, as the journal is: the bot calls it in a thread."""

    def __init__(self, journal: Journal):
        self._journal = journal

    @property
    def journal_name(self) -> str:
        return self._journal.info.name

    def read(self, photos: Sequence[Path], hint: str) -> Outcome:
        try:
            entry = self._journal.import_entry(photos)
        except PhotosNotTaken as error:
            return NotTaken(str(error))
        if entry is None:
            return Known()
        try:
            return Entries(self._journal.digitize(entry.id, hint=hint))
        except DigitizeError as error:
            return Failed(entry.id, str(error))


def _line(entry: Entry) -> str:
    day = f"{entry.date:%d.%m.%Y}" if entry.date else "без даты"
    title = entry.title or "без заголовка"
    tags = "".join(f" #{tag}" for tag in entry.tags)
    notes = [f"сомнений: {len(entry.doubts)}"] * bool(entry.doubts)
    notes += [f"фото установки: {len(entry.photos)}"] * bool(entry.photos)
    return f"{day} — {title}{tags}" + "".join(f" · {note}" for note in notes)
