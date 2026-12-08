"""An entry of the journal: what one or more pages of the paper journal say."""

from __future__ import annotations

import enum
import re
from dataclasses import dataclass
import datetime as dt

from thzlab_core.domain import markdown


class Status(enum.StrEnum):
    """Where an entry is on its way from photos to the journal."""

    DIGITIZING = "digitizing"  # pages are with the model
    DRAFT = "draft"  # the model answered; a person has not accepted it yet
    REVIEWED = "reviewed"  # accepted by a person, or written by one
    FAILED = "failed"  # the model could not read the pages; digitized.json says why


@dataclass(frozen=True, kw_only=True)
class Entry:
    """An entry as `entry.md` keeps it: the front matter's fields, then the body."""

    id: str
    title: str = ""
    date: dt.date | None = None  # the date written on the page
    created: dt.datetime
    updated: dt.datetime
    status: Status = Status.DRAFT
    notebook: str = ""
    pages: tuple[int, ...] = ()  # page numbers of the paper notebook
    tags: tuple[str, ...] = ()
    devices: tuple[str, ...] = ()
    links: tuple[str, ...] = ()
    images: tuple[str, ...] = ()  # the original pages, relative to the entry's folder
    summary: str = ""
    body: str = ""

    @property
    def day(self) -> dt.date:
        """The day the entry belongs to: the page's date, else the day it was made."""
        return self.date or self.created.date()

    @property
    def tables(self) -> tuple[markdown.Table, ...]:
        return markdown.tables(self.body)

    @property
    def diagrams(self) -> tuple[markdown.Diagram, ...]:
        return markdown.diagrams(self.body)

    @property
    def doubts(self) -> tuple[markdown.Doubt, ...]:
        return markdown.doubts(self.body)


@dataclass(frozen=True, kw_only=True)
class EntrySummary:
    """What a list of entries shows of one, without its body."""

    id: str
    title: str
    date: dt.date | None
    created: dt.datetime
    updated: dt.datetime
    status: Status
    notebook: str
    pages: tuple[int, ...]
    tags: tuple[str, ...]
    devices: tuple[str, ...]
    summary: str
    first_line: str
    image: str | None  # the first original page, relative to the entry's folder
    tables: int
    diagrams: int
    doubts: int

    @property
    def day(self) -> dt.date:
        return self.date or self.created.date()


def summarize(entry: Entry) -> EntrySummary:
    return EntrySummary(
        id=entry.id,
        title=entry.title,
        date=entry.date,
        created=entry.created,
        updated=entry.updated,
        status=entry.status,
        notebook=entry.notebook,
        pages=entry.pages,
        tags=entry.tags,
        devices=entry.devices,
        summary=entry.summary,
        first_line=markdown.first_line(entry.body),
        image=entry.images[0] if entry.images else None,
        tables=len(entry.tables),
        diagrams=len(entry.diagrams),
        doubts=len(entry.doubts),
    )


@dataclass(frozen=True)
class Version:
    """An earlier version of an entry, kept in its `.history/`."""

    name: str
    saved_at: dt.datetime


_SPACES = re.compile(r"\s+")


def normalize_label(text: str) -> str:
    """A tag or a device as the journal spells it: `#SIS Mixer` → `sis-mixer`."""
    return _SPACES.sub("-", text.strip().lstrip("#@").strip()).lower()


def merge_labels(
    first: tuple[str, ...], then: list[str] | tuple[str, ...]
) -> tuple[str, ...]:
    """Labels of both, each once, in the order they come; empty ones dropped."""
    seen: dict[str, None] = {}
    for label in (*first, *then):
        normal = normalize_label(label)
        if normal:
            seen.setdefault(normal, None)
    return tuple(seen)
