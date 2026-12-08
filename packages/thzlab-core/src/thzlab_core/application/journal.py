"""The journal: everything a window, the command line or a script does with it.

Every method is synchronous. `digitize` and `propose` wait for the model (seconds to
minutes): a window calls them in a worker thread while it keeps reading in its own;
writes take one lock, the index gives every thread its own connection.
"""

from __future__ import annotations

import secrets
import threading
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import timedelta
from pathlib import Path

from thzlab_core.application.digitizing import context_for, failed, succeeded
from thzlab_core.application.errors import (
    BrokenEntry,
    DigitizeError,
    ImageError,
    JournalError,
)
from thzlab_core.application.ports import (
    Clock,
    ConfigStore,
    Digitizer,
    EntryStore,
    Images,
    InboxStore,
    SearchIndex,
)
from thzlab_core.domain.digitized import Attempt, Digitization, apply
from thzlab_core.domain.entry import Entry, EntrySummary, Status, Version
from thzlab_core.domain.grouping import DEFAULT_GAP, InboxItem, suggest_groups
from thzlab_core.domain.ids import new_entry_id
from thzlab_core.domain.info import JournalInfo, NotebookPages, SavedSearch
from thzlab_core.domain.query import Facets, Hit, Query, TableRef, parse

DEFAULT_LIMIT = 200


@dataclass(frozen=True)
class Changes:
    """What changed on disk since the index last looked."""

    added: tuple[str, ...] = ()
    changed: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    broken: tuple[BrokenEntry, ...] = ()  # entries whose entry.md cannot be read

    def __bool__(self) -> bool:
        return bool(self.added or self.changed or self.removed or self.broken)


