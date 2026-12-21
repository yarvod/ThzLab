"""The journal: everything a window, the command line or a script does with it.

Every method is synchronous. `digitize` and `propose` wait for the model (seconds to
minutes): a window calls them in a worker thread while it keeps reading in its own;
writes take one lock, the index gives every thread its own connection.
"""

from __future__ import annotations

import secrets
import threading
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path

from thzlab_core.application.digitizing import (
    Part,
    context_for,
    failed,
    journal_tags,
    parts_of,
    succeeded,
)
from thzlab_core.application.errors import (
    BrokenEntry,
    DigitizeError,
    ImageError,
    JournalError,
)
from thzlab_core.application.ports import (
    Attachments,
    Clock,
    ConfigStore,
    Digitizer,
    EntryStore,
    Images,
    InboxStore,
    SearchIndex,
)
from thzlab_core.domain.attachment import Attachment
from thzlab_core.domain.digitized import (
    Attempt,
    DigitizeContext,
    Found,
    apply,
    combined,
    kept_as,
    last_reading,
    notes,
    page_date,
    pick,
)
from thzlab_core.domain.entry import (
    Entry,
    EntrySummary,
    Status,
    Version,
    merge_labels,
    normalize_label,
)
from thzlab_core.domain.grouping import InboxItem, in_order
from thzlab_core.domain.ids import new_entry_id
from thzlab_core.domain.info import JournalInfo, SavedSearch
from thzlab_core.domain.query import Facet, Facets, Hit, Query, TableRef, parse

DEFAULT_LIMIT = 200
# Photos one question to the model is about: more are read in parts, one after another
# (a model reads a few pages well, and its answer for many would run past its limit)
PAGES_PER_READING = 8
# An entry that goes on from another was made from photos of the same import, about the
# same time: the entries it may go on from are looked for among those made this close
JOIN_WINDOW = timedelta(days=1)


