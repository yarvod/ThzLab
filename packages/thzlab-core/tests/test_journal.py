import io
import os
import threading
from dataclasses import replace
from datetime import date, datetime, timedelta

import msgspec
import pytest

from thzlab_core.adapters.simulated import SimulatedDigitizer
from thzlab_core.application import journal as journal_module
from thzlab_core.application.errors import DigitizeError, JournalError, NotAJournal
from thzlab_core.compose import find_journal, init_journal, open_journal
from thzlab_core.domain.attachment import Kind
from thzlab_core.domain.digitized import ReadingNotes, last_reading, notes
from thzlab_core.domain.entry import Status

TAKEN = datetime(2026, 12, 8, 14, 31).astimezone()


class OnDay:
    """The journal's model, the first entry it finds dated `day`."""

    def __init__(self, model, day: str):
        self._model = model
        self._day = day
        self.model, self.server = model.model, model.server

    def digitize(self, pages, context):
        result = self._model.digitize(pages, context)
        result.answer.entries[0].date = self._day
        return result


def digitized_entry(journal, photo, name="p.jpg", taken=TAKEN, day=None):
    """An entry of a photo, read; of `day` when given (a day the journal has an entry
    of already would join it)."""
    items = journal.add_to_inbox([photo(name, taken)])
    entry = journal.create_entry(items)
    if day is None:
        (draft,) = journal.digitize(entry.id)
        return draft
    model = journal._digitizer
    journal._digitizer = lambda provider: OnDay(model(provider), day)
    try:
        (draft,) = journal.digitize(entry.id)
    finally:
        journal._digitizer = model
    return draft


def test_init_makes_a_journal_and_finds_it_from_below(tmp_path):
    journal = init_journal(tmp_path / "j", "SIS lab")
    assert journal.info.name == "SIS lab"
    assert (tmp_path / "j" / ".gitignore").read_text(
        encoding="utf-8"
    ) == ".thzlab/\n.trash/\n"
    (tmp_path / "j" / "entries" / "deep").mkdir()
    assert find_journal(tmp_path / "j" / "entries" / "deep") == tmp_path / "j"
    assert find_journal(tmp_path) is None
    with pytest.raises(JournalError):
        init_journal(tmp_path / "j")
    with pytest.raises(NotAJournal):
        open_journal(tmp_path)
    journal.close()


def test_inbox_skips_photos_it_has(journal, photo):
    first = photo("a.jpg", TAKEN)
    second = photo("b.jpg", TAKEN + timedelta(minutes=2), color=(1, 2, 3))
    added = journal.add_to_inbox([first.parent])
    assert [i.name for i in added] == ["a.jpg", "b.jpg"]
    assert added[0].taken_at == TAKEN
    assert journal.add_to_inbox([first, second]) == []
    assert first.exists()  # copied, never taken from where it was


def test_photos_become_an_entry_without_the_inbox(journal, photo):
    waiting = photo("w.jpg", TAKEN, color=(9, 9, 9))
    journal.add_to_inbox([waiting])
    later = photo("a.jpg", TAKEN + timedelta(minutes=2))
    first = photo("b.jpg", TAKEN, color=(1, 2, 3))

    entry = journal.import_entry([later, waiting, first])

    assert entry.status is Status.DIGITIZING
    assert [journal.page_path(entry.id, i).read_bytes() for i in entry.images] == [
        first.read_bytes(),
        later.read_bytes(),
    ]  # in the order taken; the one waiting in the inbox stays there
    assert [i.name for i in journal.inbox()] == ["w.jpg"]
    assert later.exists() and first.exists()  # copied
    assert journal.import_entry([later, waiting, first]) is None


def test_photos_join_an_entry_all_or_none(journal, photo, hold):
    entry = digitized_entry(journal, photo)
    outside = photo("a.jpg", TAKEN + timedelta(minutes=1), color=(1, 1, 1))
    items = journal.add_to_inbox(
        [
            photo("b.jpg", TAKEN + timedelta(minutes=2), color=(2, 2, 2)),
            photo("c.jpg", TAKEN + timedelta(minutes=3), color=(3, 3, 3)),
        ]
    )
    hold(items[1].path)

    with pytest.raises(JournalError, match="c.jpg"):
        journal.add_pages(entry.id, [outside, *(i.path for i in items)])

    assert journal.entry(entry.id) == entry
    pages = journal.entry_dir(entry.id) / "pages"
    assert [p.name for p in pages.iterdir()] == ["p1.jpg"]
    assert [i.name for i in journal.inbox()] == ["b.jpg", "c.jpg"]
    assert outside.exists()


def test_an_entry_of_a_photo_in_use_is_not_made(journal, photo, hold):
    items = journal.add_to_inbox(
        [photo("a.jpg", TAKEN), photo("b.jpg", TAKEN, color=(1, 2, 3))]
    )
    hold(items[1].path)

    with pytest.raises(JournalError, match="b.jpg"):
        journal.create_entry(items)

    assert [i.name for i in journal.inbox()] == ["a.jpg", "b.jpg"]
    assert list((journal.root / "entries").iterdir()) == []


def test_photos_of_an_entry_are_not_imported_again(journal, photo):
    entry = digitized_entry(journal, photo)
    assert journal.inbox() == []
    assert journal.add_to_inbox([photo("again.jpg", TAKEN)]) == []
    assert entry.images == ("pages/p1.jpg",)


