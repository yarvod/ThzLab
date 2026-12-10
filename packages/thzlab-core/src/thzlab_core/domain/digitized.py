"""What a vision model answers about photographed pages, and how it becomes entries.

`Digitized` is the answer's shape: the entries the pages hold, one per date written in
the journal, each with the photos it is on, and the photos given that are no pages (the
set-up, a device, a screen) with the entry they belong to. The JSON schema the model is held to is
generated from it (`schema()`), never written by hand. Many photos are read in parts
(`Attempt.part`); `combined` makes one list of entries of them.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Annotated

import msgspec

from thzlab_core.domain.entry import Entry, Status, merge_labels

# A tag the model makes: a word or two of letters, no digits ("iv", "noise-temperature")
_NEW_TAG = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)?")


class DoubtNote(msgspec.Struct):
    text: Annotated[
        str,
        msgspec.Meta(
            description="The unsure reading as written in markdown inside ⟦?…⟧"
        ),
    ]
    reason: Annotated[
        str,
        msgspec.Meta(
            description="Why it is unsure: smudged, ambiguous digit, cut off…"
        ),
    ]


class DigitizedEntry(msgspec.Struct):
    """One entry of the journal the pages hold: what was written under one date."""

    title: Annotated[
        str,
        msgspec.Meta(description="A short title of the entry, in the page's language"),
    ]
    date: Annotated[
        str | None,
        msgspec.Meta(
            description="The date written for this entry as YYYY-MM-DD, or null if none"
        ),
    ]
    tags: Annotated[
        list[str],
        msgspec.Meta(
            description="Topic tags, lowercase, as the prompt allows; [] for none"
        ),
    ]
    summary: Annotated[
        str, msgspec.Meta(description="One or two sentences: what was done and found")
    ]
    markdown: Annotated[
        str,
        msgspec.Meta(
            description="The entry transcribed as Markdown: GFM tables with units in "
            "headers, ```mermaid blocks for block diagrams, ⟦?text⟧ around every unsure "
            "reading"
        ),
    ]
    doubts: Annotated[
        list[DoubtNote], msgspec.Meta(description="Every ⟦?…⟧ of markdown and why")
    ]
    # Answers kept before these were asked for have none: they read as [] and False
    pages: Annotated[
        list[int],
        msgspec.Meta(
            description="The photos this entry is written on, by their numbers as "
            "given (from 1): every photo with a part of it; a photo where one entry "
            "ends and the next begins is in both"
        ),
    ] = msgspec.field(default_factory=list)
    photos: Annotated[
        list[int],
        msgspec.Meta(
            description="The photos given that are not pages of the journal but belong "
            "to this entry: the set-up, a device, a sample, a screen or a plot; by "
            "their numbers as given (from 1). Never transcribed. [] for none"
        ),
    ] = msgspec.field(default_factory=list)
    begins_before: Annotated[
        bool,
        msgspec.Meta(
            description="True when the entry begins before the first photo: the top "
            "of the first page goes on from a page not given (a sentence, list or "
            "table cut at its start)"
        ),
    ] = False
    goes_on: Annotated[
        bool,
        msgspec.Meta(
            description="True when the entry runs off the last page and goes on on a "
            "page not given: it breaks off mid-sentence, a table has no end, "
            "«см. далее», an arrow to the next page"
        ),
    ] = False


class Digitized(msgspec.Struct):
    entries: Annotated[
        list[DigitizedEntry],
        msgspec.Meta(
            description="The entries on the pages in the order written: a new one at "
            "every date; pages with no date at all are one entry"
        ),
    ]
    page_order: Annotated[
        list[int],
        msgspec.Meta(
            description="The photos in the order the journal's pages go, by their "
            "numbers as given (from 1), each once: the order given when it is right"
        ),
    ] = msgspec.field(default_factory=list)


def schema() -> dict:
    """The JSON schema of `Digitized` as strict structured output takes it: inlined (no
    `$ref`), every property required, no others allowed, no defaults (they are for
    answers kept before a property was asked for)."""
    generated = msgspec.json.schema(Digitized)
    definitions = generated.get("$defs", {})

    def inline(node):
        if isinstance(node, list):
            return [inline(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return inline(copy.deepcopy(definitions[node["$ref"].rsplit("/", 1)[1]]))
        out = {}
        for key, value in node.items():
            if key == "properties":
                out[key] = {name: inline(sub) for name, sub in value.items()}
            elif key not in ("title", "default"):  # msgspec's; models need neither
                out[key] = inline(value)
        if out.get("type") == "object":
            out["additionalProperties"] = False
            out["required"] = list(out.get("properties", {}))
        return out

    return inline({k: v for k, v in generated.items() if k != "$defs"})


class AnswerError(ValueError):
    """The model's answer is not the JSON `Digitized` expects, or holds no entry."""


