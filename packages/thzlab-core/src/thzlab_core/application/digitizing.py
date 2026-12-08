"""What the model is told with the pages, and how its answer or failure is kept."""

from __future__ import annotations

from datetime import datetime

from thzlab_core.application.errors import DigitizeError
from thzlab_core.application.ports import Digitizer
from thzlab_core.domain.digitized import Attempt, DigitizeContext, Digitization
from thzlab_core.domain.info import JournalInfo
from thzlab_core.domain.query import Facets


def journal_tags(info: JournalInfo, used: Facets) -> tuple[str, ...]:
    """The journal's tags: those its entries have, the most used first, then those a
    person made that no entry has yet."""
    return tuple(dict.fromkeys((*(f.value for f in used.tags), *info.tags)))


def context_for(info: JournalInfo, used: Facets, hint: str) -> DigitizeContext:
    """The journal's instructions, notebooks and tags, and whether the model may make
    tags of its own."""
    return DigitizeContext(
        instructions=info.instructions,
        tags=journal_tags(info, used),
        new_tags=info.model_tags,
        notebooks=tuple(n.name for n in info.notebooks),
        hint=hint.strip(),
    )


def succeeded(result: Digitization, at: datetime, hint: str) -> Attempt:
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
    )


def failed(
    digitizer: Digitizer, error: DigitizeError, at: datetime, hint: str
) -> Attempt:
    return Attempt(
        at=at,
        model=digitizer.model,
        server=digitizer.server,
        hint=hint,
        error=str(error),
        prompt=error.prompt,
        raw=error.raw,
    )