def test_from_photos_straight_into_the_journal(journal, photo):
    items = journal.add_to_inbox(
        [
            photo("a.jpg", TAKEN),
            photo("b.jpg", TAKEN + timedelta(minutes=1), color=(9, 9, 9)),
        ]
    )
    assert journal.inbox() == items  # in the order taken
    entry = journal.create_entry(items)
    assert entry.status is Status.DIGITIZING
    assert journal.inbox() == []

    (read,) = journal.digitize(entry.id)
    assert read.status is Status.READY  # nobody has to accept it
    assert read.tags == ()  # the journal has no tags, and the model makes none
    assert len(read.tables) == 1 and len(read.diagrams) == 1 and len(read.doubts) == 1
    assert journal.count("status:ready") == 1
    assert journal.count("status:digitizing") == 0
    (attempt,) = journal.attempts(entry.id)
    assert attempt.model == "simulated"
    assert attempt.answer.entries[0].title == read.title
    assert '"entries"' in attempt.raw and "[photo 2: JPEG" in attempt.prompt
    assert len(items) == 2


def test_search_filters_facets_and_tables(journal, photo):
    journal.update_info(replace(journal.info, model_tags=True, model_tags_limit=2))
    entry = digitized_entry(journal, photo)
    note = journal.new_entry("Охлаждение", "Залили гелий в 10:40.\n")
    journal.save(replace(note, tags=("cryo",), date=date(2026, 12, 8)))

    assert [h.entry.id for h in journal.search("смесит")] == [entry.id]
    (hit,) = journal.search("гелий")
    start, end = hit.marks[0]
    assert hit.snippet[start:end] == "гелий"
    assert [h.entry.id for h in journal.search("#cryo")] == [note.id]
    assert journal.count("#sis has:table has:diagram has:doubt") == 1
    assert journal.count("date:2026-12-08") == 2
    assert journal.count("date:2025") == 0
    facets = journal.facets()
    assert facets.total == 2
    assert {f.value: f.count for f in facets.tags} == {"cryo": 1, "iv": 1, "sis": 1}
    (ref,) = journal.tables("#iv")
    assert ref.entry_id == entry.id and ref.table.units == ("mV", "uA")
    assert journal.tables("#cryo") == []


def test_saving_keeps_history_and_unchanged_saves_nothing(journal):
    entry = journal.new_entry("Запись", "текст\n")
    assert journal.save(entry) == entry
    assert journal.history(entry.id) == []
    changed = journal.save(replace(entry, body="другой текст\n"))
    (version,) = journal.history(entry.id)
    assert journal.version(entry.id, version.name).body == "текст\n"
    assert journal.entry(entry.id).body == changed.body


def test_sync_sees_files_changed_elsewhere(journal):
    first = journal.new_entry("Первая")
    second = journal.new_entry("Вторая")
    assert not journal.sync()

    file = journal.entry_file(first.id)
    times = {
        path: path.stat().st_mtime_ns for path in (file, journal.entry_file(second.id))
    }
    file.write_text(
        file.read_text(encoding="utf-8").replace("Первая", "Изменённая"),
        encoding="utf-8",
    )
    journal.entry_file(second.id).write_text(
        "---\ntitle: [unclosed\n---\n", encoding="utf-8"
    )
    # Changed within one tick of the file system's clock, as Windows may keep it
    for path, ns in times.items():
        os.utime(path, ns=(ns, ns))
    changes = journal.sync()
    assert set(changes.changed) == {first.id, second.id}
    assert [b.entry_id for b in changes.broken] == [second.id]
    assert [h.entry.title for h in journal.search()] == ["Изменённая"]

    journal.delete(first.id)
    assert journal.search() == []
    assert (journal.root / ".trash" / "entries" / first.id).exists()


def test_reindex_builds_the_index_from_files(journal, photo):
    entry = digitized_entry(journal, photo)
    journal.close()  # Windows deletes no file a connection holds open
    (journal.root / ".thzlab" / "index.sqlite").unlink()
    reopened = open_journal(journal.root, simulate=True)
    assert [h.entry.id for h in reopened.search("смеситель")] == [entry.id]
    assert reopened.reindex().added == (entry.id,)
    reopened.close()


def test_a_failed_model_marks_a_new_entry_failed(journal, photo, monkeypatch):
    items = journal.add_to_inbox([photo("a.jpg", TAKEN)])
    entry = journal.create_entry(items)

    class Refusing:
        model = "broken"
        server = "nowhere"

        def digitize(self, pages, context):
            raise DigitizeError("nowhere refused the key (401)")

    monkeypatch.setattr(journal, "_digitizer", lambda provider: Refusing())
    with pytest.raises(DigitizeError, match="401"):
        journal.digitize(entry.id)
    assert journal.entry(entry.id).status is Status.FAILED
    (attempt,) = journal.attempts(entry.id)
    assert attempt.error == "nowhere refused the key (401)" and attempt.answer is None


def test_propose_leaves_the_entry_as_it_is(journal, photo):
    entry = digitized_entry(journal, photo)
    edited = journal.save(replace(entry, body="правка\n"))
    proposal = journal.propose(entry.id, hint="две колонки")
    assert proposal.others == ()
    assert proposal.entry.body != edited.body
    assert journal.entry(entry.id).body == "правка\n"
    assert [a.hint for a in journal.attempts(entry.id)] == ["", "две колонки"]


def test_one_photo_with_two_dates_makes_two_entries(journal, photo, monkeypatch):
    monkeypatch.setattr(journal, "_digitizer", lambda provider: SimulatedDigitizer(2))
    items = journal.add_to_inbox([photo("a.jpg", TAKEN)])
    entry = journal.create_entry(items)
    first, later = journal.digitize(entry.id)
    assert first.id == entry.id and first.date == date(2026, 12, 8)
    assert later.id != entry.id and later.date == date(2026, 12, 9)
    assert later.status is Status.READY and later.title == "Охлаждение криостата"
    assert later.images == ("pages/p1.jpg",)
    assert journal.page_path(later.id, later.images[0]).is_file()
    assert journal.page_path(entry.id, first.images[0]).is_file()
    assert [a.model for a in journal.attempts(later.id)] == ["simulated"]
    assert journal.count("status:ready") == 2
    # Read again, each entry gets what the model read under its own date
    assert journal.propose(later.id).entry.title == "Охлаждение криостата"
    assert journal.propose(entry.id).entry.title == first.title