_JSON_FENCE = re.compile(r"^\s*```(?:json)?\s*\n(.*)\n\s*```\s*$", re.S)


def decode(text: str) -> Digitized:
    """The answer from the model's text: JSON, also inside a ```json fence."""
    fenced = _JSON_FENCE.match(text)
    try:
        answer = msgspec.json.decode(
            fenced.group(1) if fenced else text, type=Digitized
        )
    except msgspec.DecodeError as error:
        raise AnswerError(f"{error}; the answer began: {text[:200]!r}") from error
    if not answer.entries:
        raise AnswerError("the answer has no entries")
    return answer


_DAY_FIRST = re.compile(r"^(\d{1,2})[./](\d{1,2})[./](\d{2}|\d{4})$")


def page_date(text: str | None) -> date | None:
    """A date as the model wrote it: `2026-12-08`, `08.12.2026`, `8/12/26`; else None."""
    if not text:
        return None
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        pass
    match = _DAY_FIRST.match(text.strip())
    if not match:
        return None
    day, month, year = (int(g) for g in match.groups())
    try:
        return date(year + 2000 if year < 100 else year, month, day)
    except ValueError:
        return None


@dataclass(frozen=True)
class DigitizeContext:
    """What the model is told of the journal besides the pages."""

    instructions: str = ""  # the journal's: language, notation, abbreviations
    tags: tuple[str, ...] = ()  # the tags the journal knows (a person made or kept)
    new_tags: int = 0  # how many tags the journal has not the model may make an entry
    hint: str = ""  # the person's, for this digitizing only

    def tags_rule(self) -> str:
        """What the model is told of `tags`."""
        known = ", ".join(self.tags)
        if self.new_tags:
            return (
                "Tags: choose among the journal's tags whenever one fits. Make a new "
                "tag only for a topic of the lab that will come back in other entries "
                "(a device, a method, a material, a kind of measurement) and that no "
                "tag of the journal names: one or two words, lowercase, in the "
                "language of the journal's tags; never a date, a number, a sample or "
                "device number, a value, a person, or another spelling of a tag the "
                f"journal has. At most {self.new_tags} new tag(s) an entry; most "
                f"entries need none. The journal's tags: {known or 'none yet'}"
            )
        if self.tags:
            return (
                "Tags: choose only among the journal's tags, never others; [] when "
                f"none fits. The journal's tags: {known}"
            )
        return "Tags: leave `tags` empty ([])."

    def allowed_tags(self, tags: list[str]) -> tuple[str, ...]:
        """The tags of an answer the journal takes: its own, and of the others as many
        as the model may make that look like tags (a word or two, no digits)."""
        normal = merge_labels((), tags)
        known = set(self.tags)
        new = [t for t in normal if t not in known and _NEW_TAG.fullmatch(t)]
        made = set(new[: self.new_tags])
        return tuple(t for t in normal if t in known or t in made)


class Digitization(msgspec.Struct):
    """One answer of a model, with what it was told and what it said word for word."""

    answer: Digitized
    model: str
    server: str
    seconds: float
    tokens_in: int | None = None
    tokens_out: int | None = None
    prompt: str = ""  # what the model was told, the photos named, not included
    raw: str = ""  # the model's answer as it came


