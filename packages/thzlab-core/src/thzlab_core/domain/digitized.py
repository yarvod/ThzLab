"""What a vision model answers about photographed pages, and how it becomes drafts.

`Digitized` is the answer's shape: the entries the pages hold, one per date written in
the journal. The JSON schema the model is held to is generated from it (`schema()`),
never written by hand.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Annotated

import msgspec

from thzlab_core.domain.entry import Entry, Status, merge_labels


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
    notebook_pages: Annotated[
        list[int],
        msgspec.Meta(description="Page numbers printed or written on its pages"),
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


class Digitized(msgspec.Struct):
    entries: Annotated[
        list[DigitizedEntry],
        msgspec.Meta(
            description="The entries on the pages in the order written: a new one at "
            "every date; pages with no date at all are one entry"
        ),
    ]


def schema() -> dict:
    """The JSON schema of `Digitized` as strict structured output takes it: inlined (no
    `$ref`), every property required, no others allowed."""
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
            elif key != "title":  # msgspec names a struct's schema; models need not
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
    tags: tuple[str, ...] = ()  # the journal's tags
    new_tags: bool = False  # the model may make tags the journal has not
    notebooks: tuple[str, ...] = ()
    hint: str = ""  # the person's, for this digitizing only

    def tags_rule(self) -> str:
        """What the model is told of `tags`."""
        if self.new_tags:
            known = ", ".join(self.tags) or "none yet"
            return (
                "Tags: reuse the journal's tags whenever one fits; make a new one only "
                f"for a new topic. The journal's tags: {known}"
            )
        if self.tags:
            return (
                "Tags: choose only among the journal's tags, never others; [] when "
                "none fits. The journal's tags: " + ", ".join(self.tags)
            )
        return "Tags: leave `tags` empty ([])."

    def allowed_tags(self, tags: list[str]) -> tuple[str, ...]:
        """The tags of an answer the journal takes: all of them when the model may make
        new ones, else only the journal's."""
        normal = merge_labels((), tags)
        if self.new_tags:
            return normal
        known = set(self.tags)
        return tuple(t for t in normal if t in known)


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
    """One digitizing of an entry as `digitized.json` keeps it: the answer or the error,
    and what the model was told and said, to see what happened."""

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


def pick(answer: Digitized, entry: Entry) -> DigitizedEntry:
    """Which entry of an answer an existing entry is: the one of its date, else the
    first. Reading an entry's pages again may find the other entries of its photos."""
    if entry.date is not None:
        for read in answer.entries:
            if page_date(read.date) == entry.date:
                return read
    return answer.entries[0]


def apply(
    entry: Entry, read: DigitizedEntry, updated: datetime, tags: tuple[str, ...]
) -> Entry:
    """The entry as a draft of what the model read (`tags`: those of it the journal
    takes); tags a person gave are kept."""
    return replace(
        entry,
        title=read.title.strip() or entry.title,
        date=page_date(read.date) or entry.date,
        pages=tuple(read.notebook_pages) or entry.pages,
        tags=merge_labels(entry.tags, tags),
        summary=read.summary.strip(),
        body=read.markdown.strip() + "\n",
        status=Status.DRAFT,
        updated=updated,
    )