def test_reading_an_entry_again_makes_no_new_entries(journal, photo, monkeypatch):
    """Only the first reading splits the photos into entries; read again, an entry gets
    what the model read under its own date, and the photos' other entries, entries of
    their own already, are not made again."""
    monkeypatch.setattr(journal, "_digitizer", lambda provider: SimulatedDigitizer(2))
    entry = journal.create_entry(journal.add_to_inbox([photo("a.jpg", TAKEN)]))
    first, later = journal.digitize(entry.id)
    journal.save(replace(later, body="правка\n"))

    (again,) = journal.digitize(later.id)
    assert again.id == later.id and again.title == "Охлаждение криостата"
    assert again.status is Status.READY and again.body != "правка\n"
    assert journal.history(later.id)  # the text a person corrected is kept
    (again,) = journal.digitize(first.id)
    assert again.id == first.id and again.date == date(2026, 12, 8)
    assert journal.propose(first.id).others == ()
    assert journal.count() == 2


def test_pages_added_later_are_read_with_the_others(journal, photo, monkeypatch):
    """A page photographed later joins the entry; read again, the entry is read over all
    its pages, and a date that begins on the new page becomes an entry of its own, once.
    """
    entry = digitized_entry(journal, photo, "a.jpg")
    (later,) = journal.add_to_inbox([photo("b.jpg", TAKEN + timedelta(days=1))])

    added, new_pages = journal.add_pages(entry.id, [later.path])
    assert added.images == ("pages/p1.jpg", "pages/p2.jpg")
    assert new_pages == ("pages/p2.jpg",)
    assert journal.page_path(entry.id, "pages/p2.jpg").is_file()
    assert journal.inbox() == []
    assert journal.history(entry.id)
    with pytest.raises(JournalError):
        journal.add_pages(entry.id, [])

    monkeypatch.setattr(journal, "_digitizer", lambda provider: SimulatedDigitizer(2))
    proposal = journal.propose(entry.id)
    assert proposal.entry.date == date(2026, 12, 8)
    (new,) = proposal.others
    assert new.date == date(2026, 12, 9) and new.status is Status.READY
    # Only the page it is on: a copy of the one added later
    assert new.images == ("pages/p1.jpg",)
    assert (
        journal.page_path(new.id, "pages/p1.jpg").read_bytes()
        == journal.page_path(entry.id, "pages/p2.jpg").read_bytes()
    )
    assert journal.propose(entry.id).others == ()  # the new date has its entry now
    (again,) = journal.digitize(entry.id)
    assert journal.count() == 2


def test_a_part_joins_the_entry_it_goes_on_from(journal, photo):
    """Photos read apart cut an entry in two: the head of the second photo, before any
    date, joins the entry of the first."""
    whole = digitized_entry(journal, photo, "a.jpg", TAKEN)
    whole = journal.save(replace(whole, tags=("iv",)))
    part = digitized_entry(
        journal, photo, "b.jpg", TAKEN + timedelta(minutes=2), day="2026-12-09"
    )
    part = journal.save(replace(part, date=None, body="продолжение\n", tags=("cryo",)))
    assert [s.id for s in journal.preceding(part.id)] == [whole.id]

    joined = journal.join(part.id, whole.id)

    assert joined.images == ("pages/p1.jpg", "pages/p2.jpg")
    assert joined.body == whole.body.strip() + "\n\nпродолжение\n"
    assert joined.tags == ("iv", "cryo")
    assert joined.status is Status.READY
    # The reading of the photo it brought: the joined entry is to be read again
    assert journal.attempts(joined.id)[-1].pages == ["pages/p2.jpg"]
    read = last_reading(journal.attempts(joined.id))
    assert notes(joined, read).stale
    assert journal.entry(whole.id) == joined
    assert [h.entry.id for h in journal.search("")] == [whole.id]
    assert (journal.root / ".trash" / "entries" / part.id).is_dir()
    with pytest.raises(JournalError):
        journal.join(whole.id, whole.id)


def test_a_photo_an_entry_has_is_not_joined_twice(journal, photo, monkeypatch):
    monkeypatch.setattr(journal, "_digitizer", lambda provider: SimulatedDigitizer(2))
    entry = journal.create_entry(journal.add_to_inbox([photo("a.jpg", TAKEN)]))
    first, later = journal.digitize(entry.id)  # copies of one photo
    assert journal.preceding(later.id) == []  # an entry of its own photo is not one
    assert journal.join(later.id, first.id).images == ("pages/p1.jpg",)


def test_pages_of_a_day_sent_again_join_its_entry(journal, photo):
    """A day is one entry: photos of a day the journal has an entry of, sent to the
    model apart, join that entry instead of making a second one of the day."""
    first = digitized_entry(journal, photo, "a.jpg")
    later = photo("b.jpg", TAKEN + timedelta(hours=1), color=(1, 2, 3))
    items = journal.add_to_inbox([later])
    sent = journal.create_entry(items)

    (joined,) = journal.digitize(sent.id)

    assert joined.id == first.id and joined.status is Status.READY
    assert joined.images == ("pages/p1.jpg", "pages/p2.jpg")
    assert joined.body.count("## IV при 4.2 K") == 2  # its text and what was read
    assert journal.count() == 1
    assert (journal.root / ".trash" / "entries" / sent.id).is_dir()


