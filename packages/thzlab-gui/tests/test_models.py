from dataclasses import replace
from datetime import date, datetime

from conftest import NewDays, wait_until
from PySide6.QtCore import Qt
from thzlab_core.adapters.simulated import SimulatedDigitizer
from thzlab_core.domain.entry import Status
from thzlab_gui.models.digitizing import DigitizeQueue, State
from thzlab_gui.models import entries as entries_module
from thzlab_gui.models.entries import DayRow, EntryListModel, EntryRow, day_label
from thzlab_gui.models.inbox import InboxModel
from thzlab_gui.models.journal import JournalModel
from thzlab_gui.models.navigation import NavigationModel
from thzlab_gui.models.review import ReviewModel
from thzlab_gui.models.search import SearchModel
from thzlab_gui.models.tables import GroupGrid, TablesModel
from thzlab_gui.models.thumbnails import Thumbnails


def models(journal):
    model = JournalModel(journal)
    search = SearchModel()
    queue = DigitizeQueue(model)
    inbox = InboxModel(model, queue)
    return model, search, queue, inbox


def test_search_toggles_filters_and_keeps_one_of_a_kind(app):
    search = SearchModel()
    seen = []
    search.changed.connect(seen.append)

    search.toggle("#sis")
    search.toggle("#iv")
    assert search.text == "#sis #iv"
    assert search.has("#sis")
    search.toggle("#sis")
    assert search.text == "#iv"
    search.set_filter("date", "date:2026-12-01")
    search.set_filter("date", "date:2026-12-08")
    assert search.text == "#iv date:2026-12-08"
    assert seen[-1] == search.text
    search.set_text("смес iv")
    assert search.marks() == ("смес", "iv")


def test_days_are_named_as_people_say_them():
    today = date(2026, 12, 8)
    assert day_label(today, today) == "Сегодня"
    assert day_label(date(2026, 12, 7), today) == "Вчера"
    assert day_label(date(2026, 11, 3), today) == "3 ноября"
    assert day_label(date(2025, 11, 3), today) == "3 ноября 2025"


def test_photos_become_a_draft_in_the_background(app, journal, photo):
    model, search, queue, inbox = models(journal)
    entries = EntryListModel(model, search)
    photos = [
        photo("a.jpg", datetime(2026, 12, 8, 14, 31)),
        photo("b.jpg", datetime(2026, 12, 8, 14, 33)),
        photo("c.jpg", datetime(2026, 12, 8, 18, 2)),
    ]

    assert inbox.import_paths(photos) == 3
    assert [item.name for item in inbox.items] == ["a.jpg", "b.jpg", "c.jpg"]
    assert inbox.import_paths(photos) == 0  # the journal has them

    made = inbox.digitize(inbox.items[:2])
    assert inbox.count == 1
    assert journal.entry(made).status is Status.DIGITIZING
    wait_until(lambda: queue.pending == 0)

    draft = journal.entry(made)
    assert draft.status is Status.DRAFT
    assert len(draft.images) == 2
    assert entries.total == 1
    rows = [entries.row_at(entries.index(i)) for i in range(entries.rowCount())]
    assert isinstance(rows[0], DayRow) and isinstance(rows[1], EntryRow)
    assert entries.entry_ids() == [made]


def test_photos_sent_together_become_the_entries_the_model_finds(
    app, journal, photo, monkeypatch
):
    monkeypatch.setattr(journal, "_digitizer", lambda provider: SimulatedDigitizer(3))
    model, search, queue, inbox = models(journal)
    inbox.import_paths(
        [photo(f"{i}.jpg", datetime(2026, 12, 8, 10, i)) for i in range(3)]
    )

    made = inbox.digitize(inbox.items)
    wait_until(lambda: queue.pending == 0)

    (item,) = queue.items
    assert item.drafts[0] == made and len(item.drafts) == 3
    drafts = [journal.entry(i) for i in item.drafts]
    assert {d.status for d in drafts} == {Status.DRAFT}
    assert [len(d.images) for d in drafts] == [1, 1, 1]  # each its own photo


def test_review_edits_accepts_and_goes_to_the_next_draft(
    app, journal, photo, monkeypatch
):
    days = NewDays()
    monkeypatch.setattr(journal, "_digitizer", lambda provider: days)
    model, search, queue, inbox = models(journal)
    inbox.import_paths(
        [photo(f"{i}.jpg", datetime(2026, 12, 8, 10 + i)) for i in range(2)]
    )
    first, second = [inbox.digitize([item]) for item in list(inbox.items)]
    wait_until(lambda: queue.pending == 0)
    review = ReviewModel(model, queue)

    review.open_drafts(first)
    assert review.entry.id == first and review.count == 2 and review.drafts
    review.edit(body=review.entry.body.replace("⟦?41⟧", "41"), title="IV №4")
    assert review.dirty
    review.accept()

    accepted = journal.entry(first)
    assert accepted.status is Status.REVIEWED
    assert accepted.title == "IV №4" and not accepted.doubts
    assert review.entry.id == second
    review.accept()
    assert review.entry is None and review.count == 0


