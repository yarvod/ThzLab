"""What the model is told with the pages, and how its answer or failure is kept."""

from __future__ import annotations

from datetime import datetime

from thzlab_core.application.ports import Digitizer
from thzlab_core.domain.digitized import Attempt, DigitizeContext, Digitization
from thzlab_core.domain.info import JournalInfo
from thzlab_core.domain.query import Facets


def context_for(info: JournalInfo, vocabulary: Facets, hint: str) -> DigitizeContext:
    """The journal's instructions, notebooks and the tags and devices it already uses,
    so that the model names them the same way."""
    return DigitizeContext(
        instructions=info.instructions,
        tags=tuple(f.value for f in vocabulary.tags),
        devices=tuple(f.value for f in vocabulary.devices),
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
    )


def failed(digitizer: Digitizer, error: Exception, at: datetime, hint: str) -> Attempt:
    return Attempt(
        at=at,
        model=digitizer.model,
        server=digitizer.server,
        hint=hint,
        error=str(error),
    )