def test_a_page_with_no_date_joins_the_entry_of_today(journal, photo, monkeypatch):
    """A page the model finds no date on belongs to the day it was read: today, which
    has an entry already."""
    today = journal.new_entry("Сегодня", "утро\n")
    model = journal._digitizer
    monkeypatch.setattr(journal, "_digitizer", lambda p: OnDay(model(p), None))
    sent = journal.create_entry(journal.add_to_inbox([photo("a.jpg", TAKEN)]))

    (joined,) = journal.digitize(sent.id)

    assert joined.id == today.id and joined.images == ("pages/p1.jpg",)
    assert joined.body.startswith("утро\n\n## IV")


def test_a_new_date_on_a_page_added_later_joins_the_entry_of_that_day(
    journal, photo, monkeypatch
):
    entry = digitized_entry(journal, photo, "a.jpg")
    ninth = journal.save(replace(journal.new_entry("Девятое"), date=date(2026, 12, 9)))
    journal.add_pages(entry.id, [photo("b.jpg", TAKEN + timedelta(days=1))])
    monkeypatch.setattr(journal, "_digitizer", lambda provider: SimulatedDigitizer(2))

    (joined,) = journal.propose(entry.id).others

    assert joined.id == ninth.id and joined.images == ("pages/p1.jpg",)
    assert journal.count() == 2


class SetUp(SimulatedDigitizer):
    """The model finds the last photos given no pages: photos of the set-up, of the
    first entry (all of them, with `photos` None: no page at all, no date)."""

    def __init__(self, photos: int | None = 1):
        super().__init__()
        self._photos = photos

    def digitize(self, pages, context):
        result = super().digitize(pages, context)
        read = result.answer.entries[0]
        count = len(pages) if self._photos is None else self._photos
        read.pages = list(range(1, len(pages) - count + 1))
        read.photos = list(range(len(pages) - count + 1, len(pages) + 1))
        if self._photos is None:
            read.date, read.markdown = None, "*фото установки: криостат*"
        return result


def test_photos_of_the_set_up_are_kept_with_the_entry_never_as_pages(
    journal, photo, monkeypatch
):
    monkeypatch.setattr(journal, "_digitizer", lambda provider: SetUp())
    items = journal.add_to_inbox(
        [
            photo("a.jpg", TAKEN),
            photo("b.jpg", TAKEN + timedelta(minutes=1), color=(9, 9, 9)),
            photo("setup.jpg", TAKEN + timedelta(minutes=2), color=(1, 2, 3)),
        ]
    )
    sent = journal.create_entry(items)
    journal.rotate_page(sent.id, "pages/p3.jpg", 90)  # turned before it was read

    (read,) = journal.digitize(sent.id)

    assert read.images == ("pages/p1.jpg", "pages/p2.jpg")
    assert read.photos == ("photos/f1.jpg",)
    assert read.rotation("photos/f1.jpg") == 90
    assert journal.page_path(read.id, "photos/f1.jpg").is_file()
    assert not journal.page_path(read.id, "pages/p3.jpg").exists()
    reading = last_reading(journal.attempts(read.id))
    assert reading[0].pages == ["pages/p1.jpg", "pages/p2.jpg", None]
    assert notes(read, reading) == ReadingNotes()  # its pages are as read
    assert journal.add_to_inbox([items[2].path]) == []  # the journal has it
    assert journal.summary(read.id).image == "pages/p1.jpg"
    # Read again, the model gets the pages only
    seen = Seen()
    monkeypatch.setattr(journal, "_digitizer", lambda provider: seen)
    journal.propose(read.id)
    assert len(seen.pages) == 2


def test_photos_with_no_page_join_the_entry_of_their_day(journal, photo, monkeypatch):
    """Photos of the set-up sent alone (a caption says what they are) make no entry of
    their own: they join the entry of the day as its photos."""
    today = journal.new_entry("Сегодня", "утро\n")
    monkeypatch.setattr(journal, "_digitizer", lambda provider: SetUp(None))
    sent = journal.create_entry(journal.add_to_inbox([photo("setup.jpg", TAKEN)]))

    (joined,) = journal.digitize(sent.id, hint="фото установки к сегодняшней записи")

    assert joined.id == today.id
    assert joined.images == () and joined.photos == ("photos/f1.jpg",)
    assert joined.body == "утро\n\n*фото установки: криостат*\n"
    assert journal.count() == 1
    assert journal.summary(today.id).image == "photos/f1.jpg"  # its card shows it
    # Its reading read no page of the entry: what the model said of its pages holds
    assert journal.attempts(today.id) == []


