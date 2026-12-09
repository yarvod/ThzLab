"""The journal itself: its name, its tags, what the model is told, saved searches."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SavedSearch:
    name: str
    query: str


@dataclass(frozen=True)
class JournalInfo:
    """What `thzlab.toml` says of the journal."""

    name: str
    root: Path
    instructions: str = ""  # for the model: language, notation, abbreviations
    tags: tuple[str, ...] = ()  # made by a person, kept while no entry has them too
    model_tags: bool = False  # the model may make tags of its own
    model_tags_limit: int = 1  # at most this many of them an entry
    searches: tuple[SavedSearch, ...] = ()
