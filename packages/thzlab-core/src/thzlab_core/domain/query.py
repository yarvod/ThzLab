"""The search language: one line of words and filters → a `Query`, and what it finds.

| written                                   | means                                  |
|-------------------------------------------|----------------------------------------|
| `смеситель iv`                            | words; the last one as a prefix        |
| `"щель 2.8"`                              | a phrase                               |
| `#sis`, `tag:sis`                         | a tag                                  |
| `@sr830`, `device:sr830`                  | a device                               |
| `notebook:"Журнал 3"`                     | a notebook                             |
| `date:2026-11`, `from:2026-11-01`, `to:…` | dates written on the page (day, month, year) |
| `has:table`, `has:diagram`, `has:doubt`   | what the entry holds                   |
| `status:draft`                            | its status                             |
| `page:41`                                 | a page of the notebook                 |

A filter that cannot be read (`date:soon`) is not an error while a person types: it is
left out and named in `Query.problems`.
"""

from __future__ import annotations

import calendar
import enum
import re
from dataclasses import dataclass, field
from datetime import date

from thzlab_core.domain.entry import EntrySummary, Status, normalize_label
from thzlab_core.domain.markdown import Table


class Has(enum.StrEnum):
    TABLE = "table"
    DIAGRAM = "diagram"
    DOUBT = "doubt"


@dataclass(frozen=True)
class Query:
    words: tuple[str, ...] = ()
    phrases: tuple[str, ...] = ()
    prefix: bool = False  # the last word is still being typed
    tags: tuple[str, ...] = ()
    devices: tuple[str, ...] = ()
    notebook: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    has: frozenset[Has] = frozenset()
    status: Status | None = None
    page: int | None = None
    problems: tuple[str, ...] = ()

    @property
    def has_text(self) -> bool:
        return bool(self.words or self.phrases)


@dataclass(frozen=True)
class Hit:
    """An entry a search found, with the piece of its text where it matched."""

    entry: EntrySummary
    snippet: str  # plain text; "" when the query has no words
    marks: tuple[tuple[int, int], ...]  # (start, end) of matched words in the snippet


@dataclass(frozen=True)
class Facet:
    value: str
    count: int


@dataclass(frozen=True)
class Facets:
    """How the entries a query finds spread over tags, devices, notebooks and time."""

    total: int
    tags: tuple[Facet, ...]
    devices: tuple[Facet, ...]
    notebooks: tuple[Facet, ...]
    statuses: tuple[Facet, ...]
    months: tuple[Facet, ...]  # `2026-11`
    days: tuple[Facet, ...]  # `2026-11-05`


@dataclass(frozen=True)
class TableRef:
    """A table of an entry a query found."""

    entry_id: str
    entry_title: str
    day: date
    index: int  # of the table in its entry
    table: Table


_TOKEN = re.compile(r'([\w#@]+:"[^"]*"?|"[^"]*"?|\S+)')
_KEYS = {"tag", "device", "notebook", "date", "from", "to", "has", "status", "page"}


@dataclass
class _Found:
    """The filters of a query as they are read, token by token."""

    tags: list[str] = field(default_factory=list)
    devices: list[str] = field(default_factory=list)
    notebook: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    has: set[Has] = field(default_factory=set)
    status: Status | None = None
    page: int | None = None


def parse(text: str) -> Query:
    words: list[str] = []
    phrases: list[str] = []
    problems: list[str] = []
    found = _Found()
    for token in _TOKEN.findall(text):
        if token.startswith('"'):
            phrase = token.strip('"').strip()
            if phrase:
                phrases.append(phrase)
            continue
        if token.startswith("#") and len(token) > 1:
            found.tags.append(normalize_label(token))
            continue
        if token.startswith("@") and len(token) > 1:
            found.devices.append(normalize_label(token))
            continue
        key, sep, value = token.partition(":")
        if not sep or key.lower() not in _KEYS:
            words.append(token)
            continue
        value = value.strip('"').strip()
        problem = _filter(key.lower(), value, found)
        if problem:
            problems.append(problem)
    return Query(
        words=tuple(words),
        phrases=tuple(phrases),
        prefix=bool(words) and words[-1] == _last_token(text),
        tags=tuple(dict.fromkeys(found.tags)),
        devices=tuple(dict.fromkeys(found.devices)),
        notebook=found.notebook,
        date_from=found.date_from,
        date_to=found.date_to,
        has=frozenset(found.has),
        status=found.status,
        page=found.page,
        problems=tuple(problems),
    )


def token_for(kind: str, value: str) -> str:
    """The token that filters by one value: `tag` → `#sis`, `notebook` → `notebook:"Журнал 3"`."""
    if kind == "tag" and " " not in value:
        return f"#{value}"
    if kind == "device" and " " not in value:
        return f"@{value}"
    return f'{kind}:"{value}"' if " " in value else f"{kind}:{value}"


def tokens(text: str) -> list[str]:
    """The tokens of a query as written: words, phrases, filters."""
    return _TOKEN.findall(text)


def toggle(text: str, token: str) -> str:
    """The query with `token` added, or taken away when it is there already."""
    found = tokens(text)
    if token in found:
        found = [t for t in found if t != token]
    else:
        found.append(token)
    return " ".join(found)


def _filter(key: str, value: str, found: _Found) -> str | None:
    """Put one `key:value` into `found`; a problem's text when the value is unreadable."""
    if not value:
        return f"{key}: has no value"
    if key == "tag":
        found.tags.append(normalize_label(value))
    elif key == "device":
        found.devices.append(normalize_label(value))
    elif key == "notebook":
        found.notebook = value
    elif key in ("date", "from", "to"):
        span = _span(value)
        if span is None:
            return f"{key}:{value} is not a date (2026-11-05, 2026-11 or 2026)"
        if key in ("date", "from"):
            found.date_from = span[0]
        if key in ("date", "to"):
            found.date_to = span[1]
    elif key == "has":
        try:
            found.has.add(Has(value.lower()))
        except ValueError:
            return f"has:{value} — one of {', '.join(h.value for h in Has)}"
    elif key == "status":
        try:
            found.status = Status(value.lower())
        except ValueError:
            return f"status:{value} — one of {', '.join(s.value for s in Status)}"
    elif key == "page":
        if not value.isdigit():
            return f"page:{value} is not a page number"
        found.page = int(value)
    return None


def _span(value: str) -> tuple[date, date] | None:
    """The first and last day a written date covers: a day, a month or a year."""
    parts = value.split("-")
    if not all(p.isdigit() for p in parts) or not 1 <= len(parts) <= 3:
        return None
    try:
        numbers = [int(p) for p in parts]
        if len(numbers) == 3:
            day = date(*numbers)
            return day, day
        if len(numbers) == 2:
            year, month = numbers
            last = calendar.monthrange(year, month)[1]
            return date(year, month, 1), date(year, month, last)
        return date(numbers[0], 1, 1), date(numbers[0], 12, 31)
    except ValueError:
        return None


def _last_token(text: str) -> str | None:
    """The last token, when the text does not end in a space (it is being typed)."""
    if not text or text[-1].isspace():
        return None
    tokens = _TOKEN.findall(text)
    return tokens[-1] if tokens else None