def test_photos_of_the_set_up_added_taken_out_and_retyped(journal, photo):
    entry = digitized_entry(journal, photo, "a.jpg")
    setup = photo("setup.jpg", TAKEN + timedelta(hours=1), color=(1, 2, 3))
    device = photo("device.jpg", TAKEN + timedelta(hours=2), color=(4, 5, 6))
    (waiting,) = journal.add_to_inbox([device])

    entry, added = journal.add_photos(entry.id, [setup, waiting.path])
    assert added == ("photos/f1.jpg", "photos/f2.jpg")
    assert entry.photos == added and entry.images == ("pages/p1.jpg",)
    assert journal.inbox() == []  # the photo of the inbox moved in
    assert journal.add_photos(entry.id, [setup]) == (entry, ())  # it has it
    assert journal.add_pages(entry.id, [setup]) == (entry, ())  # as a page neither
    entry = journal.order_photos(entry.id, ["photos/f2.jpg", "photos/f1.jpg"])
    assert entry.photos == ("photos/f2.jpg", "photos/f1.jpg")
    entry = journal.rotate_page(entry.id, "photos/f1.jpg", 180)
    assert entry.rotation("photos/f1.jpg") == 180

    entry = journal.photo_to_page(entry.id, "photos/f1.jpg")
    assert entry.images == ("pages/p1.jpg", "pages/p2.jpg")
    assert entry.photos == ("photos/f2.jpg",)
    assert entry.rotation("pages/p2.jpg") == 180  # turned as it was
    entry = journal.page_to_photo(entry.id, "pages/p2.jpg")
    assert entry.images == ("pages/p1.jpg",) and entry.photos[-1] == "photos/f3.jpg"
    assert entry.rotation("photos/f3.jpg") == 180

    entry = journal.remove_photo(entry.id, "photos/f2.jpg")
    assert entry.photos == ("photos/f3.jpg",)
    assert (
        journal.root / ".trash" / "entries" / entry.id / "photos" / "f2.jpg"
    ).is_file()
    with pytest.raises(JournalError):
        journal.remove_photo(entry.id, "pages/p1.jpg")
    with pytest.raises(JournalError):
        journal.order_photos(entry.id, [])


def test_an_entry_joining_another_brings_its_photos(journal, photo):
    whole = digitized_entry(journal, photo, "a.jpg", TAKEN)
    part = digitized_entry(
        journal, photo, "b.jpg", TAKEN + timedelta(minutes=2), day="2026-12-09"
    )
    part, _ = journal.add_photos(
        part.id, [photo("setup.jpg", TAKEN + timedelta(minutes=3), color=(1, 2, 3))]
    )
    journal.rotate_page(part.id, "photos/f1.jpg", 270)

    joined = journal.join(part.id, whole.id)

    assert joined.photos == ("photos/f1.jpg",)
    assert joined.rotation("photos/f1.jpg") == 270
    assert journal.page_path(whole.id, "photos/f1.jpg").is_file()


class Seen(SimulatedDigitizer):
    """Keeps the pictures it was given."""

    def __init__(self):
        super().__init__()
        self.pages = []

    def digitize(self, pages, context):
        self.pages = list(pages)
        return super().digitize(pages, context)


def test_a_page_turned_stays_turned_and_the_model_reads_it_so(
    journal, photo, monkeypatch
):
    from PIL import Image

    items = journal.add_to_inbox(
        [photo("a.jpg", TAKEN, size=(300, 200)), photo("b.jpg", TAKEN, (200, 300))]
    )
    entry = journal.create_entry(items)
    first, second = entry.images

    turned = journal.rotate_page(entry.id, first, 90)

    assert turned.rotation(first) == 90 and turned.rotation(second) == 0
    assert "rotations: {pages/p1.jpg: 90}" in journal.entry_file(entry.id).read_text(
        encoding="utf-8"
    )
    assert journal.history(entry.id) == []  # how a page is held is no new version
    assert journal.summary(entry.id).rotation == 90
    assert journal.rotate_page(entry.id, first, 90) == turned
    with pytest.raises(JournalError):
        journal.rotate_page(entry.id, first, 45)
    with pytest.raises(JournalError):
        journal.rotate_page(entry.id, "pages/p9.jpg", 90)

    model = Seen()
    monkeypatch.setattr(journal, "_digitizer", lambda provider: model)
    (draft,) = journal.digitize(entry.id)
    sizes = []
    for page in model.pages:
        with Image.open(io.BytesIO(page)) as picture:
            sizes.append(picture.size)
    assert sizes == [(200, 300), (200, 300)]  # the first turned upright
    assert draft.rotation(first) == 90  # reading keeps how the pages are held

    reopened = open_journal(journal.root, simulate=True)
    assert reopened.entry(entry.id).rotation(first) == 90
    reopened.close()
    kept, _ = journal.remove_page(entry.id, first)
    assert kept.rotations == ()


def test_copies_of_a_turned_page_are_turned_too(journal, photo, monkeypatch):
    monkeypatch.setattr(journal, "_digitizer", lambda provider: SimulatedDigitizer(2))
    entry = journal.create_entry(journal.add_to_inbox([photo("a.jpg", TAKEN)]))
    journal.rotate_page(entry.id, "pages/p1.jpg", 180)

    first, later = journal.digitize(entry.id)  # copies of one photo

    assert first.rotation("pages/p1.jpg") == later.rotation("pages/p1.jpg") == 180


def test_a_long_list_is_read_page_by_page(journal):
    """Every entry once, read in pages: the list of a journal of hundreds of entries."""
    made = {journal.new_entry(f"Запись {n}").id for n in range(25)}
    pages = [journal.search("", limit=10, offset=offset) for offset in (0, 10, 20)]
    found = [hit.entry.id for page in pages for hit in page]
    assert len(found) == 25 and set(found) == made


def test_the_pages_of_an_entry_are_put_in_another_order(journal, photo):
    entry = digitized_entry(journal, photo, "a.jpg")
    entry, _ = journal.add_pages(
        entry.id, [photo("b.jpg", TAKEN + timedelta(minutes=1))]
    )
    assert [a.pages for a in journal.attempts(entry.id)] == [["pages/p1.jpg"]]

    moved = journal.order_pages(entry.id, ["pages/p2.jpg", "pages/p1.jpg"])

    assert moved.images == ("pages/p2.jpg", "pages/p1.jpg")
    assert journal.entry(entry.id).images == moved.images
    journal.propose(entry.id)
    assert journal.attempts(entry.id)[-1].pages == ["pages/p2.jpg", "pages/p1.jpg"]
    for wrong in (["pages/p1.jpg"], ["pages/p1.jpg", "pages/p1.jpg"], ["x", "y"]):
        with pytest.raises(JournalError):
            journal.order_pages(entry.id, wrong)