class Attempt(msgspec.Struct):
    """One question to a model as `digitized.json` keeps it: the answer or the error,
    and what the model was told and said, to see what happened. Many photos are read
    in parts, a question each: the parts of one reading share `reading`."""

    at: datetime
    model: str
    server: str
    hint: str = ""
    seconds: float | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    answer: Digitized | None = None
    error: str | None = None
    prompt: str = ""
    raw: str = ""
    # The photos the model got, in order, as the entry keeping the attempt names them;
    # None for one it has not (it went to another entry). [] in attempts kept before.
    pages: list[str | None] = msgspec.field(default_factory=list)
    reading: str = ""  # the reading this is a part of ("": a reading of its own)
    part: int = 1
    parts: int = 1


def last_reading(attempts: Sequence[Attempt]) -> tuple[Attempt, ...]:
    """The parts of the latest reading that brought every answer (as an entry keeps
    them: those that read one of its photos); () when none did."""
    readings: list[list[Attempt]] = []
    for attempt in attempts:
        if readings and attempt.reading and readings[-1][-1].reading == attempt.reading:
            readings[-1].append(attempt)
        else:
            readings.append([attempt])
    for reading in reversed(readings):
        if all(attempt.answer is not None for attempt in reading):
            return tuple(reading)
    return ()


def kept_as(attempts: Sequence[Attempt], names: dict[str, str]) -> list[Attempt]:
    """A reading as an entry made of some of its photos keeps it: the parts that read
    one of them, each photo by the entry's name for it (`names`), None for the others.
    """
    return [
        msgspec.structs.replace(attempt, pages=[names.get(p) for p in attempt.pages])
        for attempt in attempts
        if any(p in names for p in attempt.pages)
    ]


@dataclass(frozen=True)
class Found:
    """An entry a reading found and the photos it is on, in the order the pages go, and
    the photos of it that are no pages (the set-up, a device), in the order given."""

    read: DigitizedEntry
    pages: tuple[str, ...]
    photos: tuple[str, ...] = ()


def _order(answer: Digitized, count: int) -> list[int]:
    """The photos (0-based) in the order the model found the pages go; as given when
    its order is not these photos, each once."""
    order = answer.page_order
    if sorted(order) != list(range(1, count + 1)):
        return list(range(count))
    return [number - 1 for number in order]


def found_in(answer: Digitized, pages: Sequence[str | None]) -> list[Found]:
    """The entries of an answer about `pages` (the photos as given), each with its
    pages in the order found and its photos that are no pages. A photo some entry has
    as a page is a page. An entry naming no page is on every page (answers kept before
    `pages` was asked for); a photo in no entry goes to the entry of the photo before
    it (a page without a date goes on from it), else to the first."""
    order = _order(answer, len(pages))
    rank = {index: place for place, index in enumerate(order)}
    named = [
        {n - 1 for n in read.pages if 1 <= n <= len(pages)} for read in answer.entries
    ]
    pictures = [
        {n - 1 for n in read.photos if 1 <= n <= len(pages)} - set().union(*named)
        for read in answer.entries
    ]
    no_pages = set().union(*pictures)
    members = [indices or set(range(len(pages))) - no_pages for indices in named]
    held = set().union(*members, no_pages)
    for index in order:
        if index in held:
            continue
        before = [
            m
            for m, indices in enumerate(members)
            if any(rank[i] < rank[index] for i in indices)
        ]
        members[before[-1] if before else 0].add(index)
    return [
        Found(
            read,
            tuple(
                pages[i] for i in sorted(indices, key=rank.get) if pages[i] is not None
            ),
            tuple(pages[i] for i in sorted(photos) if pages[i] is not None),
        )
        for read, indices, photos in zip(answer.entries, members, pictures)
    ]