def test_editing_an_entry_of_the_journal_saves_without_moving_on(app, journal):
    model, search, queue, inbox = models(journal)
    entry = journal.new_entry("Заметка", "текст")
    review = ReviewModel(model, queue)

    review.open_entry(entry.id)
    assert not review.drafts
    review.edit(body="другой текст")
    review.accept()

    assert journal.entry(entry.id).body.strip() == "другой текст"
    assert review.entry.id == entry.id and not review.dirty


def test_redigitizing_proposes_without_saving(app, journal, photo):
    model, search, queue, inbox = models(journal)
    inbox.import_paths([photo("a.jpg", datetime(2026, 12, 8, 10))])
    entry_id = inbox.digitize(inbox.items)
    wait_until(lambda: queue.pending == 0)
    review = ReviewModel(model, queue)
    review.open_drafts(entry_id)
    review.edit(body="исправлено")
    proposals = []
    review.proposed.connect(proposals.append)

    review.redigitize(hint="таблица в два столбца")
    wait_until(lambda: proposals)

    assert "IV при 4.2 K" in proposals[0].body
    assert review.entry.body == "исправлено"
    review.take(proposals[0])
    assert review.entry.body == proposals[0].body
    assert journal.attempts(entry_id)[-1].hint == "таблица в два столбца"


def test_navigation_counts_by_the_search(app, journal):
    model, search, queue, inbox = models(journal)
    journal.new_entry("a", "x")
    nav = NavigationModel(model, search, inbox)
    entry = journal.new_entry("b", "y")
    model.save(replace(journal.entry(entry.id), tags=("sis",)))

    assert nav.total == 2
    assert [(f.value, f.count) for f in nav.tags] == [("sis", 1)]
    search.toggle("#sis")
    assert nav.active("#sis")
    assert nav.facets.total == 1


def test_tables_of_the_found_entries_merge_by_columns(app, journal):
    model, search, queue, inbox = models(journal)
    table = "IV\n| Vb, mV | I, uA |\n|---|---|\n| {v} | ⟦?{i}⟧ |\n"
    # Tables go the newest entry first; the dates written make the order, not the
    # seconds the entries were made in
    for day, title, body in (
        (8, "один", table.format(v="0,5", i="1")),
        (7, "два", table.format(v="2,8", i="41")),
        (1, "три", "T\n| T, K |\n|---|\n| 4.2 |\n"),
    ):
        entry = journal.new_entry(title, body)
        journal.save(replace(entry, date=date(2026, 12, day)))
    tables = TablesModel(model, search)

    assert len(tables.refs) == 3
    assert [len(g.sources) for g in tables.groups] == [2, 1]
    tables.set_merged(False)
    assert len(tables.groups) == 3
    tables.set_merged(True)

    grid = GroupGrid()
    grid.show(tables.groups[0])
    assert grid.columnCount() == 4 and grid.rowCount() == 2
    assert grid.headerData(2, Qt.Horizontal) == "Vb, mV"
    assert grid.doubtful(grid.index(0, 3)) and grid.doubtful(grid.index(1, 3))
    assert not grid.doubtful(grid.index(0, 2))
    search.set_text("один")
    assert len(tables.refs) == 1


def test_the_queue_pauses_resumes_stops_and_retries(app, journal, photo, monkeypatch):
    days = NewDays()
    monkeypatch.setattr(journal, "_digitizer", lambda provider: days)
    model, search, queue, inbox = models(journal)
    inbox.import_paths(
        [photo(f"{i}.jpg", datetime(2026, 12, 8, 10 + i)) for i in range(3)]
    )
    progress = []
    queue.progress.connect(lambda: progress.append(queue.finished))

    queue.pause()
    made = [inbox.digitize([item]) for item in list(inbox.items)]
    assert queue.count(State.WAITING) == 3 and queue.pending == 3
    assert all(queue.is_waiting(i) for i in made)
    queue.resume()
    wait_until(lambda: queue.pending == 0)
    assert queue.count(State.DONE) == 3 and progress[-1] == 3
    assert queue.average_seconds() is not None and queue.seconds_left() is None

    inbox.import_paths([photo("late.jpg", datetime(2026, 12, 9, 9))])
    queue.pause()
    late = inbox.digitize(inbox.items)
    assert len(queue.items) == 1  # the batch that ended gave way to a new one
    queue.stop()
    assert queue.count(State.STOPPED) == 1 and queue.pending == 0
    assert journal.entry(late).status is Status.DIGITIZING
    assert queue.interrupted() == [late]
    queue.retry_failed()
    wait_until(lambda: queue.pending == 0)
    assert journal.entry(late).status is Status.DRAFT
    assert queue.interrupted() == []