def taken_one_after_another(journal, photo, count: int):
    return journal.add_to_inbox(
        [
            photo(f"{n}.jpg", TAKEN + timedelta(minutes=n), color=(n * 20, 9, 9))
            for n in range(count)
        ]
    )


def test_photos_sent_together_become_entries_each_with_its_photos(
    journal, photo, monkeypatch
):
    """Photographed at one go: the model splits them by the dates written, and every
    entry keeps the photos it is on, none else."""
    items = taken_one_after_another(journal, photo, 3)
    entry = journal.create_entry(items)
    originals = [journal.page_path(entry.id, i).read_bytes() for i in entry.images]
    monkeypatch.setattr(journal, "_digitizer", lambda provider: SimulatedDigitizer(2))

    first, other = journal.digitize(entry.id)

    assert first.id == entry.id and first.date == date(2026, 12, 8)
    assert first.images == ("pages/p1.jpg", "pages/p2.jpg")
    assert not journal.page_path(entry.id, "pages/p3.jpg").exists()  # it went on
    assert other.date == date(2026, 12, 9)
    assert [journal.page_path(other.id, i).read_bytes() for i in other.images] == [
        originals[1],  # where the first ends and the next begins: in both
        originals[2],
    ]
    for draft in (first, other):
        reading = journal.attempts(draft.id)
        assert notes(journal.entry(draft.id), reading) == ReadingNotes()
    assert journal.attempts(other.id)[-1].pages == [None, *other.images]


def test_a_thumbnail_of_a_photo_gone_is_a_journal_error(journal, photo):
    """A picture asked for while the photo moved (into an entry, out of one) is not
    an unexpected failure: the photo is not there."""
    (item,) = journal.add_to_inbox([photo("a.jpg", TAKEN)])
    journal.create_entry([item])
    with pytest.raises(JournalError, match="a.jpg"):
        journal.thumbnail(item.path)


def test_pages_are_added_from_the_inbox_from_disk_or_from_another_entry(
    journal, photo, monkeypatch
):
    """A photo of the inbox moves in, one the entry has is skipped, others are copied:
    the photo on disk stays, another entry keeps its page (now both have it)."""
    monkeypatch.setattr(journal, "_digitizer", lambda provider: SimulatedDigitizer(2))
    entry = journal.create_entry(taken_one_after_another(journal, photo, 3))
    first, other = journal.digitize(entry.id)  # p1, p2 and a copy of p2, p3
    (waiting,) = journal.add_to_inbox([photo("w.jpg", TAKEN + timedelta(hours=2))])
    on_disk = photo("d.jpg", TAKEN + timedelta(hours=1))
    theirs = journal.page_path(other.id, other.images[-1])

    added, pages = journal.add_pages(
        first.id,
        [waiting.path, on_disk, theirs, journal.page_path(first.id, first.images[0])],
    )

    # In the order taken: the other entry's p3, the photo on disk, the inbox's
    assert pages == ("pages/p3.jpg", "pages/p4.jpg", "pages/p5.jpg")
    assert added.images == first.images + pages
    assert journal.inbox() == [] and on_disk.is_file() and theirs.is_file()
    assert (
        journal.page_path(first.id, "pages/p3.jpg").read_bytes() == theirs.read_bytes()
    )
    assert journal.add_pages(first.id, [on_disk]) == (added, ())


def test_a_page_the_model_gave_by_mistake_is_taken_out(journal, photo, monkeypatch):
    """A photo another entry has too is deleted from this one; a photo no other entry
    has goes back to the inbox: nothing is lost."""
    entry = journal.create_entry(taken_one_after_another(journal, photo, 3))
    monkeypatch.setattr(journal, "_digitizer", lambda provider: SimulatedDigitizer(2))
    first, other = journal.digitize(entry.id)
    shared = journal.page_path(entry.id, "pages/p2.jpg").read_bytes()

    kept, back = journal.remove_page(first.id, "pages/p2.jpg")

    assert back is None and journal.inbox() == []  # the other entry has it
    assert kept.images == ("pages/p1.jpg",) == journal.entry(first.id).images
    assert not journal.page_path(first.id, "pages/p2.jpg").exists()
    assert journal.page_path(other.id, other.images[0]).read_bytes() == shared
    assert notes(kept, journal.attempts(first.id)).stale  # read the rest again
    assert journal.history(first.id)

    kept, back = journal.remove_page(first.id, "pages/p1.jpg")

    assert kept.images == () and journal.inbox() == [back]
    with pytest.raises(JournalError):
        journal.remove_page(first.id, "pages/p1.jpg")


def test_a_page_taken_out_is_added_back(journal, photo):
    """Photos of one size written in one tick of Windows' clock have one time: the
    page taken out goes to the inbox under the name another photo had there, and is
    still itself, not that photo (which the entry has)."""
    photos = [photo(f"p{n}.jpg", TAKEN + timedelta(minutes=n)) for n in range(2)]
    stamp = photos[0].stat().st_mtime_ns
    for path in photos:
        os.utime(path, ns=(stamp, stamp))
    entry = journal.create_entry(journal.add_to_inbox(photos))
    (read,) = journal.digitize(entry.id)

    kept, back = journal.remove_page(read.id, "pages/p1.jpg")

    assert back.path.name == "p1.jpg"  # the inbox name the second photo had
    entry, added = journal.add_pages(read.id, [back.path])
    assert added == ("pages/p3.jpg",)
    assert entry.images == ("pages/p2.jpg", "pages/p3.jpg")
    assert journal.inbox() == []


