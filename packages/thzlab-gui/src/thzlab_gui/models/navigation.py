"""What the sidebar counts: photos in the inbox, drafts to review, the notebooks' pages,
and the tags and devices of the entries the current search finds."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal
from thzlab_core.domain.info import SavedSearch
from thzlab_core.domain.query import Facet, Facets

from thzlab_gui.models.inbox import InboxModel
from thzlab_gui.models.journal import JournalModel
from thzlab_gui.models.review import DRAFTS
from thzlab_gui.models.search import SearchModel

# Labels the sidebar lists, the most used first
LABELS_SHOWN = 30


@dataclass(frozen=True)
class NotebookCount:
    name: str
    covered: int  # pages entries have
    pages: int  # pages the notebook has (or the highest seen)


class NavigationModel(QObject):
    changed = Signal()

    def __init__(
        self,
        journal: JournalModel,
        search: SearchModel,
        inbox: InboxModel,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self._journal = journal
        self._search = search
        self._inbox = inbox
        self.drafts = 0
        self.total = 0
        self.notebooks: list[NotebookCount] = []
        for signal in (
            journal.entries_changed,
            journal.info_changed,
            search.changed,
            inbox.changed,
        ):
            signal.connect(self.refresh)
        self.refresh()

    @property
    def inbox(self) -> int:
        return self._inbox.count

    @property
    def searches(self) -> tuple[SavedSearch, ...]:
        return self._journal.info.searches

    @property
    def tags(self) -> tuple[Facet, ...]:
        return self.facets.tags[:LABELS_SHOWN]

    @property
    def devices(self) -> tuple[Facet, ...]:
        return self.facets.devices[:LABELS_SHOWN]

    def active(self, token: str) -> bool:
        return self._search.has(token)

    def refresh(self) -> None:
        journal = self._journal.journal
        self.drafts = journal.count(DRAFTS)
        self.total = journal.count()
        self.facets: Facets = journal.facets(self._search.query())  # what it finds
        self.labels: Facets = journal.facets()  # the whole journal's, for completion
        names = [n.name for n in journal.info.notebooks]
        names += [f.value for f in self.labels.notebooks if f.value not in names]
        self.notebooks = []
        for name in names:
            pages = journal.notebook_pages(name)
            self.notebooks.append(NotebookCount(name, len(pages.entries), pages.pages))
        self.changed.emit()