class Journal:
    def __init__(
        self,
        *,
        config: ConfigStore,
        entries: EntryStore,
        inbox: InboxStore,
        index: SearchIndex,
        images: Images,
        clock: Clock,
        digitizer: Callable[[str | None], Digitizer],
    ):
        self._config = config
        self._entries = entries
        self._inbox = inbox
        self._index = index
        self._images = images
        self._clock = clock
        self._digitizer = digitizer
        self._info = config.load()
        self._lock = threading.RLock()

    # The journal itself

    @property
    def info(self) -> JournalInfo:
        return self._info

    @property
    def root(self) -> Path:
        return self._info.root

    def update_info(self, info: JournalInfo) -> JournalInfo:
        """Name, notebooks, instructions for the model, the inbox folder."""
        with self._lock:
            self._config.save(info)
            self._info = self._config.load()
            return self._info

    def save_search(self, name: str, query: str) -> JournalInfo:
        """Keep a search under a name (one of that name is replaced)."""
        kept = tuple(s for s in self._info.searches if s.name != name)
        return self.update_info(
            replace(self._info, searches=(*kept, SavedSearch(name, query)))
        )

    def remove_search(self, name: str) -> JournalInfo:
        kept = tuple(s for s in self._info.searches if s.name != name)
        return self.update_info(replace(self._info, searches=kept))

    def close(self) -> None:
        self._index.close()

    # The inbox

    def inbox(self) -> list[InboxItem]:
        """Photos waiting to become entries, in the order taken."""
        items = [self._images.describe(path) for path in self._inbox.files()]
        return sorted(items, key=lambda item: (item.taken_at, item.name))

    def add_to_inbox(self, paths: Iterable[Path]) -> list[InboxItem]:
        """Copy photos (and the photos of folders) in; ones the journal has are skipped.
        The photos added."""
        with self._lock:
            known = self._known_photos()
            added = []
            for path in self._inbox.photos(paths):
                digest = self._images.sha256(path)
                if digest in known:
                    continue
                known.add(digest)
                added.append(self._images.describe(self._inbox.add(path)))
            return added

    def import_watched(self) -> list[InboxItem]:
        """Copy new photos from the journal's inbox folder (a phone's synced folder); the
        folder keeps them."""
        folder = self._info.inbox_watch
        if folder is None:
            return []
        return self.add_to_inbox([folder])

    def suggest_groups(
        self, items: Sequence[InboxItem] | None = None, gap: timedelta = DEFAULT_GAP
    ) -> list[tuple[InboxItem, ...]]:
        """Which photos are likely one entry: taken one after another."""
        return suggest_groups(list(self.inbox() if items is None else items), gap)

    def discard(self, items: Iterable[InboxItem]) -> None:
        """Photos of the inbox into the journal's `.trash/`."""
        with self._lock:
            for item in items:
                self._inbox.trash(item.path)

    # Entries

    def create_entry(self, items: Sequence[InboxItem], title: str = "") -> Entry:
        """A new entry of photos of the inbox, in this order; they move into it. It waits
        for `digitize`."""
        if not items:
            raise JournalError("an entry needs at least one photo")
        with self._lock:
            now = self._clock.now()
            entry_id = self._new_id()
            images = self._entries.add_pages(entry_id, [item.path for item in items])
            entry = Entry(
                id=entry_id,
                title=title,
                created=now,
                updated=now,
                status=Status.DIGITIZING,
                notebook=self._info.current_notebook,
                images=images,
            )
            return self._store(entry, keep_history=False)

    def new_entry(self, title: str = "", body: str = "") -> Entry:
        """An entry a person writes, with no photos."""
        with self._lock:
            now = self._clock.now()
            entry = Entry(
                id=self._new_id(),
                title=title,
                created=now,
                updated=now,
                status=Status.REVIEWED,
                notebook=self._info.current_notebook,
                body=body,
            )
            return self._store(entry, keep_history=False)

    def entry(self, entry_id: str) -> Entry:
        """Raises EntryNotFound, BrokenEntry."""
        return self._entries.read(entry_id)

    def summary(self, entry_id: str) -> EntrySummary | None:
        return self._index.summary(entry_id)

    def save(self, entry: Entry) -> Entry:
        """Write a changed entry; the version it replaces goes to `.history/`. Unchanged,
        nothing is written."""
        with self._lock:
            if self._entries.exists(entry.id):
                current = self._entries.read(entry.id)
                if replace(current, updated=entry.updated) == entry:
                    return current
            return self._store(
                replace(entry, updated=self._clock.now()), keep_history=True
            )

    def accept(self, entry_id: str) -> Entry:
        """A draft a person checked becomes part of the journal."""
        with self._lock:
            entry = self._entries.read(entry_id)
            return self._store(
                replace(entry, status=Status.REVIEWED, updated=self._clock.now()),
                keep_history=False,
            )

    def delete(self, entry_id: str) -> None:
        """The entry's folder into the journal's `.trash/`."""
        with self._lock:
            self._entries.trash(entry_id)
            self._index.remove(entry_id)

    def entry_dir(self, entry_id: str) -> Path:
        return self._entries.entry_dir(entry_id)

    def entry_file(self, entry_id: str) -> Path:
        return self._entries.entry_file(entry_id)

    def page_path(self, entry_id: str, image: str) -> Path:
        """An original page of an entry (`image` as in `Entry.images`)."""
        return self._entries.entry_dir(entry_id) / image

    def thumbnail(self, photo: Path, size: int = 256) -> Path:
        return self._images.thumbnail(photo, size)

    def history(self, entry_id: str) -> list[Version]:
        """Earlier versions of an entry, the newest first."""
        return self._entries.versions(entry_id)

    def version(self, entry_id: str, name: str) -> Entry:
        """An earlier version; `save` it to bring it back."""
        return self._entries.read_version(entry_id, name)

    # Digitizing

    def digitize(
        self, entry_id: str, provider: str | None = None, hint: str = ""
    ) -> Entry:
        """Read the entry's pages with a model (the default server when none is named);
        the entry becomes a draft of what it read. If the model fails, an entry that had
        no text yet becomes `failed`, and DigitizeError says why."""
        entry = self._entries.read(entry_id)
        try:
            result = self._read_pages(entry, provider, hint)
        except DigitizeError:
            if entry.status in (Status.DIGITIZING, Status.FAILED):
                with self._lock:
                    current = self._entries.read(entry_id)
                    self._store(
                        replace(
                            current, status=Status.FAILED, updated=self._clock.now()
                        ),
                        keep_history=False,
                    )
            raise
        with self._lock:
            current = self._entries.read(entry_id)
            return self._store(
                apply(current, result.answer, self._clock.now()),
                keep_history=current.status is not Status.DIGITIZING,
            )

    def propose(
        self, entry_id: str, provider: str | None = None, hint: str = ""
    ) -> Entry:
        """Read the pages again; the entry as the model would make it, not saved (`save`
        it if a person takes it). The attempt is kept either way."""
        entry = self._entries.read(entry_id)
        result = self._read_pages(entry, provider, hint)
        return apply(entry, result.answer, self._clock.now())

    def attempts(self, entry_id: str) -> list[Attempt]:
        """Every digitizing of the entry, the latest last: model, time, tokens, answer."""
        return self._entries.attempts(entry_id)

    # Finding

    def search(
        self, query: str | Query = "", limit: int = DEFAULT_LIMIT, offset: int = 0
    ) -> list[Hit]:
        """Entries a query finds: by relevance when it has words, else the newest first."""
        return self._index.search(_query(query), limit, offset)

    def count(self, query: str | Query = "") -> int:
        return self._index.count(_query(query))

    def facets(self, query: str | Query = "") -> Facets:
        return self._index.facets(_query(query))

    def tables(self, query: str | Query = "") -> list[TableRef]:
        """The tables of the entries a query finds."""
        return self._index.tables(_query(query))

    def notebook_pages(self, notebook: str) -> NotebookPages:
        """Which pages of a notebook entries cover."""
        found = self._index.pages(notebook)
        size = next((n.pages for n in self._info.notebooks if n.name == notebook), None)
        return NotebookPages(notebook, size or max(found, default=0), found)

    def sync(self) -> Changes:
        """Bring the index up to the files (edited elsewhere, pulled with git, written by
        another process); what changed."""
        with self._lock:
            on_disk = self._entries.stamps()
            indexed = self._index.stamps()
            added = tuple(sorted(i for i in on_disk if i not in indexed))
            changed = tuple(
                sorted(i for i in on_disk if i in indexed and indexed[i] != on_disk[i])
            )
            removed = tuple(sorted(i for i in indexed if i not in on_disk))
            broken = []
            for entry_id in added + changed:
                try:
                    self._index.put(self._entries.read(entry_id), on_disk[entry_id])
                except BrokenEntry as error:
                    self._index.remove(entry_id)
                    broken.append(error)
            for entry_id in removed:
                self._index.remove(entry_id)
            return Changes(added, changed, removed, tuple(broken))

    def reindex(self) -> Changes:
        """Build the index again from the files."""
        with self._lock:
            self._index.clear()
            return self.sync()

    # Inside

    def _store(self, entry: Entry, keep_history: bool) -> Entry:
        stamp = self._entries.write(entry, keep_history)
        self._index.put(entry, stamp)
        return entry

    def _new_id(self) -> str:
        now = self._clock.now()
        while True:
            entry_id = new_entry_id(now, secrets.token_bytes(3))
            if not self._entries.exists(entry_id):
                return entry_id

    def _known_photos(self) -> set[str]:
        files = self._inbox.files() + self._entries.page_files()
        return {self._images.sha256(path) for path in files}

    def _read_pages(
        self, entry: Entry, provider: str | None, hint: str
    ) -> Digitization:
        """Ask the model; keep the attempt in `digitized.json` whatever comes of it."""
        digitizer = self._digitizer(provider)
        at = self._clock.now()
        try:
            pages = self._pages_for_model(entry)
            context = context_for(self._info, self._index.facets(Query()), hint)
            result = digitizer.digitize(pages, context)
        except DigitizeError as error:
            self._entries.add_attempt(entry.id, failed(digitizer, error, at, hint))
            raise
        self._entries.add_attempt(entry.id, succeeded(result, at, hint))
        return result

    def _pages_for_model(self, entry: Entry) -> list[bytes]:
        if not entry.images:
            raise DigitizeError("the entry has no pages to read")
        pages = []
        for image in entry.images:
            try:
                pages.append(self._images.for_model(self.page_path(entry.id, image)))
            except ImageError as error:
                raise DigitizeError(f"page {image}: {error}") from error
        return pages


def _query(query: str | Query) -> Query:
    return parse(query) if isinstance(query, str) else query