class Session(SimulatedDigitizer):
    """Every part begins with the end of an entry of the part before (no date), then a
    date of its own on the rest of the photos."""

    def __init__(self):
        super().__init__()
        self.parts = []

    def digitize(self, pages, context):
        result = super().digitize(pages, context)
        self.parts.append(len(pages))
        dated = result.answer.entries[0]
        dated.date = f"2026-12-{8 + len(self.parts):02d}"
        dated.markdown = f"запись {len(self.parts)}"
        dated.pages = list(range(2, len(pages) + 1))
        head = msgspec.structs.replace(
            dated, date=None, markdown=f"конец {len(self.parts)}", pages=[1]
        )
        result.answer.entries = [head, dated]
        return result


def test_many_photos_are_read_in_parts_and_an_entry_runs_on_over_them(
    journal, photo, monkeypatch
):
    model = Session()
    monkeypatch.setattr(journal, "_digitizer", lambda provider: model)
    monkeypatch.setattr(journal_module, "PAGES_PER_READING", 2)
    entry = journal.create_entry(taken_one_after_another(journal, photo, 4))

    head, ninth, tenth = journal.digitize(entry.id)

    assert model.parts == [2, 2]
    # The head of the first part goes on from an entry the journal has: its own draft
    assert (
        head.id == entry.id and head.date is None and head.images == ("pages/p1.jpg",)
    )
    # The head of the second part goes on from the entry the first part ended with
    assert ninth.date == date(2026, 12, 9) and len(ninth.images) == 2
    assert ninth.body == "запись 1\n\nконец 2\n"
    assert tenth.date == date(2026, 12, 10) and len(tenth.images) == 1
    assert [a.part for a in journal.attempts(head.id)] == [1]
    assert [a.part for a in journal.attempts(ninth.id)] == [1, 2]
    assert notes(journal.entry(ninth.id), journal.attempts(ninth.id)) == ReadingNotes()


class FailsSecond(SimulatedDigitizer):
    def __init__(self):
        super().__init__()
        self.calls = 0

    def digitize(self, pages, context):
        self.calls += 1
        if self.calls == 2:
            raise DigitizeError("the server went away")
        return super().digitize(pages, context)


def test_a_part_failing_fails_the_reading_and_keeps_what_came(
    journal, photo, monkeypatch
):
    monkeypatch.setattr(journal, "_digitizer", lambda provider: FailsSecond())
    monkeypatch.setattr(journal_module, "PAGES_PER_READING", 2)
    entry = journal.create_entry(taken_one_after_another(journal, photo, 3))

    with pytest.raises(DigitizeError):
        journal.digitize(entry.id)

    failed = journal.entry(entry.id)
    assert failed.status is Status.FAILED and len(failed.images) == 3
    attempts = journal.attempts(entry.id)
    assert [(a.part, a.parts, a.error is None) for a in attempts] == [
        (1, 2, True),
        (2, 2, False),
    ]
    assert journal.count() == 1


def test_the_model_is_told_the_tags_of_the_journal(journal, photo):
    """A tag the model made is the journal's at once: it is told of it next time, and a
    person takes away one they do not want."""
    journal.update_info(replace(journal.info, model_tags=True, model_tags_limit=2))
    journal.add_tag("cryo")
    assert journal.known_tags() == ("cryo",)
    read = digitized_entry(journal, photo)
    assert read.tags == ("sis", "iv")
    assert set(journal.known_tags()) == {"cryo", "sis", "iv"}
    journal.save(replace(read, tags=("sis",)))
    assert set(journal.known_tags()) == {"cryo", "sis"}


class CutOff(SimulatedDigitizer):
    """The model finds the entry running off the last page."""

    def digitize(self, pages, context):
        result = super().digitize(pages, context)
        for read in result.answer.entries:
            read.goes_on = True
        return result


def test_an_entry_the_model_found_cut_off_is_the_likeliest(journal, photo, monkeypatch):
    early = digitized_entry(journal, photo, "a.jpg", TAKEN, day="2026-12-01")
    monkeypatch.setattr(journal, "_digitizer", lambda provider: CutOff())
    cut = digitized_entry(
        journal, photo, "b.jpg", TAKEN - timedelta(minutes=10), day="2026-12-02"
    )
    monkeypatch.undo()
    part = digitized_entry(
        journal, photo, "c.jpg", TAKEN + timedelta(minutes=5), day="2026-12-03"
    )
    # `early` was photographed after `cut`, nearer the part, but goes on nowhere
    assert [s.id for s in journal.preceding(part.id)] == [cut.id, early.id]


def test_the_entry_photographed_right_before_is_the_likeliest(journal, photo):
    def entry(name, minutes, day):
        taken = TAKEN + timedelta(minutes=minutes)
        return digitized_entry(journal, photo, name, taken, day=f"2026-12-0{day}")

    early = entry("a.jpg", 0, 1)
    before = entry("b.jpg", 10, 2)
    after = entry("d.jpg", 30, 3)
    part = entry("c.jpg", 20, 4)
    old = entry("e.jpg", 15, 5)
    journal.save(replace(old, created=old.created - timedelta(days=3)))
    typed = journal.new_entry("Без фото", "текст")

    found = [s.id for s in journal.preceding(part.id)]

    assert found == [before.id, early.id, after.id]
    assert typed.id not in found


def test_the_model_uses_only_the_journals_tags_unless_let(journal, photo):
    journal.add_tag("IV")
    (draft,) = journal.digitize(
        journal.create_entry(journal.add_to_inbox([photo("a.jpg", TAKEN)])).id
    )
    assert draft.tags == ("iv",)
    journal.update_info(replace(journal.info, model_tags=True))
    assert journal.propose(draft.id).entry.tags == ("iv", "sis")