def combined(reading: Sequence[Attempt], pages: Sequence[str]) -> list[Found]:
    """The entries of a reading, its parts one after another (`pages`: the entry's,
    for attempts kept before they were recorded). A part that begins with no date
    goes on from the last entry of the part before: its head joins that entry."""
    found: list[Found] = []
    previous: Attempt | None = None
    for attempt in reading:
        here = found_in(attempt.answer, attempt.pages or pages)
        if (
            found
            and previous is not None
            and attempt.reading
            and attempt.reading == previous.reading
            and attempt.part == previous.part + 1
            and page_date(here[0].read.date) is None
        ):
            head, *here = here
            found[-1] = _merged(found[-1], head)
        found += here
        previous = attempt
    return found


def _merged(first: Found, then: Found) -> Found:
    """An entry that runs from one part of a reading into the next, as one."""
    a, b = first.read, then.read
    read = msgspec.structs.replace(
        a,
        title=a.title or b.title,
        tags=list(merge_labels(a.tags, b.tags)),
        summary=a.summary or b.summary,
        markdown=a.markdown.rstrip() + "\n\n" + b.markdown.lstrip(),
        doubts=[*a.doubts, *b.doubts],
        goes_on=b.goes_on,
        pages=[],  # numbers of two parts: `Found.pages` names them
        photos=[],
    )
    return Found(
        read,
        (*first.pages, *(p for p in then.pages if p not in first.pages)),
        (*first.photos, *(p for p in then.photos if p not in first.photos)),
    )


@dataclass(frozen=True)
class ReadingNotes:
    """What the model's last reading tells a person of an entry and its pages now."""

    begins_before: bool = False  # its start is on a page before these
    goes_on: bool = False  # it goes on on a page after these: one is missing
    order: tuple[str, ...] | None = None  # the pages as the model found them go
    stale: bool = False  # pages added, removed or moved since: read them again


def notes(entry: Entry, reading: Sequence[Attempt]) -> ReadingNotes:
    """What the model said of the entry (`reading`: its last, `last_reading`), as far
    as it holds for the pages the entry has now."""
    if not reading:
        return ReadingNotes()
    given = [p for attempt in reading for p in (attempt.pages or entry.images)]
    if set(entry.images) != {p for p in given if p is not None}:
        return ReadingNotes(stale=True)  # a page added or removed since
    as_found = [
        pages[i]
        for attempt in reading
        for pages in [attempt.pages or entry.images]
        for i in _order(attempt.answer, len(pages))
    ]
    by_found = _ordered(entry.images, as_found)
    read = pick(combined(reading, entry.images), entry).read
    if entry.images == by_found:
        order, stale = None, False
    elif entry.images == _ordered(entry.images, given):
        order, stale = by_found, False
    else:  # moved by a person otherwise than the model found
        order, stale = None, True
    return ReadingNotes(read.begins_before, read.goes_on, order, stale)


def _ordered(images: Sequence[str], order: Sequence[str | None]) -> tuple[str, ...]:
    place = {name: i for i, name in enumerate(order) if name is not None}
    return tuple(sorted(images, key=place.__getitem__))


def pick(found: Sequence[Found], entry: Entry) -> Found:
    """Which entry of a reading an existing entry is: the one of its date, else the
    first on its photos, else the first. Reading an entry's pages again may find the
    other entries of its photos."""
    mine = [f for f in found if set(f.pages) & set(entry.images)] or list(found)
    if entry.date is not None:
        for f in mine:
            if page_date(f.read.date) == entry.date:
                return f
    return mine[0]


def apply(
    entry: Entry, read: DigitizedEntry, updated: datetime, tags: tuple[str, ...]
) -> Entry:
    """The entry as the model read it (`tags`: those of it the journal takes); tags a
    person gave are kept."""
    return replace(
        entry,
        title=read.title.strip() or entry.title,
        date=page_date(read.date) or entry.date,
        tags=merge_labels(entry.tags, tags),
        summary=read.summary.strip(),
        body=read.markdown.strip() + "\n",
        status=Status.READY,
        updated=updated,
    )
