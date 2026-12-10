"""An entry of the journal: what one or more pages of the paper journal say."""

from __future__ import annotations

import datetime as dt
import enum
import re
from dataclasses import dataclass, replace

from thzlab_core.domain import markdown


class Status(enum.StrEnum):
    """Whether the entry's text is there: what the model read goes straight into the
    journal, and a person corrects it there when they like."""

    DIGITIZING = "digitizing"  # pages are with the model
    READY = "ready"  # the model read its pages, or a person wrote it
    FAILED = "failed"  # the model could not read the pages; digitized.json says why

    @property
    def unread(self) -> bool:
        """The model has not read the entry's pages into text yet."""
        return self in (Status.DIGITIZING, Status.FAILED)


@dataclass(frozen=True, kw_only=True)
class Entry:
    """An entry as `entry.md` keeps it: the front matter's fields, then the body."""

    id: str
    title: str = ""
    date: dt.date | None = None  # the date written on the page
    created: dt.datetime
    updated: dt.datetime
    status: Status = Status.READY
    tags: tuple[str, ...] = ()
    attachments: tuple[str, ...] = ()  # folders and files, as `Attachments` spells them
    images: tuple[str, ...] = ()  # the original pages, relative to the entry's folder
    # Photos that are no pages (the set-up, a device, a screen): kept with the entry,
    # never read into its text; relative to its folder
    photos: tuple[str, ...] = ()
    # Pages and photos a person turned to see them upright: (picture, degrees
    # clockwise), of its own only, pages first, in their order; one not turned is not
    # here
    rotations: tuple[tuple[str, int], ...] = ()
    summary: str = ""
    body: str = ""

    def __post_init__(self) -> None:
        turned = dict(self.rotations)
        for image, degrees in turned.items():
            if degrees % 90:
                raise ValueError(f"{image} is turned by {degrees}°, not by quarters")
        kept = tuple(
            (image, turned[image] % 360)
            for image in (*self.images, *self.photos)
            if turned.get(image, 0) % 360
        )
        object.__setattr__(self, "rotations", kept)

    @property
    def day(self) -> dt.date:
        """The day the entry belongs to: the page's date, else the day it was made."""
        return self.date or self.created.date()

    def rotation(self, image: str) -> int:
        """Degrees clockwise the page (or photo) is turned by to see it upright: 0, 90,
        180, 270."""
        return dict(self.rotations).get(image, 0)

    def rotated(self, image: str, degrees: int) -> Entry:
        """The entry with its page (or photo) turned by `degrees` clockwise from as
        photographed."""
        turned = {**dict(self.rotations), image: degrees}
        return replace(self, rotations=tuple(turned.items()))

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
    tags: tuple[str, ...]
    summary: str
    first_line: str
    image: str | None  # its first page (else photo), relative to the entry's folder
    rotation: int  # degrees clockwise that picture is turned by to see it upright
    tables: int
    diagrams: int
    doubts: int

    @property
    def day(self) -> dt.date:
        return self.date or self.created.date()


def summarize(entry: Entry) -> EntrySummary:
    picture = next(iter((*entry.images, *entry.photos)), None)
    return EntrySummary(
        id=entry.id,
        title=entry.title,
        date=entry.date,
        created=entry.created,
        updated=entry.updated,
        status=entry.status,
        tags=entry.tags,
        summary=entry.summary,
        first_line=markdown.first_line(entry.body),
        image=picture,
        rotation=entry.rotation(picture) if picture else 0,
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
    """A tag as the journal spells it: `#SIS Mixer` → `sis-mixer`."""
    return _SPACES.sub("-", text.strip().lstrip("#").strip()).lower()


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