def test_tags_made_renamed_and_deleted_by_hand(journal):
    journal.add_tag("Cryo")
    assert [(f.value, f.count) for f in journal.tags()] == [("cryo", 0)]
    first = journal.save(replace(journal.new_entry("Первая"), tags=("cryo", "iv")))
    journal.save(replace(journal.new_entry("Вторая"), tags=("iv",)))
    assert [(f.value, f.count) for f in journal.tags()] == [("iv", 2), ("cryo", 1)]

    assert journal.rename_tag("cryo", "IV") == (first.id,)  # two tags become one
    assert journal.entry(first.id).tags == ("iv",)
    assert journal.info.tags == ("iv",)
    assert journal.history(first.id)  # an entry changed keeps its version

    assert len(journal.delete_tag("iv")) == 2
    assert journal.tags() == [] and journal.info.tags == ()
    assert journal.entry(first.id).tags == ()
    with pytest.raises(JournalError):
        journal.add_tag(" # ")


def test_attachments_are_kept_as_written_and_told_as_they_are(tmp_path, monkeypatch):
    # A home of its own: Windows keeps the temporary folders in the person's home
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))  # Windows' home
    journal = init_journal(tmp_path / "journal", "SIS lab", simulate=True)
    measurement = home / "measurement-not-there"
    inside = journal.root / "data" / "2026-12-08"
    (inside / "plots").mkdir(parents=True)
    (inside / "report.pdf").write_bytes(b"%PDF")
    (inside / "plots" / "iv.PDF").write_bytes(b"%PDF")
    (inside / "1_iv.csv").write_text("v,i\n", encoding="utf-8")
    elsewhere = tmp_path / "elsewhere.pdf"
    elsewhere.write_bytes(b"%PDF")
    entry = journal.new_entry("IV")

    attached = journal.attach(entry.id, [inside, elsewhere, measurement, inside])
    assert attached.attachments == (
        "data/2026-12-08",
        str(elsewhere.resolve()),
        "~/measurement-not-there",
    )
    folder, report, missing = journal.attachments(attached)
    assert folder.kind is Kind.FOLDER and folder.path == inside
    assert [p.name for p in folder.reports] == ["report.pdf", "iv.PDF"]
    assert report.kind is Kind.FILE and report.reports == (elsewhere.resolve(),)
    assert missing.kind is Kind.MISSING and missing.reports == ()

    detached = journal.detach(entry.id, "data/2026-12-08")
    assert detached.attachments == attached.attachments[1:]
    assert inside.is_dir()  # the folder itself stays
    journal.close()


def test_what_is_dropped_on_an_entry_is_sorted_out(journal, tmp_path, photo):
    page = photo("page.jpg", datetime(2026, 12, 8, 14, 30))
    folder = tmp_path / "IV_4K"
    folder.mkdir()
    (folder / "plot.png").write_bytes(b"")  # a folder of pictures is still a folder
    report = tmp_path / "report.pdf"
    report.write_bytes(b"%PDF")
    data = tmp_path / "1_iv.csv"
    data.write_text("v,i\n", encoding="utf-8")

    photos, others = journal.sort_dropped([folder, page, report, data])

    assert photos == [page]
    assert others == [folder, report, data]


def test_saved_searches(journal):
    journal.save_search("IV ноябрь", "#iv date:2026-11")
    journal.save_search("IV ноябрь", "#iv from:2026-11")
    reopened = open_journal(journal.root, simulate=True)
    assert [(s.name, s.query) for s in reopened.info.searches] == [
        ("IV ноябрь", "#iv from:2026-11")
    ]
    reopened.remove_search("IV ноябрь")
    assert reopened.info.searches == ()
    reopened.close()


def test_a_journal_of_an_older_version_opens(journal):
    """Fields of earlier versions are no longer read: `inbox_watch` (the phone's folder)
    and `[[notebooks]]` of `thzlab.toml`, `notebook` and `pages` of an entry. Their files
    open, and the next save drops them."""
    config = journal.root / "thzlab.toml"
    config.write_text(
        config.read_text(encoding="utf-8")
        + 'inbox_watch = "~/Phone"\n[[notebooks]]\nname = "Журнал 3"\n',
        encoding="utf-8",
    )
    entry = journal.new_entry("Старая", "текст\n")
    file = journal.entry_file(entry.id)
    file.write_text(
        file.read_text(encoding="utf-8").replace(
            "\nstatus:", "\nnotebook: Журнал 3\npages: [41, 42]\nstatus:"
        ),
        encoding="utf-8",
    )
    assert "pages: [41, 42]" in file.read_text(encoding="utf-8")
    reopened = open_journal(journal.root, simulate=True)
    reopened.update_info(replace(reopened.info, instructions="Vb — смещение"))
    assert "inbox_watch" not in config.read_text(encoding="utf-8")
    assert "notebooks" not in config.read_text(encoding="utf-8")
    assert reopened.count("текст") == 1
    reopened.save(replace(reopened.entry(entry.id), title="Старая запись"))
    assert "notebook" not in file.read_text(encoding="utf-8")
    assert "pages:" not in file.read_text(encoding="utf-8")
    reopened.close()


def test_digitize_in_a_worker_while_reading(journal, photo):
    items = journal.add_to_inbox([photo("a.jpg", TAKEN)])
    entry = journal.create_entry(items)
    done = []
    worker = threading.Thread(target=lambda: done.append(journal.digitize(entry.id)))
    worker.start()
    while worker.is_alive():
        journal.search("смеситель")
        journal.facets()
    worker.join()
    assert done[0][0].status is Status.READY
    assert journal.summary(entry.id).status is Status.READY