@dataclass(frozen=True)
class Proposal:
    """What reading an entry's pages again makes of it, not saved; and the entries of
    dates on its pages that no entry of its photos had (a page added later may begin a
    new one): new ones, or the journal's entries of those days they joined."""

    entry: Entry
    others: tuple[Entry, ...] = ()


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
        attachments: Attachments,
        clock: Clock,
        digitizer: Callable[[str | None], Digitizer],
    ):
        self._config = config
        self._entries = entries
        self._inbox = inbox
        self._index = index
        self._images = images
        self._attachments = attachments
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
        """Name, tags, instructions for the model, saved searches."""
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

    # Tags

    def known_tags(self) -> tuple[str, ...]:
        """The tags the model is told of and chooses among: those a person made and
        those of the entries (a tag the model made among them)."""
        return journal_tags(self._info, self._index.facets(Query()))

    def tags(self) -> list[Facet]:
        """The journal's tags and how many entries have each: those of its entries, the
        most used first, then those a person made that no entry has yet."""
        used = self._index.facets(Query())
        counts = {f.value: f.count for f in used.tags}
        return [Facet(t, counts.get(t, 0)) for t in journal_tags(self._info, used)]

    def add_tag(self, name: str) -> str:
        """A tag of the journal before any entry has it; as the journal spells it."""
        tag = _tag(name)
        with self._lock:
            if tag not in self._info.tags:
                self.update_info(replace(self._info, tags=(*self._info.tags, tag)))
            return tag

    def rename_tag(self, old: str, new: str) -> tuple[str, ...]:
        """`old` becomes `new` (as `normalize_label` spells it) in every entry; two tags
        become one when `new` is one already. The entries changed."""
        tag = _tag(new)
        with self._lock:
            changed = self._tagged(old)
            for entry_id in changed:
                entry = self._entries.read(entry_id)
                renamed = [tag if t == old else t for t in entry.tags]
                self.save(replace(entry, tags=merge_labels((), renamed)))
            kept = [tag if t == old else t for t in self._info.tags]
            self.update_info(replace(self._info, tags=merge_labels((), kept)))
            return changed

    def delete_tag(self, name: str) -> tuple[str, ...]:
        """The tag out of every entry and of the journal; the entries changed."""
        with self._lock:
            changed = self._tagged(name)
            for entry_id in changed:
                entry = self._entries.read(entry_id)
                self.save(
                    replace(entry, tags=tuple(t for t in entry.tags if t != name))
                )
            kept = tuple(t for t in self._info.tags if t != name)
            self.update_info(replace(self._info, tags=kept))
            return changed

    # The inbox

    def inbox(self) -> list[InboxItem]:
        """Photos waiting to become entries, in the order taken."""
        return in_order(self._images.describe(path) for path in self._inbox.files())

    def add_to_inbox(self, paths: Iterable[Path]) -> list[InboxItem]:
        """Copy photos (and the photos of folders) in; ones the journal has are skipped.
        The photos added."""
        with self._lock:
            return [
                self._images.describe(self._inbox.add(path))
                for path in self._new_photos(paths)
            ]

    def discard(self, items: Iterable[InboxItem]) -> None:
        """Photos of the inbox into the journal's `.trash/`."""
        with self._lock:
            for item in items:
                self._inbox.trash(item.path)

    # Entries

    def create_entry(self, items: Sequence[InboxItem], title: str = "") -> Entry:
        """A new entry of photos of the inbox, in this order; they move into it. It waits
        for `digitize`, which makes as many entries of them as the model finds, each
        with its own photos. Raises PhotosNotTaken when they cannot move: they are in
        the inbox still."""
        if not items:
            raise JournalError("an entry needs at least one photo")
        with self._lock:
            return self._create([item.path for item in items], title)

    def import_entry(self, paths: Iterable[Path], title: str = "") -> Entry | None:
        """A new entry of photos from outside the journal (and the photos of folders),
        in the order taken, waiting for `digitize`; ones the journal has are skipped,
        and None is given when it has them all. They are copied straight into the
        entry, never through the inbox: a window that has the journal open reads every
        photo that comes there, and Windows does not let a file being read move on.
        Raises PhotosNotTaken."""
        with self._lock:
            new = in_order(
                self._images.describe(path) for path in self._new_photos(paths)
            )
            if not new:
                return None
            photos = [item.path for item in new]
            return self._create(photos, title, copied=photos)

    def add_pages(
        self, entry_id: str, paths: Iterable[Path]
    ) -> tuple[Entry, tuple[str, ...]]:
        """Photos (and the photos of folders) become the entry's last pages, in the
        order taken: a photo of the inbox moves in, a photo the entry has (a page or a
        photo) is skipped, any other is copied in, another entry's too (a page where
        one entry ends and the next begins is both's). The entry and the pages added.
        Read the entry again (`propose`) to have them read with the others."""
        return self._add(
            entry_id,
            paths,
            self._entries.add_pages,
            lambda entry, added: replace(entry, images=(*entry.images, *added)),
        )

    def add_photos(
        self, entry_id: str, paths: Iterable[Path]
    ) -> tuple[Entry, tuple[str, ...]]:
        """Photos that are no pages (the set-up, a device, a sample, a screen) join the
        entry as its photos, in the order taken: kept with it, never read into its
        text. As with pages, a photo of the inbox moves in, one the entry has is
        skipped, any other is copied in. The entry and the photos added."""
        return self._add(
            entry_id,
            paths,
            self._entries.add_photos,
            lambda entry, added: replace(entry, photos=(*entry.photos, *added)),
        )

    def _add(
        self,
        entry_id: str,
        paths: Iterable[Path],
        put: Callable[[str, Sequence[Path], Collection[Path]], tuple[str, ...]],
        with_added: Callable[[Entry, tuple[str, ...]], Entry],
    ) -> tuple[Entry, tuple[str, ...]]:
        photos = self._inbox.photos(paths)
        if not photos:
            raise JournalError("no photos to add")
        with self._lock:
            entry = self._entries.read(entry_id)
            known = self._hashes(entry)
            waiting = {item.sha256: item.path for item in self.inbox()}
            new: list[Path] = []
            outside: list[Path] = []
            for item in in_order(self._images.describe(path) for path in photos):
                if item.sha256 in known:
                    continue
                known.add(item.sha256)
                if item.sha256 not in waiting:
                    outside.append(item.path)
                new.append(waiting.get(item.sha256, item.path))
            if not new:
                return entry, ()
            added = put(entry_id, new, outside)
            return self.save(with_added(entry, added)), added

    def remove_page(self, entry_id: str, image: str) -> tuple[Entry, InboxItem | None]:
        """A page out of the entry: a photo the model gave it that is another entry's,
        or no entry's. A photo another entry has too is deleted here (that one keeps
        it); else it goes back to the inbox, to be read with others or thrown away:
        the entry, and the photo in the inbox (None when it was deleted). Read the
        entry again to have the model read the pages left."""
        with self._lock:
            entry = self._entries.read(entry_id)
            if image not in entry.images:
                raise JournalError(f"{image} is not a page of {entry_id}")
            path = self.page_path(entry_id, image)
            digest = self._images.sha256(path)
            folder = self._entries.entry_dir(entry_id)
            elsewhere = any(
                self._images.sha256(other) == digest
                for other in self._entries.picture_files()
                if folder not in other.parents
            )
            back = None if elsewhere else self._images.describe(self._inbox.add(path))
            self._entries.remove_pictures(entry_id, [image])
            kept = tuple(i for i in entry.images if i != image)
            return self.save(replace(entry, images=kept)), back

    def remove_photo(self, entry_id: str, image: str) -> Entry:
        """A photo out of the entry, into the journal's `.trash/`."""
        with self._lock:
            entry = self._entries.read(entry_id)
            if image not in entry.photos:
                raise JournalError(f"{image} is not a photo of {entry_id}")
            self._entries.trash_picture(entry_id, image)
            kept = tuple(i for i in entry.photos if i != image)
            return self.save(replace(entry, photos=kept))

    def page_to_photo(self, entry_id: str, image: str) -> Entry:
        """A page that is none (the set-up, a device, a screen) becomes the entry's last
        photo. Read the entry again to have its text without it."""
        with self._lock:
            entry = self._entries.read(entry_id)
            if image not in entry.images:
                raise JournalError(f"{image} is not a page of {entry_id}")
            (moved,) = self._entries.add_photos(
                entry_id, [self.page_path(entry_id, image)]
            )
            return self.save(
                replace(
                    entry,
                    images=tuple(i for i in entry.images if i != image),
                    photos=(*entry.photos, moved),
                    rotations=(*entry.rotations, (moved, entry.rotation(image))),
                )
            )

    def photo_to_page(self, entry_id: str, image: str) -> Entry:
        """A photo that is a page of the journal becomes the entry's last page. Read the
        entry again to have it read with the others."""
        with self._lock:
            entry = self._entries.read(entry_id)
            if image not in entry.photos:
                raise JournalError(f"{image} is not a photo of {entry_id}")
            (moved,) = self._entries.add_pages(
                entry_id, [self.page_path(entry_id, image)]
            )
            return self.save(
                replace(
                    entry,
                    images=(*entry.images, moved),
                    photos=tuple(i for i in entry.photos if i != image),
                    rotations=(*entry.rotations, (moved, entry.rotation(image))),
                )
            )

    def order_pages(self, entry_id: str, images: Sequence[str]) -> Entry:
        """The entry's pages in another order, none added or left out. Read it again
        to have the model read them so."""
        with self._lock:
            entry = self._entries.read(entry_id)
            if sorted(images) != sorted(entry.images):
                raise JournalError("only the entry's own pages, each once, are ordered")
            return self.save(replace(entry, images=tuple(images)))

    def order_photos(self, entry_id: str, photos: Sequence[str]) -> Entry:
        """The entry's photos in another order, none added or left out."""
        with self._lock:
            entry = self._entries.read(entry_id)
            if sorted(photos) != sorted(entry.photos):
                raise JournalError(
                    "only the entry's own photos, each once, are ordered"
                )
            return self.save(replace(entry, photos=tuple(photos)))

    def rotate_page(self, entry_id: str, image: str, degrees: int) -> Entry:
        """A page (or photo) turned by `degrees` clockwise from as it was photographed
        (0, 90, 180, 270): as a person sees it upright, and as the model is given it.
        The photo itself stays as it was taken."""
        if degrees % 90:
            raise JournalError("a page is turned by quarters")
        with self._lock:
            entry = self._entries.read(entry_id)
            if image not in (*entry.images, *entry.photos):
                raise JournalError(f"{image} is not a page or photo of {entry_id}")
            turned = entry.rotated(image, degrees)
            if turned == entry:
                return entry
            # No version of its own in `.history/`: how a page is held changes nothing
            # it says
            return self._store(
                replace(turned, updated=self._clock.now()), keep_history=False
            )

    def join(self, entry_id: str, into: str) -> Entry:
        """An entry that goes on from another (its photo begins before any date) joins
        it: its pages become the other's last pages and its photos the other's last
        photos (those it has already are not
        added twice), its text follows the other's, its tags are added, and so do the
        readings of its photos; it goes to the trash. Read the joined entry again (`propose`) to have its pages read as
        one."""
        if entry_id == into:
            raise JournalError("an entry cannot join itself")
        with self._lock:
            part = self._entries.read(entry_id)
            whole = self._entries.read(into)
            known = self._hashes(whole)
            new, pictures = (
                [
                    image
                    for image in images
                    if self._images.sha256(self.page_path(part.id, image)) not in known
                ]
                for images in (part.images, part.photos)
            )
            added = self._entries.copy_pages(
                whole.id, [self.page_path(part.id, image) for image in new]
            )
            photos = self._entries.copy_photos(
                whole.id, [self.page_path(part.id, image) for image in pictures]
            )
            turned = tuple(
                (copy, part.rotation(image))
                for image, copy in (*zip(new, added), *zip(pictures, photos))
            )
            for attempt in kept_as(
                self._entries.attempts(part.id), dict(zip(new, added))
            ):
                self._entries.add_attempt(whole.id, attempt)
            joined = self.save(
                replace(
                    whole,
                    images=(*whole.images, *added),
                    photos=(*whole.photos, *photos),
                    rotations=(*whole.rotations, *turned),
                    body=_joined(whole.body, part.body),
                    tags=merge_labels(whole.tags, part.tags),
                )
            )
            self.delete(part.id)
            return joined

    def preceding(self, entry_id: str, limit: int = 8) -> list[EntrySummary]:
        """Entries the entry may go on from, the likeliest first: those with text made
        within `JOIN_WINDOW` of it that share none of its photos; first those
        photographed before its first page, of them first those the model found to go
        on past their last page, the last photographed first (of entries on one photo,
        the latest date first); then those photographed after it."""
        entry = self._entries.read(entry_id)
        if not entry.images:
            return []
        photos = self._hashes(entry)
        start = self._images.taken_at(self.page_path(entry.id, entry.images[0]))
        ranked = []
        for summary in self._summaries():
            if (
                summary.id == entry.id
                or summary.status.unread
                or abs(summary.created - entry.created) > JOIN_WINDOW
            ):
                continue
            other = self._entries.read(summary.id)
            if not other.images or self._hashes(other) & photos:
                continue
            taken = max(
                self._images.taken_at(self.page_path(other.id, image))
                for image in other.images
            )
            after = taken > start
            read = last_reading(self._entries.attempts(other.id))
            goes_on = notes(other, read).goes_on
            ranked.append(
                (
                    after,
                    not goes_on,
                    taken - start if after else start - taken,
                    -(summary.date.toordinal() if summary.date else 0),
                    summary,
                )
            )
        ranked.sort(key=lambda rank: rank[:4])
        return [rank[4] for rank in ranked[:limit]]

    def new_entry(self, title: str = "", body: str = "") -> Entry:
        """An entry a person writes, with no photos."""
        with self._lock:
            now = self._clock.now()
            entry = Entry(
                id=self._new_id(),
                title=title,
                created=now,
                updated=now,
                status=Status.READY,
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
        """An original page or photo of an entry (as in `Entry.images`, `Entry.photos`)."""
        return self._entries.entry_dir(entry_id) / image

    def thumbnail(self, photo: Path, size: int = 256) -> Path:
        """A picture of the photo; a photo moved since it was asked for (into an entry,
        out of one) is a JournalError."""
        try:
            return self._images.thumbnail(photo, size)
        except FileNotFoundError:
            raise JournalError(f"{photo.name} is not there any more") from None

    def attachments(self, entry: Entry) -> list[Attachment]:
        """The folders and files attached to an entry, as they are now."""
        return [self._attachments.describe(text) for text in entry.attachments]

    def sort_dropped(self, paths: Iterable[Path]) -> tuple[list[Path], list[Path]]:
        """What is given to an entry, sorted: photos (its pages or its photos), then
        folders and other files (to attach)."""
        photos, others = [], []
        for path in paths:
            (photos if self._inbox.is_photo(path) else others).append(path)
        return photos, others

    def attach(self, entry_id: str, paths: Iterable[Path]) -> Entry:
        """Attach folders or files (a measurement's data, its reports); one attached
        already is not attached again."""
        with self._lock:
            entry = self._entries.read(entry_id)
            spelled = [self._attachments.spell(p) for p in paths]
            added = tuple(dict.fromkeys((*entry.attachments, *spelled)))
            return self.save(replace(entry, attachments=added))

    def detach(self, entry_id: str, text: str) -> Entry:
        """Take an attachment off the entry (`text` as the entry keeps it); the folder or
        file itself stays where it is."""
        with self._lock:
            entry = self._entries.read(entry_id)
            kept = tuple(a for a in entry.attachments if a != text)
            return self.save(replace(entry, attachments=kept))

    def history(self, entry_id: str) -> list[Version]:
        """Earlier versions of an entry, the newest first."""
        return self._entries.versions(entry_id)

    def version(self, entry_id: str, name: str) -> Entry:
        """An earlier version; `save` it to bring it back."""
        return self._entries.read_version(entry_id, name)

    # Digitizing

    def digitize(
        self, entry_id: str, provider: str | None = None, hint: str = ""
    ) -> tuple[Entry, ...]:
        """Read the entry's pages with a model (the default server when none is named)
        into the journal; many photos go in parts, one after another. The pages may
        hold several entries, one per date written, each on some of the photos; photos
        the model finds to be no pages (the set-up, a device) become photos of the
        entry they belong to. Read the first time, the entry becomes the first,
        keeping only its photos, and each
        other one a new entry with copies of its photos; read again, the entry becomes
        the one of its date, and a new entry is made only of a date no entry with one
        of its photos has (a page added later). A new entry of a day the journal has an
        entry of joins that entry (`join`): a day is one entry, however many times its
        pages are sent. The entries read, the entry's first (or the entry of its day it
        joined). If the model fails, an entry that had no text yet becomes `failed`,
        and DigitizeError says why."""
        entry = self._entries.read(entry_id)
        try:
            reading, context = self._read(entry, provider, hint)
        except DigitizeError:
            if entry.status.unread:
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
            now = self._clock.now()
            current = self._entries.read(entry_id)
            found = combined(reading, current.images)
            new = current.status.unread
            if new:
                first, *others = found
                made = [
                    self._split_off(current, f, now, context, reading) for f in others
                ]
                kept = {*first.pages, *first.photos}
                gone = [i for i in current.images if i not in kept]
                if gone:  # copied to the entries they hold
                    self._entries.remove_pictures(current.id, gone)
                photos = self._entries.add_photos(
                    current.id, [self.page_path(current.id, i) for i in first.photos]
                )
                current = replace(
                    current,
                    images=first.pages,
                    photos=(*current.photos, *photos),
                    rotations=(
                        *current.rotations,
                        *zip(photos, map(current.rotation, first.photos)),
                    ),
                )
            else:  # its photos' other entries are entries of their own already
                first = pick(found, current)
                made = [
                    self._split_off(current, f, now, context, reading)
                    for f in self._unmade(current, found, first)
                ]
            self._keep_reading(current, reading)
            read = self._store(
                apply(current, first.read, now, context.allowed_tags(first.read.tags)),
                keep_history=current.status is not Status.DIGITIZING,
            )
            if new:
                return self._settled([read, *made], keep=[])
            return (read, *self._settled(made, keep=[read]))

    def propose(
        self, entry_id: str, provider: str | None = None, hint: str = ""
    ) -> Proposal:
        """Read the pages again; the entry as the model would make it, not saved (`save`
        it if a person takes it). Of several entries on its photos, the one of its
        date; of a date no entry with one of its photos has, a new entry (saved) with
        copies of its photos, or the journal's entry of that day it joined. The reading
        is kept either way."""
        entry = self._entries.read(entry_id)
        reading, context = self._read(entry, provider, hint)
        found = combined(reading, entry.images)
        read = pick(found, entry)
        with self._lock:
            now = self._clock.now()
            self._keep_reading(entry, reading)
            others = self._settled(
                [
                    self._split_off(entry, unmade, now, context, reading)
                    for unmade in self._unmade(entry, found, read)
                ],
                keep=[entry],
            )
        return Proposal(
            apply(entry, read.read, now, context.allowed_tags(read.read.tags)), others
        )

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

    def _create(
        self, photos: Sequence[Path], title: str, copied: Collection[Path] = ()
    ) -> Entry:
        """A new entry of these photos, waiting for the model."""
        now = self._clock.now()
        entry, stamp = self._entries.create(
            Entry(
                id=self._new_id(),
                title=title,
                created=now,
                updated=now,
                status=Status.DIGITIZING,
            ),
            photos,
            copied,
        )
        self._index.put(entry, stamp)
        return entry

    def _new_photos(self, paths: Iterable[Path]) -> list[Path]:
        """The photos among `paths` (and in the folders among them) the journal has
        not, each once."""
        known = self._known_photos()
        new = []
        for path in self._inbox.photos(paths):
            digest = self._images.sha256(path)
            if digest not in known:
                known.add(digest)
                new.append(path)
        return new

    def _new_id(self) -> str:
        now = self._clock.now()
        while True:
            entry_id = new_entry_id(now, secrets.token_bytes(3))
            if not self._entries.exists(entry_id):
                return entry_id

    def _known_photos(self) -> set[str]:
        files = self._inbox.files() + self._entries.picture_files()
        return {self._images.sha256(path) for path in files}

    def _read(
        self, entry: Entry, provider: str | None, hint: str
    ) -> tuple[list[Attempt], DigitizeContext]:
        """Ask the model about the entry's photos, `PAGES_PER_READING` at a time: the
        attempts, to keep with the entries made of them. If a part fails, the attempts
        so far and the failure are kept with the entry, and DigitizeError raised."""
        if not entry.images:
            raise DigitizeError("the entry has no pages to read")
        digitizer = self._digitizer(provider)
        context = context_for(self._info, self.known_tags(), hint)
        attempts = []
        for part in parts_of(entry.images, PAGES_PER_READING, secrets.token_hex(4)):
            at = self._clock.now()
            try:
                pages = self._pages_for_model(entry, part)
                result = digitizer.digitize(pages, context)
            except DigitizeError as error:
                attempts.append(failed(digitizer, error, at, hint, part))
                for attempt in attempts:
                    self._entries.add_attempt(entry.id, attempt)
                raise
            attempts.append(succeeded(result, at, hint, part))
        return attempts, context

    def _keep_reading(self, entry: Entry, reading: list[Attempt]) -> None:
        """The reading's attempts in `digitized.json` of an entry made of it (its
        photos named as the reading named them)."""
        for attempt in kept_as(reading, {image: image for image in entry.images}):
            self._entries.add_attempt(entry.id, attempt)

    def _split_off(
        self,
        source: Entry,
        found: Found,
        now: datetime,
        context: DigitizeContext,
        reading: list[Attempt],
    ) -> Entry:
        """Another entry found on the photos of `source`: an entry of its own, with
        copies of its pages and photos and the attempts that read them."""
        entry_id = self._new_id()
        images = self._entries.copy_pages(
            entry_id, [self.page_path(source.id, page) for page in found.pages]
        )
        photos = self._entries.copy_photos(
            entry_id, [self.page_path(source.id, photo) for photo in found.photos]
        )
        for attempt in kept_as(reading, dict(zip(found.pages, images))):
            self._entries.add_attempt(entry_id, attempt)
        entry = Entry(
            id=entry_id,
            created=now,
            updated=now,
            status=Status.DIGITIZING,
            images=images,
            photos=photos,
            rotations=tuple(
                (copy, source.rotation(picture))
                for picture, copy in (
                    *zip(found.pages, images),
                    *zip(found.photos, photos),
                )
            ),
        )
        return self._store(
            apply(entry, found.read, now, context.allowed_tags(found.read.tags)),
            keep_history=False,
        )

    def _settled(self, made: list[Entry], keep: list[Entry]) -> tuple[Entry, ...]:
        """The entries a reading made, each joined (`join`) to the journal's entry of
        its day when there is one: pages of a day read apart, or sent again, make no
        second entry of it. Entries of this reading are none's home, and neither are
        those in `keep` (the entry read again stays as it is). The entries they are
        now, each once, in their order."""
        reading = {entry.id for entry in (*made, *keep)}
        homes: dict[str, None] = {}
        for entry in made:
            home = self._day_entry(entry.day, besides=reading)
            if home is not None:
                self.join(entry.id, home)
            homes.setdefault(home or entry.id, None)
        return tuple(self._entries.read(entry_id) for entry_id in homes)

    def _day_entry(self, day: date, besides: set[str]) -> str | None:
        """The journal's entry of a day read already (the first made, of several)."""
        query = Query(date_from=day, date_to=day)
        found = [
            hit.entry
            for hit in self._index.search(query, self._index.count(query), 0)
            if hit.entry.id not in besides and not hit.entry.status.unread
        ]
        first = min(found, key=lambda summary: summary.created, default=None)
        return first.id if first else None

    def _unmade(self, entry: Entry, found: list[Found], picked: Found) -> list[Found]:
        """The entries a reading of `entry`'s pages found besides `picked` that the
        journal has none of: of a date (or no date) that no other entry with one of
        these photos has, one per date."""
        others = [f for f in found if f is not picked]
        if not others:
            return []
        photos = self._hashes(entry)
        days = {page_date(f.read.date) for f in others}
        made = {page_date(picked.read.date), entry.date}
        for summary in self._summaries():
            if (
                summary.id != entry.id
                and summary.date in days - made
                and self._hashes(self._entries.read(summary.id)) & photos
            ):
                made.add(summary.date)
        unmade = []
        for f in others:
            day = page_date(f.read.date)
            if day not in made:
                made.add(day)
                unmade.append(f)
        return unmade

    def _hashes(self, entry: Entry) -> set[str]:
        """The hashes of the entry's pages and photos: entries made of one reading have
        copies."""
        return {
            self._images.sha256(self.page_path(entry.id, i))
            for i in (*entry.images, *entry.photos)
        }

    def _summaries(self) -> list[EntrySummary]:
        everything = Query()
        found = self._index.search(everything, self._index.count(everything), 0)
        return [hit.entry for hit in found]

    def _tagged(self, tag: str) -> tuple[str, ...]:
        query = Query(tags=(tag,))
        found = self._index.search(query, self._index.count(query), 0)
        return tuple(hit.entry.id for hit in found)

    def _pages_for_model(self, entry: Entry, part: Part) -> list[bytes]:
        pages = []
        for image in part.pages:
            try:
                pages.append(
                    self._images.for_model(
                        self.page_path(entry.id, image), entry.rotation(image)
                    )
                )
            except ImageError as error:
                raise DigitizeError(f"page {image}: {error}") from error
        return pages


def _query(query: str | Query) -> Query:
    return parse(query) if isinstance(query, str) else query


def _joined(first: str, then: str) -> str:
    """Two texts as one, a blank line between."""
    parts = [text.strip() for text in (first, then) if text.strip()]
    return "\n\n".join(parts) + "\n" if parts else ""


def _tag(name: str) -> str:
    tag = normalize_label(name)
    if not tag:
        raise JournalError("a tag needs a name")
    return tag