def test_drafts_of_every_date_on_a_photo_join_the_review(
    app, journal, photo, monkeypatch
):
    monkeypatch.setattr(journal, "_digitizer", lambda provider: SimulatedDigitizer(2))
    model, search, queue, inbox = models(journal)
    review = ReviewModel(model, queue)
    review.open_drafts()
    assert review.entry is None
    entries = EntryListModel(model, search)
    inbox.import_paths([photo("a.jpg", datetime(2026, 12, 8, 10))])

    entry_id = inbox.digitize(inbox.items)
    wait_until(lambda: queue.pending == 0)

    (item,) = queue.items
    assert item.drafts[0] == entry_id and len(item.drafts) == 2
    assert review.entry.id == entry_id and review.count == 2
    assert entries.total == 2


def test_a_long_list_is_read_as_it_scrolls_down(app, journal, monkeypatch):
    """Hundreds of entries, every one of them reached: a page at a time, a day's
    heading once though its entries come in two pages."""
    monkeypatch.setattr(entries_module, "PAGE", 4)
    model, search, queue, inbox = models(journal)
    made = []
    for day, count in ((date(2026, 12, 3), 3), (date(2026, 12, 2), 3)):
        for n in range(count):
            entry = journal.new_entry(f"{day} №{n}")
            made.append(journal.save(replace(entry, date=day)).id)
    entries = EntryListModel(model, search)

    assert entries.total == 6 and len(entries.entry_ids()) == 4
    assert entries.canFetchMore()
    entries.fetchMore()
    assert not entries.canFetchMore()
    assert sorted(entries.entry_ids()) == sorted(made)
    rows = [entries.row_at(entries.index(i)) for i in range(entries.rowCount())]
    assert [r.label for r in rows if isinstance(r, DayRow)] == [
        "3 декабря",
        "2 декабря",
    ]

    model.touched(made[0])  # found again: the first page only
    beyond = made[3]  # the first entry made of the older day: the list's last
    assert len(entries.entry_ids()) == 4 and beyond not in entries.entry_ids()
    assert entries.index_of(beyond).isValid()  # pages read on until it is found


def test_pictures_used_longest_ago_go_once_they_take_too_much(app, journal, photo):
    """A page to read is megabytes: kept for every entry looked at, they would fill
    the memory. The newest stay; one let go is read again when asked for."""
    model = JournalModel(journal)
    one = 400 * 300 * 4  # bytes of a picture of these photos
    thumbnails = Thumbnails(model, budget=2 * one)
    paths = [photo(f"{n}.jpg", datetime(2026, 12, 8, 10, n)) for n in range(3)]
    for path in paths:
        assert thumbnails.image(path, 2048) is None
        wait_until(lambda: thumbnails.image(path, 2048) is not None)

    assert thumbnails.kept <= 2 * one
    assert thumbnails.image(paths[0], 2048) is None  # gone: asked for again
    wait_until(lambda: thumbnails.image(paths[0], 2048) is not None)
    assert thumbnails.image(paths[2], 2048) is not None
    thumbnails.wait()


def test_a_reading_of_a_day_the_journal_has_joins_its_entry(app, journal, photo):
    """Photos of one day sent twice: the second reading joins the first's entry, and
    the queue leads to that entry."""
    model, search, queue, inbox = models(journal)
    entries = EntryListModel(model, search)
    told = []
    model.entries_changed.connect(told.append)
    inbox.import_paths([photo("a.jpg", datetime(2026, 12, 8, 10))])
    first = inbox.digitize(inbox.items)
    wait_until(lambda: queue.pending == 0)
    inbox.import_paths([photo("b.jpg", datetime(2026, 12, 8, 12))])

    second = inbox.digitize(inbox.items)
    wait_until(lambda: queue.pending == 0)

    (item,) = queue.items
    assert item.entry_id == second and item.drafts == (first,)
    assert item.shown == first
    assert told[-1].changed == (first,) and told[-1].removed == (second,)
    assert entries.entry_ids() == [first]
    assert len(journal.entry(first).images) == 2


def test_pages_of_its_day_joining_the_draft_under_review_are_kept(app, journal, photo):
    """A person corrects today's draft while more photos of the day are read: they join
    it, and saving the correction keeps them."""
    model, search, queue, inbox = models(journal)
    inbox.import_paths([photo("a.jpg", datetime(2026, 12, 8, 10))])
    first = inbox.digitize(inbox.items)
    wait_until(lambda: queue.pending == 0)
    review = ReviewModel(model, queue)
    review.open_drafts(first)
    review.edit(title="Правка")
    inbox.import_paths([photo("b.jpg", datetime(2026, 12, 8, 12))])

    inbox.digitize(inbox.items)
    wait_until(lambda: queue.pending == 0)

    assert review.entry.title == "Правка" and len(review.entry.images) == 2
    review.save()
    saved = journal.entry(first)
    assert saved.title == "Правка" and len(saved.images) == 2
