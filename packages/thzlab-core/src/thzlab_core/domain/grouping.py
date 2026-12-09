"""Photos of the inbox, when they were taken, and which of them are likely one entry."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

# Pages of one entry are photographed one after another
DEFAULT_GAP = timedelta(minutes=10)

# The time phones, cameras and messengers write into a photo's name: a date, year first
# with one separator or none, then maybe a time (milliseconds after it are let be)
_TIME = (
    r"(?:[ _T.-]|\s+(?:at|в)\s+)?"
    r"(?P<H>[01]\d|2[0-3])[-_.:]?(?P<M>[0-5]\d)(?:[-_.:]?(?P<S>[0-5]\d))?\d{0,3}"
)
_YEAR_FIRST = re.compile(
    r"(?<!\d)(?P<y>20\d\d)([-_.]?)(?P<m>0[1-9]|1[0-2])\2(?P<d>0[1-9]|[12]\d|3[01])"
    rf"(?:{_TIME})?(?!\d)"
)
_DAY_FIRST = re.compile(
    r"(?<!\d)(?P<d>0[1-9]|[12]\d|3[01])([.-])(?P<m>0[1-9]|1[0-2])\2(?P<y>20\d\d)"
    rf"(?:,?{_TIME})?(?!\d)"
)


@dataclass(frozen=True)
class InboxItem:
    """A photo waiting in the inbox to become (a page of) an entry."""

    path: Path
    taken_at: datetime  # from the photo's EXIF, else its name, else the file's time
    size: int  # bytes
    sha256: str

    @property
    def name(self) -> str:
        return self.path.name


def time_in_name(name: str) -> datetime | None:
    """When a photo was taken as its name tells: IMG_20261208_143012,
    PXL_20261208_143012345, photo_2026-12-08_14-30-12, WhatsApp Image 2026-12-08 at
    14.30.12, IMG-20261208-WA0003 (a date alone: its midnight), 08.12.2026 14.30.12.
    None when the name holds no date."""
    for pattern in (_YEAR_FIRST, _DAY_FIRST):
        for match in pattern.finditer(name):
            part = match.groupdict()
            try:
                return datetime(
                    int(part["y"]),
                    int(part["m"]),
                    int(part["d"]),
                    int(part["H"] or 0),
                    int(part["M"] or 0),
                    int(part["S"] or 0),
                )
            except ValueError:
                continue  # 2026-02-30: digits, not a date
    return None


def in_order(items: Iterable[InboxItem]) -> list[InboxItem]:
    """Photos in the order taken; taken at one time, by name."""
    return sorted(items, key=lambda item: (item.taken_at, item.name))


def suggest_groups(
    items: list[InboxItem] | tuple[InboxItem, ...], gap: timedelta = DEFAULT_GAP
) -> list[tuple[InboxItem, ...]]:
    """Photos in the order taken, split where more than `gap` passed between two."""
    groups: list[list[InboxItem]] = []
    for item in in_order(items):
        if groups and item.taken_at - groups[-1][-1].taken_at <= gap:
            groups[-1].append(item)
        else:
            groups.append([item])
    return [tuple(group) for group in groups]
