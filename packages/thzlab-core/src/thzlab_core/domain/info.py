"""The journal itself: its name, its paper notebooks, what the model is told, saved searches."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Notebook:
    """A paper notebook of the journal."""

    name: str
    pages: int | None = None  # how many pages it has, when known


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
    inbox_watch: Path | None = None  # a folder photos come to from a phone
    searches: tuple[SavedSearch, ...] = ()

    @property
    def current_notebook(self) -> str:
        """The notebook new entries go to: the last one listed."""
        return self.notebooks[-1].name if self.notebooks else ""


@dataclass(frozen=True)
class NotebookPages:
    """Which pages of a notebook entries cover: the notebook's map."""

    notebook: str
    pages: int  # how many pages to show: the notebook's, else the highest one seen
    entries: dict[int, tuple[str, ...]]  # page → ids of entries with it

    def missing(self) -> tuple[int, ...]:
        return tuple(p for p in range(1, self.pages + 1) if p not in self.entries)
