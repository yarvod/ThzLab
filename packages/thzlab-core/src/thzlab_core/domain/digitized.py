"""What a vision model answers about the pages of an entry, and how it becomes a draft.

`Digitized` is the answer's shape; the JSON schema the model is held to is generated
from it (`schema()`), never written by hand.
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


class Digitized(msgspec.Struct):
    title: Annotated[
        str,
        msgspec.Meta(description="A short title of the entry, in the page's language"),
    ]
    date: Annotated[
        str | None,
        msgspec.Meta(
            description="The date written on the page as YYYY-MM-DD, or null if none"
        ),
    ]
    notebook_pages: Annotated[
        list[int],
        msgspec.Meta(description="Page numbers printed or written on the pages"),
    ]
    tags: Annotated[
        list[str],
        msgspec.Meta(
            description="Topic tags, lowercase; reuse the journal's existing tags"
        ),
    ]
    devices: Annotated[
        list[str],
        msgspec.Meta(
            description="Instruments named on the pages; reuse the journal's names"
        ),
    ]
    summary: Annotated[
        str, msgspec.Meta(description="One or two sentences: what was done and found")
    ]
    markdown: Annotated[
        str,
        msgspec.Meta(
            description="The pages transcribed as Markdown: GFM tables with units in headers, "
            "```mermaid blocks for block diagrams, ⟦?text⟧ around every unsure reading"
        ),
    ]
    doubts: Annotated[
        list[DoubtNote], msgspec.Meta(description="Every ⟦?…⟧ of markdown and why")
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
    """The model's answer is not the JSON `Digitized` expects."""


_JSON_FENCE = re.compile(r"^\s*```(?:json)?\s*\n(.*)\n\s*```\s*$", re.S)


def decode(text: str) -> Digitized:
    """The answer from the model's text: JSON, also inside a ```json fence."""
    fenced = _JSON_FENCE.match(text)
    try:
        return msgspec.json.decode(fenced.group(1) if fenced else text, type=Digitized)
    except msgspec.DecodeError as error:
        raise AnswerError(f"{error}; the answer began: {text[:200]!r}") from error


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
    tags: tuple[str, ...] = ()  # the journal's existing tags, to be reused
    devices: tuple[str, ...] = ()
    notebooks: tuple[str, ...] = ()
    hint: str = ""  # the person's, for this digitizing only


class Digitization(msgspec.Struct):
    """One answer of a model."""

    answer: Digitized
    model: str
    server: str
    seconds: float
    tokens_in: int | None = None
    tokens_out: int | None = None


class Attempt(msgspec.Struct):
    """One digitizing of an entry as `digitized.json` keeps it: the answer or the error."""

    at: datetime
    model: str
    server: str
    hint: str = ""
    seconds: float | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    answer: Digitized | None = None
    error: str | None = None


def apply(entry: Entry, answer: Digitized, updated: datetime) -> Entry:
    """The entry as a draft of what the model read; labels a person gave are kept."""
    return replace(
        entry,
        title=answer.title.strip() or entry.title,
        date=page_date(answer.date) or entry.date,
        pages=tuple(answer.notebook_pages) or entry.pages,
        tags=merge_labels(entry.tags, answer.tags),
        devices=merge_labels(entry.devices, answer.devices),
        summary=answer.summary.strip(),
        body=answer.markdown.strip() + "\n",
        status=Status.DRAFT,
        updated=updated,
    )
