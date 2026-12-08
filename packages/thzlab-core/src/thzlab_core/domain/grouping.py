"""Photos of the inbox and which of them are likely one entry."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

# Pages of one entry are photographed one after another
DEFAULT_GAP = timedelta(minutes=10)


@dataclass(frozen=True)
class InboxItem:
    """A photo waiting in the inbox to become (a page of) an entry."""

    path: Path
    taken_at: datetime  # from the photo's EXIF, else the file's time
    size: int  # bytes
    sha256: str

    @property
    def name(self) -> str:
        return self.path.name


def suggest_groups(
    items: list[InboxItem] | tuple[InboxItem, ...], gap: timedelta = DEFAULT_GAP
) -> list[tuple[InboxItem, ...]]:
    """Photos in the order taken, split where more than `gap` passed between two."""
    ordered = sorted(items, key=lambda item: (item.taken_at, item.name))
    groups: list[list[InboxItem]] = []
    for item in ordered:
        if groups and item.taken_at - groups[-1][-1].taken_at <= gap:
            groups[-1].append(item)
        else:
            groups.append([item])
    return [tuple(group) for group in groups]
