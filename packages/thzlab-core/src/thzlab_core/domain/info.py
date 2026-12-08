"""The journal itself: its name, its paper notebooks, its tags, what the model is told,
saved searches."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Notebook:
    """A paper notebook of the journal: where an entry's original pages are."""

    name: str


@dataclass(frozen=True)
class SavedSearch:
    name: str
    query: str


@dataclass(frozen=True)
class JournalInfo:
    """What `thzlab.toml` says of the journal."""

    name: str
    root: Path
    notebooks: tuple[Notebook, ...] = ()
    instructions: str = ""  # for the model: language, notation, abbreviations
    tags: tuple[str, ...] = ()  # made by a person, kept while no entry has them too
    model_tags: bool = False  # the model may make tags of its own
    searches: tuple[SavedSearch, ...] = ()

    @property
    def current_notebook(self) -> str:
        """The notebook new entries go to: the last one listed."""
        return self.notebooks[-1].name if self.notebooks else ""
