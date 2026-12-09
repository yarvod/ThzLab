"""What the model is told with the pages, and how its answer or failure is kept."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from thzlab_core.application.errors import DigitizeError
from thzlab_core.application.ports import Digitizer
from thzlab_core.domain.digitized import Attempt, DigitizeContext, Digitization
from thzlab_core.domain.info import JournalInfo
from thzlab_core.domain.query import Facets


def journal_tags(info: JournalInfo, used: Facets) -> tuple[str, ...]:
    """The journal's tags: those its entries have (`used`), the most used first, then
    those a person made that no entry has yet."""
    return tuple(dict.fromkeys((*(f.value for f in used.tags), *info.tags)))


def context_for(info: JournalInfo, known: Sequence[str], hint: str) -> DigitizeContext:
    """The journal's instructions and the tags it knows (`known`), and how many tags
    of its own the model may make an entry."""
    return DigitizeContext(
        instructions=info.instructions,
        tags=tuple(known),
        new_tags=info.model_tags_limit if info.model_tags else 0,
        hint=hint.strip(),
    )


@dataclass(frozen=True)
class Part:
    """Which of an entry's photos one question to the model is about: a reading of
    many photos goes in parts, one after another."""

    pages: tuple[str, ...]
    reading: str = ""
    number: int = 1
    of: int = 1


def parts_of(images: Sequence[str], size: int, reading: str) -> list[Part]:
    """The photos in parts of at most `size`, in their order."""
    chunks = [tuple(images[i : i + size]) for i in range(0, len(images), size)]
    return [Part(chunk, reading, n, len(chunks)) for n, chunk in enumerate(chunks, 1)]


def succeeded(result: Digitization, at: datetime, hint: str, part: Part) -> Attempt:
    return Attempt(
        at=at,
        model=result.model,
        server=result.server,
        hint=hint,
        seconds=result.seconds,
        tokens_in=result.tokens_in,
        tokens_out=result.tokens_out,
        answer=result.answer,
        prompt=result.prompt,
        raw=result.raw,
        pages=list(part.pages),
        reading=part.reading,
        part=part.number,
        parts=part.of,
    )


def failed(
    digitizer: Digitizer, error: DigitizeError, at: datetime, hint: str, part: Part
) -> Attempt:
    return Attempt(
        at=at,
        model=digitizer.model,
        server=digitizer.server,
        hint=hint,
        error=str(error),
        prompt=error.prompt,
        raw=error.raw,
        pages=list(part.pages),
        reading=part.reading,
        part=part.number,
        parts=part.of,
    )
